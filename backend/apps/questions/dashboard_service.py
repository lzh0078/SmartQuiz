"""首页汇总服务（6.9.61）：把首页四张卡片聚合成一次只读请求。

背景：6.9.61 之前首页 DashboardView 进入/刷新时要发一长串请求：
  - 「题目总数」拉全量 /api/questions/（2695 题、约 0.86 MB JSON）只为取 length；
  - 「我的作答」先取 /api/papers/，再逐卷**串行**请求最多 30 次
    /api/papers/<id>/answers/（每次还要 prefetch 题目快照 + 作答记录）；
  - 「今日试卷」先取 /api/papers/status/ 再取 /api/papers/<id>/。
生产是单进程 uvicorn，公网/弱网下每个往返乘以 30+，登录后首次进入与
点「刷新」要等数秒。

本模块用少量 COUNT / 索引查询一次返回同样口径的数字（只读、不改任何数据）：
  - counts：questions / subjects 总数（与旧接口 len(...) 一致：全部题目 / 全部学科）；
  - mine：最近 30 份「可见且非练习卷」中已解锁卷的当前用户作答数与答对数，
    与旧前端「取最近 30 卷 → 逐卷答案接口 200 才统计 submitted / is_correct」口径一致；
  - today：今日可见试卷的 has_paper / can_generate / 有卷学科数，
    以及默认卷（有学科卷时取 Subject.id 最小的学科卷，兼容旧前端默认 tab）
    的 paper_id / question_count / answer_unlock_at。
"""

from django.db.models import Count, Q
from django.utils import timezone

from .models import AnswerRecord, DailyPaper, Question, Subject
from .paper_service import generation_status_summary, visible_papers_for_user

RECENT_PAPER_LIMIT = 30


def _build_mine(user, now):
    """最近 30 份可见非练习卷中已解锁卷的作答统计（口径同旧前端逐卷聚合）。

    6.9.67：作答数与答对数由两次 count() 合并为一次条件聚合，减少一次查询。
    """
    recent = list(
        visible_papers_for_user(user)
        .exclude(source=DailyPaper.SOURCE_PRACTICE)
        .order_by("-paper_date", "-id")
        .values_list("id", "answer_unlock_at")[:RECENT_PAPER_LIMIT]
    )
    readable_ids = [
        paper_id
        for paper_id, unlock_at in recent
        if unlock_at is not None and unlock_at <= now
    ]
    totals = AnswerRecord.objects.filter(user=user, paper_id__in=readable_ids).aggregate(
        answered=Count("id"),
        correct=Count("id", filter=Q(is_correct=True)),
    )
    return {
        "papers_considered": len(recent),
        "readable": len(readable_ids),
        "answered": totals["answered"] or 0,
        "correct": totals["correct"] or 0,
    }


def _build_today(user, today):
    """今日试卷卡片数据：只看当前用户可见的今日试卷。

    与 /api/papers/status/ + /api/papers/<id>/ 两步查询的旧前端口径对齐：
      - 有卷学科 = 今日可见卷中带 subject 的学科（每科取 id 最小的一份，与状态接口
        按 Subject.id 升序取首份一致）；
      - 默认卷 = 第一个有卷学科的卷；若只有历史无学科综合卷则退回今日首份可见卷；
      - can_generate 仅在今日无卷时用于提示，复用状态接口的顶层干跑判定
        （generation_status_summary 已把按学科明细的昂贵预演拆出）。
    """
    status = generation_status_summary(today)
    today_papers = list(
        visible_papers_for_user(user)
        .filter(paper_date=today)
        .order_by("subject_id", "id")
    )

    subject_papers = []
    seen_subjects = set()
    for paper in today_papers:
        if paper.subject_id is None or paper.subject_id in seen_subjects:
            continue
        seen_subjects.add(paper.subject_id)
        subject_papers.append(paper)

    if not today_papers:
        return {
            "has_paper": False,
            "can_generate": bool(status["can_generate"]),
            "subject_count": 0,
            "paper_id": None,
            "question_count": None,
            "answer_unlock_at": None,
        }

    paper = subject_papers[0] if subject_papers else today_papers[0]
    return {
        "has_paper": True,
        "can_generate": bool(status["can_generate"]),
        "subject_count": len(subject_papers),
        "paper_id": paper.pk,
        "question_count": paper.question_count,
        "answer_unlock_at": paper.answer_unlock_at,
    }


def build_dashboard_summary(user, now=None):
    """生成首页汇总（只读）。now 可注入，便于测试时间口径。"""
    now = now or timezone.now()
    today = timezone.localdate(now)
    return {
        "generated_at": now,
        "counts": {
            "questions": Question.objects.count(),
            "subjects": Subject.objects.count(),
        },
        "mine": _build_mine(user, now),
        "today": _build_today(user, today),
    }
