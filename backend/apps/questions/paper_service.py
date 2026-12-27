"""每日试卷生成服务。

集中实现：幂等（同日同学科唯一）、近 30 天防重复抽题（按学科隔离）、
题目快照、事务原子写入。业务逻辑与 HTTP 层解耦，便于独立测试与管理命令复用。

6.9.12：每个学科每天各出一份独立试卷。
  - subject=None 时保留旧行为（全库抽题 / 当日任意卷），兼容历史卷与既有调用；
  - subject 给定时只取该学科 approved 题，近 30 天去重也只看该学科；
  - 门槛：该学科可用 approved < 20 时跳过，不生成半张卷。

6.9.27：仅 subject.name == "数学" 的日常卷改走主题模式
  - 6 个固定主题槽 + 4 道附加题（共 10 题），主题顺序固定；
  - 数学门槛为 10 题，C 语言及其余学科仍是 6/10/4=20 题；
  - 重练卷、答题/提交/解锁、DailyPaperSerializer 字段一律不变。

6.9.45：数学日常卷对齐山西省专升本高等数学真题题型结构
  - 8 道单项选择题 + 5 道填空题 + 6 道解答题（共 19 题），各节考点按真题分布；
  - 命题配置仍由 math_paper_topics.json 提供，数学门槛随 total_slots 变为 19；
  - 其余学科（含 C 语言）、自定义出卷规则（6.9.43）、重练卷逻辑均不变。

6.9.57：C 程序设计日常卷对齐 2023/2024/2026 年山西省专升本 C 语言真题结构
  - 10 道单项选择题 + 10 道填空题 + 6 道程序阅读题 + 4 道程序设计题（共 30 题）；
  - 题库仍使用既有题型（single / fill / short_answer），由 c_paper_selection
    按题干特征分区抽题；C 学科门槛随之为 30，其余学科仍为 6/10/4=20 题。

关于 SQLite 并发：
    这里用 transaction.atomic + (paper_date, subject) 部分唯一约束保证
    「同一进程内」以及「能观察到唯一约束冲突」的场景下不会产生两份试卷。
    SQLite 的写锁是数据库级的，多进程并发写仍可能出现 database is locked；
    本服务捕获 IntegrityError 后回读已有试卷，保证重复执行安全，
    但不宣称已解决真实多进程高并发写问题（该问题需引入外部锁/队列，
    按既定技术决策 V1.0 不引入 Celery/Redis）。
"""

import random
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .c_paper_selection import (
    C_SUBJECT_NAME,
    TOTAL_SLOTS as C_TOTAL_SLOTS,
    select_c_paper_questions,
)
from .math_paper_selection import (
    MATH_SUBJECT_NAME,
    MathTopicConfigError,
    load_math_topic_config,
    select_math_paper_questions,
)
from .paper_selection import (
    RECENT_DAYS,
    TOTAL_TARGET,
    recent_cutoff_date,
    select_paper_questions,
)
from .rule_selection import select_questions_by_rule
from .rule_service import active_rule_for, rule_snapshot
from .models import (
    AnswerRecord,
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)

# 写入 selection_report 时保留的报告键（日常卷/重练卷共用）
_PAPER_REPORT_KEYS = (
    "ok",
    "total_selected",
    "total_missing",
    "total_reused",
    "message",
    "by_difficulty",
)

# 6.9.43：自定义规则抽题报告保留键（与旧报告键兼容重叠，额外保留规则快照）
_RULE_REPORT_KEYS = (
    "ok",
    "profile",
    "rule_id",
    "rule_version",
    "rule_snapshot",
    "total_required",
    "total_selected",
    "total_missing",
    "total_reused",
    "max_assignable",
    "dedup_excluded",
    "message",
    "by_type",
    "by_difficulty",
    "cells",
    "selected_by_type",
    "selected_by_difficulty",
)

# 重练卷默认题量（6.9.26：不分难度、保留知识点筛选）
RETEST_DEFAULT_LIMIT = 10


