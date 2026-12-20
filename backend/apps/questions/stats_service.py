"""学习统计服务（6.9.53）：正确率趋势、薄弱知识点、错题重练进度。

只读聚合，不改动任何数据；所有口径均以当前登录用户为范围：
  - 正确率趋势：按答题提交时间（Asia/Shanghai 自然日）统计每日作答数与正确率，
    含无作答的日期（answered=0、accuracy=None），方便前端画出连续时间轴；
  - 薄弱知识点：按题目挂接的主知识点聚合历史作答（答对/答错/正确率），
    并附上该知识点当前未掌握的错题数，按「正确率升序、答错数降序」排序；
  - 错题重练进度：错题池总数/未掌握/已掌握/掌握率、差 1 次答对即掌握的题数、
    近 7 天新掌握题数，以及重练卷（source=retest）的作答次数与正确率。
"""

from datetime import datetime, time, timedelta

from django.utils import timezone

from .models import AnswerRecord, DailyPaper, Question, WrongQuestion

TREND_DEFAULT_DAYS = 14
TREND_MAX_DAYS = 30
WEAK_DEFAULT_LIMIT = 5
WEAK_MAX_LIMIT = 20
RECENT_MASTERED_DAYS = 7


def _rate(correct, total):
    """正确率（百分数，保留 1 位小数）；无样本返回 None，由前端展示为「—」。"""
    if not total:
        return None
    return round(correct * 100.0 / total, 1)


def _local_date(value):
    if value is None:
        return None
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.date()


def clamp_trend_days(value, default=TREND_DEFAULT_DAYS):
    try:
        days = int(value)
    except (TypeError, ValueError):
        return default
    if days < 1:
        return default
    return min(days, TREND_MAX_DAYS)


def clamp_weak_limit(value, default=WEAK_DEFAULT_LIMIT):
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return default
    if limit < 1:
        return default
    return min(limit, WEAK_MAX_LIMIT)


def _answer_rows(user):
    """一次取出该用户全部作答：(提交自然日, 是否答对, 题目 id)，按时间升序。"""
    rows = (
        AnswerRecord.objects.filter(user=user)
        .order_by("submitted_at", "id")
        .values_list("submitted_at", "is_correct", "question_id")
    )
    return [(_local_date(ts), bool(ok), qid) for ts, ok, qid in rows]


def _build_overview(rows, today):
    total = len(rows)
    correct = sum(1 for _, ok, _ in rows if ok)
    dates = {d for d, _, _ in rows if d is not None}
    # 连续学习天数：今天有作答从今天往前数；今天还没答则从昨天往前数（不打断连续）
    streak_days = 0
    cursor = today if today in dates else today - timedelta(days=1)
    while cursor in dates:
        streak_days += 1
        cursor -= timedelta(days=1)
    return {
        "total_answered": total,
        "correct_count": correct,
        "wrong_count": total - correct,
        "accuracy": _rate(correct, total),
        "today_answered": sum(1 for d, _, _ in rows if d == today),
        "active_days": len(dates),
        "streak_days": streak_days,
    }


def _build_trend(rows, today, days):
    start = today - timedelta(days=days - 1)
    buckets = {
        start + timedelta(days=offset): {"answered": 0, "correct": 0}
        for offset in range(days)
    }
    for day, ok, _ in rows:
        bucket = buckets.get(day)
        if bucket is None:
            continue
        bucket["answered"] += 1
        if ok:
            bucket["correct"] += 1
    trend = []
    for day in sorted(buckets):
        item = buckets[day]
        trend.append(
            {
                "date": day.isoformat(),
                "label": day.strftime("%m-%d"),
                "answered": item["answered"],
                "correct": item["correct"],
                "accuracy": _rate(item["correct"], item["answered"]),
            }
        )
    range_answered = sum(item["answered"] for item in trend)
    range_correct = sum(item["correct"] for item in trend)
    summary = {
        "days": days,
        "start_date": start.isoformat(),
        "end_date": today.isoformat(),
        "answered": range_answered,
        "correct": range_correct,
        "accuracy": _rate(range_correct, range_answered),
    }
    return trend, summary


