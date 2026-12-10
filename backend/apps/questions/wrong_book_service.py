"""错题沉淀服务（6.9.26）：判分后把结果写入错题池，并提供聚合/列表只读查询。

与 HTTP 层解耦，便于独立测试。核心规则：
  - 任意一次提交判错 -> 进入/更新错题池（同一 user+question 只有一条）；
  - 连续答对（跨 paper 聚合所有 AnswerRecord，按 submitted_at 从新到旧数，
    遇 False 停）达到 WrongQuestion.MASTERED_STREAK -> 写 mastered_at 软删除标记；
  - 已掌握后再答错 -> 清零 streak、清 mastered_at，重新进入未掌握列表。
"""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import AnswerRecord, WrongQuestion, build_question_snapshot


def recompute_correct_streak(user, question):
    """约束 A：按 question_id 跨所有 paper 聚合 AnswerRecord，
    按 submitted_at 从新到旧数连续 is_correct=True，遇 False 立即停止。

    绝不只看最新一条：必须回溯所有历史试卷的同一道题作答。
    """
    correct_flags = (
        AnswerRecord.objects.filter(user=user, question=question)
        .order_by("-submitted_at", "-id")
        .values_list("is_correct", flat=True)
    )
    streak = 0
    for is_correct in correct_flags:
        if is_correct:
            streak += 1
        else:
            break
    return streak


def record_answer(user, question, is_correct, user_answer, snapshot=None):
    """判分后调用一次，把作答沉淀进错题池。返回 WrongQuestion 或 None。

    - is_correct=False：进入/刷新错题池，答错次数 +1、最近答错时间刷新、
      streak 清零、mastered_at 清空（已掌握后再错则重新变为未掌握）；
    - is_correct=True：仅更新池中已有题的 streak；若从未答错过则不创建。
      snapshot 缺省时用当前题目生成，PaperSubmitView 会传入当时的题面快照。
    """
    now = timezone.now()
    snap = snapshot if snapshot is not None else build_question_snapshot(question)

    if not is_correct:
        with transaction.atomic():
            entry, created = WrongQuestion.objects.get_or_create(
                user=user,
                question=question,
                defaults={
                    "wrong_count": 1,
                    "last_wrong_at": now,
                    "correct_streak": 0,
                    "mastered_at": None,
                    "snapshot": snap,
                    "last_wrong_answer": user_answer,
                },
            )
            if not created:
                WrongQuestion.objects.filter(pk=entry.pk).update(
                    wrong_count=F("wrong_count") + 1,
                    last_wrong_at=now,
                    correct_streak=0,
                    mastered_at=None,
                    snapshot=snap,
                    last_wrong_answer=user_answer,
                )
                entry.refresh_from_db()
        return entry

    entry = WrongQuestion.objects.filter(user=user, question=question).first()
    if entry is None:
        # 从未答错过的题不进入错题池
        return None
    streak = recompute_correct_streak(user, question)
    changes = {"correct_streak": streak}
    if streak >= entry.MASTERED_STREAK and entry.mastered_at is None:
        changes["mastered_at"] = now
    WrongQuestion.objects.filter(pk=entry.pk).update(**changes)
    entry.refresh_from_db()
    return entry


def aggregate_by_knowledge_point(user):
    """按知识点聚合错题：每道错题对每个挂接知识点贡献一次计数。

    无知识点的题归入 kp_id=None 的“未分类”分组，保证错题不丢失。
    返回按 (未分类在后, kp_id 升序) 排列的列表。
    """
    entries = (
        WrongQuestion.objects.filter(user=user)
        .select_related("question")
        .prefetch_related("question__knowledge_points__subject")
    )
    groups = {}

    def ensure_group(kp_id, name, subject_id, subject_name):
        key = kp_id
        if key not in groups:
            groups[key] = {
                "knowledge_point_id": kp_id,
                "knowledge_point_name": name,
                "subject_id": subject_id,
                "subject_name": subject_name,
                "total": 0,
                "unmastered": 0,
                "mastered": 0,
                "last_wrong_at": None,
            }
        return groups[key]

    for entry in entries:
        points = list(entry.question.knowledge_points.all())
        targets = [
            (p.pk, p.name, p.subject_id, p.subject.name) for p in points
        ] or [(None, "未分类知识点", None, None)]
        for kp_id, name, subject_id, subject_name in targets:
            group = ensure_group(kp_id, name, subject_id, subject_name)
            group["total"] += 1
            if entry.mastered_at is not None:
                group["mastered"] += 1
            else:
                group["unmastered"] += 1
            wrong_at = entry.last_wrong_at
            if wrong_at is not None and (
                group["last_wrong_at"] is None or wrong_at > group["last_wrong_at"]
            ):
                group["last_wrong_at"] = wrong_at

    return sorted(
        groups.values(),
        key=lambda g: (g["knowledge_point_id"] is None, g["knowledge_point_id"] or 0),
    )


def list_wrong_questions(user, knowledge_point_id=None, include_mastered=False):
    """错题详情查询（只读）。默认只返回未掌握题；可按知识点过滤。"""
    queryset = (
        WrongQuestion.objects.filter(user=user)
        .select_related("question")
        .prefetch_related("question__knowledge_points")
    )
    if not include_mastered:
        queryset = queryset.filter(mastered_at__isnull=True)
    if knowledge_point_id is not None:
        queryset = queryset.filter(
            question__knowledge_points__id=knowledge_point_id
        ).distinct()
    return queryset.order_by("-last_wrong_at", "-id")