class PaperGenerationError(Exception):
    """试卷无法生成（题库不足等），携带结构化报告。"""

    def __init__(self, message, report=None, code="INSUFFICIENT_QUESTIONS"):
        self.message = message
        self.report = report or {}
        self.code = code
        super().__init__(message)


class AlreadyGenerated(Exception):
    """当日已有正式试卷，重复执行是安全的空操作。"""

    def __init__(self, paper):
        self.paper = paper
        super().__init__("该日期已存在正式试卷（ID=%s）" % paper.pk)


def _local_date(value):
    """把传入日期归一化为 date；None 时取 Asia/Shanghai 当日。"""
    if value is None:
        return timezone.localdate()
    return value


def _paper_queryset(target_date, subject=None):
    """指定日期的「日常卷」集合；subject=None 保持旧语义（该日任意一份）。

    6.9.62：只认 source=daily。此前不过滤来源，专项练习卷（source=practice，
    当日且可能带学科）或重练卷（source=retest，当日且 subject=NULL）会串入
    生成状态与幂等判断，导致「今日已出卷」误报或抽到非日常卷。
    """
    queryset = DailyPaper.objects.filter(
        paper_date=target_date, source=DailyPaper.SOURCE_DAILY
    )
    if subject is None:
        return queryset
    return queryset.filter(subject=subject)


def _recent_used_ids(target_date, cutoff_date, subject=None):
    """查询 [cutoff_date, target_date) 范围内已被使用的题目 ID。

    不含 target_date 当天：当天若有试卷会被幂等检查拦截，不会走到这里。
    6.9.12：给定 subject 时只统计该学科的卷，不同学科不互相占用去重额度。
    """
    queryset = PaperQuestion.objects.filter(
        paper__paper_date__gte=cutoff_date,
        paper__paper_date__lt=target_date,
    )
    if subject is not None:
        queryset = queryset.filter(paper__subject=subject)
    return set(queryset.values_list("question_id", flat=True))


def _candidate_queryset(subject=None):
    """参与抽题的候选题：必须同时满足「已发布」且「审核通过」。

    6.9.2-E：新增独立审核状态隔离。status=published 仅代表发布态，
    只有 review_status=approved 才允许进入正式抽题候选；审核状态为空
    或异常值一律不会被匹配，天然满足「异常状态不得参与」的要求。
    6.9.12：给定 subject 时只取该学科题目。
    """
    queryset = Question.objects.filter(
        status="published", review_status="approved"
    )
    if subject is not None:
        queryset = queryset.filter(subject=subject)
    return queryset.order_by("id")


def _is_math_subject(subject):
    """是否启用 6.9.27 数学主题出卷模式（按学科名识别，非硬编码 ID）。"""
    return subject is not None and subject.name == MATH_SUBJECT_NAME


def _is_c_subject(subject):
    """6.9.57：是否启用 C 程序设计真题结构出卷模式（按学科名识别）。"""
    return subject is not None and subject.name == C_SUBJECT_NAME


def _minimum_candidates(subject, target_date=None):
    """出卷门槛：有生效自定义规则时按规则总题数；否则数学按主题配置、C 按 30、其余保持 20。"""
    if subject is not None and target_date is not None:
        rule = active_rule_for(subject, target_date)
        if rule is not None:
            return rule.total_questions
    if _is_math_subject(subject):
        return load_math_topic_config()["total_slots"]
    if _is_c_subject(subject):
        return C_TOTAL_SLOTS
    return TOTAL_TARGET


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


def _fill_paper_items(paper, question_ids, questions):
    """把已选题目写成 PaperQuestion + 统一设置 30 分钟锁窗。

    日常卷与重练卷共用：快照生成、order/difficulty 落库、解锁时间计算
    完全一致，重练卷不另写一套答题/解锁逻辑。
    """
    snapshots = {
        qid: build_question_snapshot(questions[qid]) for qid in question_ids
    }
    PaperQuestion.objects.bulk_create(
        [
            PaperQuestion(
                paper=paper,
                question=questions[qid],
                order=index,
                difficulty=snapshots[qid]["difficulty"],
                snapshot=snapshots[qid],
            )
            for index, qid in enumerate(question_ids)
        ]
    )
    # 严格以实际写入的 generated_at 为基准 +30 分钟
    paper.answer_unlock_at = paper.generated_at + timedelta(minutes=30)
    paper.save(update_fields=["answer_unlock_at"])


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


