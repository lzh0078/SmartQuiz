"""候选题组织与单学科只读预演（规则的/数学/C/通用选卷，6.9.63 拆自 paper_service.py）。"""

import random

from ..c_paper_selection import select_c_paper_questions
from ..math_paper_selection import select_math_paper_questions
from ..paper_selection import select_paper_questions
from ..rule_selection import select_questions_by_rule
from ..rule_service import active_rule_for, rule_snapshot
from .core import (
    _PAPER_REPORT_KEYS,
    _RULE_REPORT_KEYS,
    _candidate_queryset,
    _is_c_subject,
    _is_math_subject,
    _minimum_candidates,
    _recent_used_ids,
)


def _rule_candidates(subject):
    """6.9.43：规则抽题候选集，仅含 status=published 且 review_status=approved。"""
    return list(
        _candidate_queryset(subject).values("id", "question_type", "difficulty")
    )


def _rule_paper_report(result, rule):
    """把规则抽题结果收敛为落库 selection_report（含规则快照与版本号）。"""
    report = {
        "ok": result["ok"],
        "profile": "custom_rule",
        "rule_id": rule.pk,
        "rule_version": rule.version,
        "rule_snapshot": rule_snapshot(rule),
        "total_required": result["total_required"],
        "total_selected": result["total_selected"],
        "total_missing": result["total_missing"],
        "total_reused": 0,
        "max_assignable": result["max_assignable"],
        "dedup_excluded": result["dedup_excluded"],
        "message": result["message"],
        "by_type": result["by_type"],
        "by_difficulty": result["by_difficulty"],
        "cells": result["cells"],
        "selected_by_type": result["selected_by_type"],
        "selected_by_difficulty": result["selected_by_difficulty"],
    }
    return {key: report[key] for key in _RULE_REPORT_KEYS}


def _preview_by_difficulty(dry):
    return {
        key: {
            "label": value.get("label", ""),
            "target": value.get("target", 0),
            "fresh_candidates": value.get("fresh_candidates", 0),
            "history_candidates": value.get("history_candidates", 0),
            "used_excluded": value.get("used_excluded", 0),
            "available": value.get("available", 0),
            "missing": value.get("missing", 0),
            "selected": value.get("selected", 0),
            "reused": 0,
        }
        for key, value in (dry.get("by_difficulty") or {}).items()
    }


def _math_candidates(subject):
    """构造数学主题算法所需题源：知识点以「名称」传入，不带 ID。"""
    return [
        {
            "id": question.pk,
            "content": question.content,
            "question_type": question.question_type,
            "difficulty": question.difficulty,
            "knowledge_points": [
                point.name for point in question.knowledge_points.all()
            ],
        }
        for question in _candidate_queryset(subject).prefetch_related(
            "knowledge_points"
        )
    ]


def _c_candidates(subject):
    """6.9.57：构造 C 程序设计分区抽题所需题源（含题干用于分区）。"""
    return [
        {
            "id": question.pk,
            "content": question.content,
            "question_type": question.question_type,
            "difficulty": question.difficulty,
        }
        for question in _candidate_queryset(subject)
    ]


def _paper_report(result, subject):
    """把选题结果收敛为落库 selection_report；数学/C 额外保留可追溯明细。"""
    if _is_math_subject(subject) or _is_c_subject(subject):
        report = dict(result["selection_report"])
        report.update(
            {
                "ok": result["ok"],
                "total_selected": result["total_selected"],
                "total_missing": result["total_missing"],
                "total_reused": result["total_reused"],
                "message": result["message"],
                "by_difficulty": result.get("by_difficulty", {}),
            }
        )
        if _is_c_subject(subject):
            report["by_section"] = result.get("by_section", {})
        return report
    return {
        key: value
        for key, value in result.items()
        if key in _PAPER_REPORT_KEYS
    }


def _subject_result(subject, target_date, cutoff_date, paper):
    """单学科的只读生成状态（供状态接口与批量生成前检查复用）。

    6.9.43：学科存在生效自定义规则时走规则只读预演（不写库），
    同时返回 rule / by_type / missing_total 供管理员查看；无规则保持旧口径。
    """
    rule = active_rule_for(subject, target_date)
    if rule is not None:
        candidates = _rule_candidates(subject)
        used_ids = _recent_used_ids(target_date, cutoff_date, subject)
        dry = select_questions_by_rule(
            candidates,
            used_ids,
            rule.type_counts,
            rule.difficulty_counts,
            rng=random.Random(0),
        )
        snapshot = rule_snapshot(rule)
        return {
            "subject_id": subject.pk,
            "subject_name": subject.name,
            "available": len(candidates),
            "can_generate": bool(dry["ok"]),
            "has_paper": paper is not None,
            "paper_id": paper.pk if paper else None,
            "reason": "" if dry["ok"] else dry["message"],
            "by_difficulty": _preview_by_difficulty(dry),
            "by_type": dry["by_type"],
            "missing_total": dry["total_missing"],
            "dedup_excluded": dry["dedup_excluded"],
            "rule": {
                "id": rule.pk,
                "name": rule.name,
                "version": rule.version,
                "total_questions": rule.total_questions,
                "type_counts": snapshot["type_counts"],
                "difficulty_counts": snapshot["difficulty_counts"],
                "is_enabled": rule.is_enabled,
            },
        }

    candidates = list(
        _candidate_queryset(subject).values("id", "difficulty")
    )
    used_ids = _recent_used_ids(target_date, cutoff_date, subject)
    minimum = _minimum_candidates(subject)
    if _is_math_subject(subject):
        dry = select_math_paper_questions(
            _math_candidates(subject), used_ids, rng=random.Random(0)
        )
    elif _is_c_subject(subject):
        dry = select_c_paper_questions(
            _c_candidates(subject), used_ids, rng=random.Random(0)
        )
    else:
        dry = select_paper_questions(candidates, used_ids, rng=random.Random(0))

    if len(candidates) < minimum:
        reason = "approved 题数 %d < %d" % (len(candidates), minimum)
    elif not dry["ok"]:
        reason = dry["message"]
    else:
        reason = ""

    result = {
        "subject_id": subject.pk,
        "subject_name": subject.name,
        "available": len(candidates),
        "can_generate": len(candidates) >= minimum and dry["ok"],
        "has_paper": paper is not None,
        "paper_id": paper.pk if paper else None,
        "reason": reason,
        # 下列字段沿用旧 status 的 by_difficulty 口径，便于前端复用展示
        "by_difficulty": dry.get("by_difficulty", {}),
        "rule": None,
    }
    if _is_c_subject(subject):
        result["by_section"] = dry.get("by_section", {})
    return result
