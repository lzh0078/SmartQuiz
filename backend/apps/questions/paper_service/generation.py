"""每日试卷生成（幂等创建 / 全学科批量 / 规则只读预览，6.9.63 拆自 paper_service.py）。"""

import random

from django.db import IntegrityError, transaction

from ..c_paper_selection import select_c_paper_questions
from ..math_paper_selection import MathTopicConfigError, select_math_paper_questions
from ..models import DailyPaper, Subject
from ..paper_selection import RECENT_DAYS, recent_cutoff_date, select_paper_questions
from ..rule_selection import select_questions_by_rule
from ..rule_service import active_rule_for
from .core import (
    PaperGenerationError,
    _candidate_queryset,
    _fill_paper_items,
    _is_c_subject,
    _is_math_subject,
    _local_date,
    _minimum_candidates,
    _paper_queryset,
    _recent_used_ids,
)
from .selection import (
    _c_candidates,
    _math_candidates,
    _paper_report,
    _preview_by_difficulty,
    _rule_candidates,
    _rule_paper_report,
)


def get_or_create_daily_paper(target_date=None, subject=None, rng=None):
    """生成指定日期的正式试卷（幂等）。

    返回 (paper, created)。
      - created=True：本次生成；
      - created=False：当日已有试卷，直接返回，不重复插入题目。

    subject=None 时保持旧行为（全库抽题 / 当日任意卷）；
    subject 给定时只生成该学科试卷，题目不跨学科。
    题库不足时抛出 PaperGenerationError，且不留下任何半份试卷
    （在事务内先算完选题，成功才创建 DailyPaper 与 PaperQuestion）。
    """
    target_date = _local_date(target_date)

    # 幂等快路径：已存在直接返回，不进入抽题。
    existing = _paper_queryset(target_date, subject).first()
    if existing is not None:
        return existing, False

    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)
    rule = active_rule_for(subject, target_date) if subject is not None else None
    if rule is not None:
        # 6.9.43：自定义规则模式（严格按题型 + 难度数量，仅用近 30 天未用题目）
        candidates = _rule_candidates(subject)
        used_ids = _recent_used_ids(target_date, cutoff_date, subject)
        result = select_questions_by_rule(
            candidates,
            used_ids,
            rule.type_counts,
            rule.difficulty_counts,
            rng=rng,
        )
        report_payload = _rule_paper_report(result, rule)
        if not result["ok"]:
            raise PaperGenerationError(result["message"], report=report_payload)
    else:
        candidates = list(
            _candidate_queryset(subject).values("id", "difficulty")
        )
        used_ids = _recent_used_ids(target_date, cutoff_date, subject)

        if _is_math_subject(subject):
            result = select_math_paper_questions(
                _math_candidates(subject), used_ids, rng=rng
            )
        elif _is_c_subject(subject):
            result = select_c_paper_questions(
                _c_candidates(subject), used_ids, rng=rng
            )
        else:
            result = select_paper_questions(candidates, used_ids, rng=rng)
        if not result["ok"]:
            # 失败不落库：没有创建 DailyPaper，自然没有半份试卷。
            raise PaperGenerationError(result["message"], report=result)
        report_payload = _paper_report(result, subject)

    # 预加载题目对象与快照，事务外完成只读工作，缩短写锁持有时间。
    question_ids = result["selected_ids"]
    questions = {
        q.pk: q
        for q in _candidate_queryset(subject).filter(pk__in=question_ids)
        .prefetch_related("options", "knowledge_points")
    }
    missing = [qid for qid in question_ids if qid not in questions]
    if missing:
        # 题库在抽题后被改动（禁用/删除），本次生成作废，不留半份试卷。
        raise PaperGenerationError(
            "题库在生成过程中发生变化，以下题目已不可用：%s"
            % "、".join(str(qid) for qid in missing),
            report=result,
            code="QUESTIONS_CHANGED",
        )

    try:
        with transaction.atomic():
            # 事务内再次检查，抵御检查与写入之间的并发创建。
            if _paper_queryset(target_date, subject).exists():
                existing = _paper_queryset(target_date, subject).first()
                return existing, False

            paper = DailyPaper.objects.create(
                paper_date=target_date,
                subject=subject,
                status=DailyPaper.STATUS_READY,
                source=DailyPaper.SOURCE_DAILY,
                owner=None,
                question_count=len(question_ids),
                selection_report=report_payload,
            )
            _fill_paper_items(paper, question_ids, questions)
            return paper, True
    except IntegrityError:
        # 唯一约束兜底：并发下另一进程已创建，回读并作为「已存在」返回。
        existing = _paper_queryset(target_date, subject).first()
        if existing is not None:
            return existing, False
        raise