def visible_papers_for_user(user, *, source=None):
    """6.9.36 用户隔离：日常卷全员共享；重练卷仅归属用户与管理员可见。

    DailyPaper.owner 只对 source=retest 有意义（日常卷为 NULL），因此不能
    简单地按 owner 过滤所有试卷，否则日常卷会对普通用户全部消失。

    6.9.61：从 views 迁入本模块，供试卷接口与首页汇总（dashboard_service）
    共用同一可见性口径，避免两处过滤条件分叉。
    """
    queryset = DailyPaper.objects.all()
    if not (getattr(user, "is_authenticated", False) and user.is_staff):
        queryset = queryset.filter(
            Q(source=DailyPaper.SOURCE_DAILY) | Q(owner=user)
        )
    if source is not None:
        queryset = queryset.filter(source=source)
    return queryset


def generation_status_summary(target_date=None):
    """当日生成状态顶层字段（不含按学科明细），只读、不写库。

    6.9.61：从 get_generation_status 拆出，首页汇总只需要 has_paper / can_generate，
    避免为按学科明细支付整卷预演开销。字段与语义与原 get_generation_status
    顶层完全一致（has_paper / paper_id / by_difficulty / total_available /
    can_generate / message / paper_date）。
    """
    target_date = _local_date(target_date)
    existing = _paper_queryset(target_date).first()
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)

    candidates = list(_candidate_queryset().values("id", "difficulty"))
    used_ids = _recent_used_ids(target_date, cutoff_date)

    by_difficulty = {}
    total_available = 0
    for difficulty in (1, 2, 3):
        pool = [c for c in candidates if c["difficulty"] == difficulty]
        fresh = [c for c in pool if c["id"] not in used_ids]
        history = [c for c in pool if c["id"] in used_ids]
        by_difficulty[str(difficulty)] = {
            "available": len(pool),
            "fresh_candidates": len(fresh),
            "history_candidates": len(history),
        }
        total_available += len(pool)

    # 用充足随机源做一次干跑，复用同一套算法判定是否可生成。
    dry = select_paper_questions(candidates, used_ids, rng=random.Random(0))
    return {
        "paper_date": target_date.isoformat(),
        "has_paper": existing is not None,
        "paper_id": existing.pk if existing else None,
        "by_difficulty": by_difficulty,
        "total_available": total_available,
        "can_generate": dry["ok"],
        "message": dry["message"],
    }


def get_generation_status_by_subject(target_date=None):
    """按学科返回当日可用题数 / 是否可出卷 / 已有卷 ID（只读）。

    返回列表按学科 ID 升序；没有任何学科时返回空列表。
    """
    target_date = _local_date(target_date)
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)
    results = []
    for subject in Subject.objects.all().order_by("id"):
        paper = _paper_queryset(target_date, subject).first()
        results.append(
            _subject_result(subject, target_date, cutoff_date, paper)
        )
    return results


def get_generation_status_brief(target_date=None):
    """6.9.62：状态接口轻量模式（每日试卷页使用），只读、不写库。

    与 get_generation_status 的差异：
      - 顶层字段完全一致（含 by_difficulty / can_generate / message）；
      - subjects 仅返回「是否已出卷」清单（subject_id / subject_name /
        has_paper / paper_id / can_generate），不做逐学科整卷预演；
      - 仅当「目标日期就是今天且该学科尚无卷」时，才为该学科补跑只读预演
        得到准确的 can_generate / reason（空态提示需要）；已有卷或历史/其他
        日期一律不跑昂贵预演，can_generate 记 None。
    """
    target_date = _local_date(target_date)
    data = generation_status_summary(target_date)
    is_today = target_date == timezone.localdate()
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)
    subjects = []
    for subject in Subject.objects.all().order_by("id"):
        paper = _paper_queryset(target_date, subject).first()
        entry = {
            "subject_id": subject.pk,
            "subject_name": subject.name,
            "has_paper": paper is not None,
            "paper_id": paper.pk if paper else None,
            "can_generate": None,
        }
        if paper is None and is_today:
            detail = _subject_result(subject, target_date, cutoff_date, None)
            entry["can_generate"] = detail["can_generate"]
            entry["reason"] = detail["reason"]
        subjects.append(entry)
    data["subjects"] = subjects
    return data