def _build_weak_points(user, rows, limit):
    """按知识点聚合历史作答 + 当前未掌握错题，返回最薄弱的若干个知识点。"""
    question_ids = {qid for _, _, qid in rows}
    kp_of_question = {}
    if question_ids:
        questions = Question.objects.filter(pk__in=question_ids).prefetch_related(
            "knowledge_points__subject"
        )
        for question in questions:
            kp_of_question[question.pk] = [
                (kp.pk, kp.name, kp.subject_id, kp.subject.name if kp.subject_id else None)
                for kp in question.knowledge_points.all()
            ]

    groups = {}

    def ensure_group(kp_id, name, subject_id, subject_name):
        if kp_id not in groups:
            groups[kp_id] = {
                "knowledge_point_id": kp_id,
                "knowledge_point_name": name,
                "subject_id": subject_id,
                "subject_name": subject_name,
                "answered": 0,
                "correct": 0,
                "unmastered": 0,
                "mastered": 0,
                "last_wrong_at": None,
            }
        return groups[kp_id]

    unclassified = (None, "未分类知识点", None, None)
    for _, ok, qid in rows:
        targets = kp_of_question.get(qid) or [unclassified]
        for kp_id, name, subject_id, subject_name in targets:
            group = ensure_group(kp_id, name, subject_id, subject_name)
            group["answered"] += 1
            if ok:
                group["correct"] += 1

    entries = WrongQuestion.objects.filter(user=user).prefetch_related(
        "question__knowledge_points__subject"
    )
    for entry in entries:
        points = list(entry.question.knowledge_points.all())
        targets = (
            [(p.pk, p.name, p.subject_id, p.subject.name if p.subject_id else None) for p in points]
            or [unclassified]
        )
        for kp_id, name, subject_id, subject_name in targets:
            group = ensure_group(kp_id, name, subject_id, subject_name)
            if entry.mastered_at is not None:
                group["mastered"] += 1
            else:
                group["unmastered"] += 1
            if entry.last_wrong_at is not None and (
                group["last_wrong_at"] is None
                or entry.last_wrong_at > group["last_wrong_at"]
            ):
                group["last_wrong_at"] = entry.last_wrong_at

    weak = []
    for group in groups.values():
        wrong = group["answered"] - group["correct"]
        if wrong <= 0:
            continue
        group["wrong"] = wrong
        group["accuracy"] = _rate(group["correct"], group["answered"])
        weak.append(group)

    weak.sort(
        key=lambda g: (
            g["accuracy"],
            -g["wrong"],
            -g["answered"],
            g["knowledge_point_id"] is None,
            g["knowledge_point_id"] or 0,
        )
    )
    return weak[:limit]


def _build_review_progress(user, now):
    entries = list(
        WrongQuestion.objects.filter(user=user).values_list(
            "mastered_at", "correct_streak", "last_wrong_at"
        )
    )
    total = len(entries)
    mastered = sum(1 for mastered_at, _, _ in entries if mastered_at is not None)
    unmastered = total - mastered
    almost = sum(
        1
        for mastered_at, streak, _ in entries
        if mastered_at is None and 0 < streak < WrongQuestion.MASTERED_STREAK
    )
    recent_cutoff = now - timedelta(days=RECENT_MASTERED_DAYS)
    recent_mastered = sum(
        1 for mastered_at, _, _ in entries if mastered_at is not None and mastered_at >= recent_cutoff
    )
    last_wrong_at = max(
        (wrong_at for _, _, wrong_at in entries if wrong_at is not None), default=None
    )

    retest_papers = DailyPaper.objects.filter(
        owner=user, source=DailyPaper.SOURCE_RETEST
    ).count()
    retest_records = AnswerRecord.objects.filter(
        user=user,
        paper__owner=user,
        paper__source=DailyPaper.SOURCE_RETEST,
    )
    retest_answered = retest_records.count()
    retest_correct = retest_records.filter(is_correct=True).count()
    return {
        "total": total,
        "unmastered": unmastered,
        "mastered": mastered,
        "mastery_rate": _rate(mastered, total),
        "almost_mastered": almost,
        "recent_mastered": recent_mastered,
        "recent_mastered_days": RECENT_MASTERED_DAYS,
        "mastered_streak": WrongQuestion.MASTERED_STREAK,
        "last_wrong_at": last_wrong_at,
        "retest_paper_count": retest_papers,
        "retest_answered": retest_answered,
        "retest_correct": retest_correct,
        "retest_accuracy": _rate(retest_correct, retest_answered),
    }


def build_learning_stats(user, days=TREND_DEFAULT_DAYS, weak_limit=WEAK_DEFAULT_LIMIT, now=None):
    """生成学习统计总览（只读）。"""
    now = now or timezone.now()
    today = _local_date(now)
    days = clamp_trend_days(days)
    weak_limit = clamp_weak_limit(weak_limit)
    rows = _answer_rows(user)
    overview = _build_overview(rows, today)
    trend, trend_summary = _build_trend(rows, today, days)
    return {
        "generated_at": now,
        "overview": overview,
        "range": trend_summary,
        "trend": trend,
        "weak_points": _build_weak_points(user, rows, weak_limit),
        "review_progress": _build_review_progress(user, now),
    }