def generate_all_subjects(target_date=None, rng=None):
    """遍历所有学科逐科出卷，返回每科结构化结果。

    单科失败/题量不足不影响其他学科；不抛异常（异常在条目内记录为 failed）。
    返回值形如：
      {subject_id, subject_name, status, paper_id, question_count, reason}
    其中 status 为 created / existing / skipped / failed。
    """
    target_date = _local_date(target_date)
    results = []
    for subject in Subject.objects.all().order_by("id"):
        entry = {
            "subject_id": subject.pk,
            "subject_name": subject.name,
            "status": "skipped",
            "paper_id": None,
            "question_count": 0,
            "reason": "",
        }
        existing = DailyPaper.objects.filter(
            paper_date=target_date, subject=subject
        ).first()
        if existing is not None:
            entry.update(
                status="existing",
                paper_id=existing.pk,
                question_count=existing.question_count,
                reason="当日已有试卷，未重复生成",
            )
            results.append(entry)
            continue

        available = _candidate_queryset(subject).count()
        minimum = _minimum_candidates(subject, target_date)
        if available < minimum:
            entry["reason"] = "approved 题数 %d < %d，跳过" % (
                available,
                minimum,
            )
            results.append(entry)
            continue

        try:
            paper, created = get_or_create_daily_paper(
                target_date=target_date, subject=subject, rng=rng
            )
        except PaperGenerationError as exc:
            entry["reason"] = exc.message
            results.append(entry)
            continue
        except MathTopicConfigError:
            # 主题配置是全局硬依赖：缺失/非法时直接报错，不静默回退旧逻辑。
            raise
        except Exception as exc:  # 单科异常不影响其他学科
            entry.update(status="failed", reason=str(exc))
            results.append(entry)
            continue

        entry.update(
            status="created" if created else "existing",
            paper_id=paper.pk,
            question_count=paper.question_count,
            reason="" if created else "当日已有试卷，未重复生成",
        )
        results.append(entry)
    return results


def preview_subject_rule(subject, config, target_date=None, rng=None):
    """6.9.43 规则只读预览：不创建 DailyPaper / PaperQuestion，不写任何业务表。

    config 为已通过 rule_service.validate_rule_config 的规则配置。
    """
    target_date = _local_date(target_date)
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)
    candidates = _rule_candidates(subject)
    used_ids = _recent_used_ids(target_date, cutoff_date, subject)
    result = select_questions_by_rule(
        candidates,
        used_ids,
        config["type_counts"],
        config["difficulty_counts"],
        rng=rng if rng is not None else random.Random(0),
    )
    existing = (
        DailyPaper.objects.filter(
            paper_date=target_date, subject=subject, source=DailyPaper.SOURCE_DAILY
        )
        .only("pk")
        .first()
    )
    return {
        "subject_id": subject.pk,
        "subject_name": subject.name,
        "paper_date": target_date.isoformat(),
        "configured": True,
        "total_questions": config["total_questions"],
        "total_required": result["total_required"],
        "available_total": len(candidates),
        "dedup_excluded": result["dedup_excluded"],
        "by_type": result["by_type"],
        "by_difficulty": _preview_by_difficulty(result),
        "cells": result["cells"],
        "can_generate": bool(result["ok"]),
        "missing_total": result["total_missing"],
        "max_assignable": result["max_assignable"],
        "message": result["message"],
        "has_paper": existing is not None,
        "paper_id": existing.pk if existing else None,
        "rule": {
            "name": config.get("name", "默认出卷规则"),
            "total_questions": config["total_questions"],
            "type_counts": config["type_counts"],
            "difficulty_counts": config["difficulty_counts"],
            "is_enabled": config.get("is_enabled", True),
            "effective_from": (
                config["effective_from"].isoformat()
                if config.get("effective_from")
                else None
            ),
            "effective_until": (
                config["effective_until"].isoformat()
                if config.get("effective_until")
                else None
            ),
            "note": config.get("note", ""),
        },
    }