def get_generation_status(target_date=None):
    """返回指定日期的生成状态与题库可用量（只读，不写库）。

    顶层字段保持旧契约（has_paper / paper_id / by_difficulty /
    total_available / can_generate / message / paper_date 一个不少），
    只新增 subjects 数组（按学科明细）。

    6.9.61：顶层字段由 generation_status_summary 计算，本函数追加 subjects。
    """
    target_date = _local_date(target_date)
    data = generation_status_summary(target_date)
    data["subjects"] = get_generation_status_by_subject(target_date)
    return data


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


# ---------------------------------------------------------------------------
# 6.9.26 重练卷：题源=错题池，复用日常卷的抽题/快照/锁窗逻辑
# ---------------------------------------------------------------------------


def _retest_unsubmitted_paper(user, target_date, knowledge_point_id):
    """幂等约束 B：当天该用户已有「未提交」的 retest 卷则复用。

    未提交 = 该卷下没有任何该用户的 AnswerRecord。按知识点筛选条件区分，
    不同知识点筛选条件视为不同重练需求，不复用彼此的卷。
    """
    queryset = DailyPaper.objects.filter(
        paper_date=target_date,
        source=DailyPaper.SOURCE_RETEST,
        owner=user,
    ).order_by("-created_at")
    for paper in queryset:
        report = paper.selection_report or {}
        if report.get("knowledge_point_id") != knowledge_point_id:
            continue
        if AnswerRecord.objects.filter(paper=paper, user=user).exists():
            continue  # 已提交 -> 不再复用
        return paper
    return None


