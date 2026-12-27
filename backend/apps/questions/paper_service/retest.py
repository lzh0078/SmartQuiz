"""重练卷：题源=错题池，复用日常卷的抽题/快照/锁窗逻辑（6.9.63 拆自 paper_service.py）。"""

from django.db import IntegrityError, transaction

from ..models import AnswerRecord, DailyPaper, Question, WrongQuestion
from ..paper_selection import select_paper_questions
from .core import (
    PaperGenerationError,
    RETEST_DEFAULT_LIMIT,
    _fill_paper_items,
    _local_date,
)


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
