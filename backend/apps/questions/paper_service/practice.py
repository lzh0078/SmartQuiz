"""专项练习卷：按条件抽题 / 自选题目组卷，答题即可看解析（6.9.63 拆自 paper_service.py）。"""

import random

from django.db import transaction

from ..models import DailyPaper, Question
from .core import (
    PaperGenerationError,
    _candidate_queryset,
    _fill_paper_items,
    _local_date,
)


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