def get_or_create_retest_paper(
    user, knowledge_point_id=None, limit=RETEST_DEFAULT_LIMIT, rng=None
):
    """从错题池抽题生成重练卷，返回 (paper, created)。

    与日常卷的差异**仅在题源**：
      - 题源 = 该用户错题池未掌握题（WrongQuestion.mastered_at IS NULL）；
      - 30 天去重**不适用**：错题本来就是重复练，used_ids 显式传空集合，
        不去重（绝不把错题因「近 30 天用过」排除掉）；
      - 题量默认 10，不分难度配比：把全部候选 difficulty 统一置 1，
        用 {1: limit} 作为 targets 复用同一套 select_paper_questions 算法；
      - 可按知识点筛选（knowledge_point_id）。
    其余（快照、PaperQuestion 落库、generated_at+30min 锁窗、作答/提交/
    解锁接口）全部复用日常卷逻辑，PaperAnswerView 无任何 source 分支。
    """
    target_date = _local_date(None)
    knowledge_point_id = int(knowledge_point_id) if knowledge_point_id else None

    # 幂等约束 B
    existing = _retest_unsubmitted_paper(user, target_date, knowledge_point_id)
    if existing is not None:
        return existing, False

    wrong_qs = WrongQuestion.objects.filter(
        user=user, mastered_at__isnull=True
    ).values_list("question_id", flat=True)
    if knowledge_point_id is not None:
        wrong_qs = wrong_qs.filter(
            question__knowledge_points__id=knowledge_point_id
        ).distinct()
    wrong_ids = list(wrong_qs.order_by("question_id"))

    # 题量不超过池中未掌握题数；不足时按实际数量出卷（重练卷不做「半张卷」门槛）
    actual_limit = min(limit, len(wrong_ids))
    if actual_limit <= 0:
        raise PaperGenerationError(
            "错题池中没有未掌握的题，无法生成重练卷",
            report={"available": 0, "message": "错题池为空"},
            code="NO_WRONG_QUESTIONS",
        )

    # 不分难度：全部 candidates 统一 difficulty=1，用 {1: actual_limit} 抽取。
    # 注意：这只是「难度配比简化」，抽题算法本身仍是 select_paper_questions。
    candidates = [{"id": qid, "difficulty": 1} for qid in wrong_ids]
    used_ids = set()  # 30 天去重对错题池不适用，显式关闭
    result = select_paper_questions(
        candidates, used_ids, targets={1: actual_limit}, rng=rng
    )
    if not result["ok"]:
        raise PaperGenerationError(result["message"], report=result)

    question_ids = result["selected_ids"]
    questions = {
        q.pk: q
        for q in Question.objects.filter(pk__in=question_ids)
        .prefetch_related("options", "knowledge_points")
    }
    missing = [qid for qid in question_ids if qid not in questions]
    if missing:
        raise PaperGenerationError(
            "错题池中的题目已不可用：%s" % "、".join(str(qid) for qid in missing),
            report=result,
            code="QUESTIONS_CHANGED",
        )

    try:
        with transaction.atomic():
            # 事务内再查一次，抵御重复点击/并发生成（约束 B）
            existing = _retest_unsubmitted_paper(user, target_date, knowledge_point_id)
            if existing is not None:
                return existing, False

            paper = DailyPaper.objects.create(
                paper_date=target_date,
                subject=None,  # 重练卷可跨知识点/学科，不绑定单一学科
                status=DailyPaper.STATUS_READY,
                source=DailyPaper.SOURCE_RETEST,
                owner=user,
                question_count=len(question_ids),
                selection_report={
                    "kind": "retest",
                    "knowledge_point_id": knowledge_point_id,
                    "limit": limit,
                    "excluded_recent_dedup": True,
                    "difficulty_split": False,
                    "by_difficulty": result.get("by_difficulty", {}),
                    "total_selected": result.get("total_selected", 0),
                    "message": result.get("message", ""),
                },
            )
            _fill_paper_items(paper, question_ids, questions)
            return paper, True
    except IntegrityError:
        existing = _retest_unsubmitted_paper(user, target_date, knowledge_point_id)
        if existing is not None:
            return existing, False
        raise


# ---------------------------------------------------------------------------
# 6.9.52 专项练习卷：按条件抽题 / 自选题目组卷，答题即可看解析
# ---------------------------------------------------------------------------


PRACTICE_DEFAULT_LIMIT = 10
PRACTICE_MAX_LIMIT = 50


def practice_candidate_queryset(
    subject_id=None,
    knowledge_point_ids=None,
    question_types=None,
    difficulty=None,
    search=None,
):
    """专项练习候选题：与日常卷同一双门禁（published + approved）。

    支持学科、知识点（多选）、题型（多选）、难度、题干关键词过滤；
    返回按 id 升序的 QuerySet（调用方负责计数与抽样）。
    """
    queryset = _candidate_queryset(subject_id)
    if knowledge_point_ids:
        queryset = queryset.filter(
            knowledge_points__id__in=list(knowledge_point_ids)
        ).distinct()
    if question_types:
        queryset = queryset.filter(question_type__in=list(question_types))
    if difficulty:
        queryset = queryset.filter(difficulty=difficulty)
    if search:
        queryset = queryset.filter(content__icontains=search)
    return queryset.order_by("id")


