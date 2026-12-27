"""每日试卷服务共享基础：异常、报告保留键、日期/卷查询/候选题/填空（6.9.63 拆自 paper_service.py）。"""

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from ..c_paper_selection import C_SUBJECT_NAME, TOTAL_SLOTS as C_TOTAL_SLOTS
from ..math_paper_selection import MATH_SUBJECT_NAME, load_math_topic_config
from ..models import DailyPaper, PaperQuestion, Question, build_question_snapshot
from ..paper_selection import TOTAL_TARGET
from ..rule_service import active_rule_for


RETEST_DEFAULT_LIMIT = 10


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
