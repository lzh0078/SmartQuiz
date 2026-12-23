"""试卷反馈报告服务（6.9.56）。

提交每日试卷后，聚合「当前用户 + 单份试卷」的完成情况、对错结果与需要补习的
知识点，供前端反馈报告弹窗展示。只读，不修改任何作答/试卷/错题数据。

安全边界（沿用 6.9.2-E 30 分钟答案锁）：
  - 未解锁（now < answer_unlock_at 或未设置解锁时间）：仅返回完成情况
    （总题数/已答/未答/未答题号），result 与 tutoring 一律为 None，
    不泄露对错、标准答案、解析与知识点；
  - 已解锁：返回逐题对错、用户作答、标准答案、解析、正确率，以及按答错题目
    的知识点聚合出的「需要补习的部分」。
"""

from django.utils import timezone

from .models import AnswerRecord

RESULT_CORRECT = "correct"
RESULT_WRONG = "wrong"
RESULT_UNANSWERED = "unanswered"
UNCLASSIFIED_NAME = "未分类知识点"
SOURCE_LABELS = {
    "daily": "日常卷",
    "retest": "重练卷",
    "practice": "练习卷",
}


def _rate(part, total):
    """百分数（保留 1 位小数）；分母为 0 返回 None。"""
    if not total:
        return None
    return round(part * 100.0 / total, 1)


def _snapshot_of(item):
    return item.snapshot if isinstance(item.snapshot, dict) else {}


def _question_knowledge_points(item):
    """题目挂接的知识点：优先使用试卷快照（冻结当时标注），无快照回退题库当前值。

    返回 [(knowledge_point_id, name), ...]；没有任何知识点时归入「未分类知识点」。
    """
    points = []
    seen = set()
    for kp in _snapshot_of(item).get("knowledge_points") or []:
        if isinstance(kp, dict):
            kp_id = kp.get("id")
            name = kp.get("name")
        else:
            kp_id = None
            name = kp
        if not name:
            continue
        name = str(name)
        key = (kp_id, name)
        if key in seen:
            continue
        seen.add(key)
        points.append((kp_id, name))
    if not points:
        for kp in item.question.knowledge_points.all():
            key = (kp.pk, kp.name)
            if key in seen:
                continue
            seen.add(key)
            points.append(key)
    if not points:
        points.append((None, UNCLASSIFIED_NAME))
    return points


def _build_tutoring(result_items, paper):
    """按答错题目的知识点聚合「需要补习的部分」，按答错题数降序。"""
    groups = {}
    for row in result_items:
        if row["result"] != RESULT_WRONG:
            continue
        q_item = row
        for point in q_item["knowledge_points"]:
            key = point["id"]
            group = groups.get(key)
            if group is None:
                group = {
                    "knowledge_point_id": point["id"],
                    "knowledge_point_name": point["name"],
                    "subject_id": paper.subject_id,
                    "subject_name": paper.subject.name if paper.subject_id else None,
                    "wrong_count": 0,
                    "question_ids": [],
                    "question_numbers": [],
                }
                groups[key] = group
            group["wrong_count"] += 1
            if q_item["question_id"] not in group["question_ids"]:
                group["question_ids"].append(q_item["question_id"])
                group["question_numbers"].append(q_item["number"])
    return sorted(
        groups.values(),
        key=lambda g: (
            -g["wrong_count"],
            g["knowledge_point_id"] is None,
            g["knowledge_point_id"] or 0,
            g["knowledge_point_name"],
        ),
    )


def build_paper_report(user, paper, now=None):
    """生成单份试卷的反馈报告（只读）。

    user 为当前登录用户；paper 为已通过可见性校验的 DailyPaper。
    """
    now = now or timezone.now()
    items = list(
        paper.items.select_related("question__subject")
        .prefetch_related("question__knowledge_points")
        .order_by("order", "id")
    )
    records = {
        rec.question_id: rec
        for rec in AnswerRecord.objects.filter(paper=paper, user=user)
    }
    unlock_at = paper.answer_unlock_at
    unlocked = bool(unlock_at is not None and now >= unlock_at)
    if unlock_at is None:
        remaining_seconds = None
    elif unlocked:
        remaining_seconds = 0
    else:
        remaining_seconds = max(0, int((unlock_at - now).total_seconds()))

    total = len(items)
    unanswered_items = []
    result_items = []
    correct = 0
    wrong = 0
    answered = 0

    for item in items:
        record = records.get(item.question_id)
        number = item.order + 1
        if record is None:
            unanswered_items.append(
                {
                    "order": item.order,
                    "number": number,
                    "question_id": item.question_id,
                }
            )
        else:
            answered += 1

        if not unlocked:
            continue

        snapshot = _snapshot_of(item)
        points = _question_knowledge_points(item)
        if record is None:
            state = RESULT_UNANSWERED
        elif record.is_correct:
            state = RESULT_CORRECT
            correct += 1
        else:
            state = RESULT_WRONG
            wrong += 1
        result_items.append(
            {
                "order": item.order,
                "number": number,
                "question_id": item.question_id,
                "content": snapshot.get("content", ""),
                "question_type": snapshot.get("question_type", ""),
                "result": state,
                "is_correct": record.is_correct if record is not None else None,
                "submitted": record is not None,
                "user_answer": record.answer if record is not None else None,
                "answer": snapshot.get("answer", {}),
                "explanation": snapshot.get("explanation", ""),
                "knowledge_points": [
                    {"id": kp_id, "name": name} for kp_id, name in points
                ],
            }
        )

    payload = {
        "code": "PAPER_REPORT_OK",
        "paper_id": paper.pk,
        "paper_date": paper.paper_date.isoformat(),
        "subject_id": paper.subject_id,
        "subject_name": paper.subject.name if paper.subject_id else None,
        "source": paper.source,
        "source_label": SOURCE_LABELS.get(paper.source, paper.source),
        "generated_at": now,
        "answer_unlock_at": unlock_at,
        "is_unlocked": unlocked,
        "remaining_seconds": remaining_seconds,
        "completion": {
            "total": total,
            "answered": answered,
            "unanswered": total - answered,
            "completion_rate": _rate(answered, total),
            "unanswered_items": unanswered_items,
            "submitted": answered > 0,
        },
        "result": None,
        "tutoring": None,
    }

    if unlocked:
        payload["result"] = {
            "correct": correct,
            "wrong": wrong,
            "answered": answered,
            "accuracy": _rate(correct, answered),
            "items": result_items,
        }
        payload["tutoring"] = _build_tutoring(result_items, paper)

    return payload