def create_practice_paper(
    user,
    *,
    subject_id=None,
    knowledge_point_ids=None,
    question_types=None,
    difficulty=None,
    limit=PRACTICE_DEFAULT_LIMIT,
    question_ids=None,
    search=None,
    rng=None,
):
    """生成一份专项练习卷（每次新建，不做「未提交即复用」幂等）。

    两种组卷方式：
      - 自选题目（question_ids 非空）：按传入顺序成卷，题目必须存在、已发布、
        审核通过；上限 PRACTICE_MAX_LIMIT；
      - 条件抽题：按 subject/知识点/题型/难度/关键词筛出候选后随机抽取
        min(limit, 候选数) 道，不按难度配比、不做 30 天去重。

    与日常卷/重练卷共用 DailyPaper + PaperQuestion 快照结构：
      - source=practice、owner=该用户（仅本人与管理员可见）；
      - 答案即时可看：answer_unlock_at 写为生成时刻（PaperAnswerView 判定
        now >= unlock_at 即放行，不改动该接口任何逻辑）；
      - 逐题作答/判分/错题本沉淀走独立接口（答题即反馈），不经过整卷提交。
    """
    rng = rng if rng is not None else random.Random()
    target_date = _local_date(None)

    if question_ids:
        ordered = []
        for raw in question_ids:
            qid = int(raw)
            if qid not in ordered:
                ordered.append(qid)
        if not ordered:
            raise PaperGenerationError(
                "请选择至少一道题目", report={"available": 0}, code="NO_CANDIDATES"
            )
        if len(ordered) > PRACTICE_MAX_LIMIT:
            raise PaperGenerationError(
                "自选题目一次最多 %d 道" % PRACTICE_MAX_LIMIT,
                report={"requested": len(ordered)},
                code="TOO_MANY_QUESTIONS",
            )
        found = {
            q.pk: q
            for q in Question.objects.filter(pk__in=ordered).prefetch_related(
                "options", "knowledge_points"
            )
        }
        missing = [qid for qid in ordered if qid not in found]
        if missing:
            raise PaperGenerationError(
                "部分题目不存在：%s" % "、".join(str(qid) for qid in missing),
                report={"missing": missing},
                code="QUESTIONS_CHANGED",
            )
        unavailable = [
            qid
            for qid in ordered
            if not (
                found[qid].status == "published"
                and found[qid].review_status == "approved"
            )
        ]
        if unavailable:
            raise PaperGenerationError(
                "部分题目当前不可用于练习：%s"
                % "、".join(str(qid) for qid in unavailable),
                report={"unavailable": unavailable},
                code="QUESTIONS_UNAVAILABLE",
            )
        question_ids_selected = ordered
        questions = found
        mode = "manual"
        # 自选题目若全部同属一个学科则记录该学科，否则为跨学科（subject=NULL）
        subjects = {found[qid].subject_id for qid in ordered}
        effective_subject_id = next(iter(subjects)) if len(subjects) == 1 else None
        if subject_id is None and effective_subject_id is not None:
            subject_id = effective_subject_id
    else:
        queryset = practice_candidate_queryset(
            subject_id=subject_id,
            knowledge_point_ids=knowledge_point_ids,
            question_types=question_types,
            difficulty=difficulty,
            search=search,
        )
        candidate_ids = list(queryset.values_list("id", flat=True))
        if not candidate_ids:
            raise PaperGenerationError(
                "没有符合条件的题目，无法生成练习卷",
                report={"available": 0},
                code="NO_CANDIDATES",
            )
        actual = min(int(limit), len(candidate_ids))
        picked = rng.sample(candidate_ids, actual)
        questions = {
            q.pk: q
            for q in Question.objects.filter(pk__in=picked).prefetch_related(
                "options", "knowledge_points"
            )
        }
        question_ids_selected = picked
        mode = "filter"

    with transaction.atomic():
        paper = DailyPaper.objects.create(
            paper_date=target_date,
            subject_id=subject_id,
            status=DailyPaper.STATUS_READY,
            source=DailyPaper.SOURCE_PRACTICE,
            owner=user,
            question_count=len(question_ids_selected),
            selection_report={
                "kind": "practice",
                "mode": mode,
                "subject_id": subject_id,
                "knowledge_point_ids": list(knowledge_point_ids or []),
                "question_types": list(question_types or []),
                "difficulty": difficulty,
                "search": search or "",
                "limit": int(limit),
                "total_selected": len(question_ids_selected),
                "message": "已生成 %d 道练习题的专项练习卷" % len(question_ids_selected),
            },
        )
        _fill_paper_items(paper, question_ids_selected, questions)
        # 练习卷即时解锁：覆盖 _fill_paper_items 写入的 +30 分钟锁窗
        paper.answer_unlock_at = paper.generated_at
        paper.save(update_fields=["answer_unlock_at"])
    return paper
