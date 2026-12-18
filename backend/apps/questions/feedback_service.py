"""6.9.42 用户反馈处理服务。

职责：
  - 状态工作流映射（对外 pending/processing/resolved/rejected ↔ 落库 new/processing/fixed/ignored，
    兼容 6.9.18 既有数据与测试）；
  - 题目信息快照抓取与对用户脱敏；
  - 管理员处理更新（状态流转 + 公开处理意见 + 内部备注），同事务写处理历史；
  - 反馈统计（总数/待处理/处理中/已解决/已驳回）。

红线：反馈处理绝不修改题目、题库、试卷或答题记录，仅更新反馈自身字段并追加历史。
"""

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from .models import QuestionReport, QuestionReportLog

WORKFLOW_BY_STORED = {
    "new": "pending",
    "processing": "processing",
    "fixed": "resolved",
    "ignored": "rejected",
}
STORED_BY_WORKFLOW = {v: k for k, v in WORKFLOW_BY_STORED.items()}
# 兼容旧调用方直接传落库值（new/fixed/ignored）与外层拼写
_STORED_ALIASES = {
    "new": "new",
    "pending": "new",
    "processing": "processing",
    "fixed": "fixed",
    "resolved": "fixed",
    "ignored": "ignored",
    "rejected": "ignored",
}
WORKFLOW_CHOICES = [
    ("pending", "待处理"),
    ("processing", "处理中"),
    ("resolved", "已解决"),
    ("rejected", "已驳回"),
]
WORKFLOW_LABELS = dict(WORKFLOW_CHOICES)

MAX_REPLY_LENGTH = 1000
MAX_INTERNAL_NOTE_LENGTH = 1000

# 仅管理员可见/可写的字段，用户端序列化必须剔除
ADMIN_ONLY_REPORT_FIELDS = ("internal_note",)


class FeedbackValidationError(Exception):
    """反馈处理输入不合法；errors 为 {field: message}。"""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(str(v) for v in errors.values()))


def workflow_status(stored):
    """落库状态 → 工作流规范值；未知值原样返回（不崩溃、不伪造）。"""
    return WORKFLOW_BY_STORED.get(stored, stored)


def workflow_label(stored):
    workflow = workflow_status(stored)
    return WORKFLOW_LABELS.get(workflow, stored or "")


def normalize_status_input(value):
    """接受工作流规范值或旧落库值，返回落库值；非法返回 None。"""
    if not isinstance(value, str):
        return None
    return _STORED_ALIASES.get(value.strip().lower())


def reason_label(value):
    return dict(QuestionReport.REASON_CHOICES).get(value, value or "")


def build_report_question_snapshot(question):
    """抓取提交时题目信息快照（含答案/解析，仅管理员详情可见完整版）。"""
    return {
        "question_id": question.pk,
        "content": question.content,
        "question_type": question.question_type,
        "question_type_label": question.get_question_type_display(),
        "difficulty": question.difficulty,
        "answer": question.answer,
        "explanation": question.explanation,
        "status": question.status,
        "review_status": question.review_status,
        "subject_id": question.subject_id,
        "subject_name": question.subject.name if question.subject_id else "",
        "options": [
            {
                "label": option.label,
                "content": option.content,
                "sort_order": option.sort_order,
            }
            for option in question.options.all().order_by("sort_order")
        ],
        "knowledge_points": [
            {"id": point.pk, "name": point.name}
            for point in question.knowledge_points.all().order_by("id")
        ],
    }


def public_question_snapshot(snapshot):
    """用户端题目快照脱敏：去掉答案、解析与审核态。"""
    if not isinstance(snapshot, dict):
        return {}
    allowed = (
        "question_id",
        "content",
        "question_type",
        "question_type_label",
        "difficulty",
        "subject_id",
        "subject_name",
        "options",
        "knowledge_points",
    )
    return {key: snapshot[key] for key in allowed if key in snapshot}


def _clean_text(value, field, max_length, errors):
    if value is None:
        return ""
    if not isinstance(value, str):
        errors[field] = "必须为字符串"
        return ""
    text = value.strip()
    if len(text) > max_length:
        errors[field] = "长度不能超过 %d 个字符" % max_length
    return text


def apply_report_update(report_id, operator, payload):
    """管理员处理反馈：状态流转 / 公开处理意见 / 内部备注。

    返回更新后的 QuestionReport；未发生任何变化时不写历史。
    """
    errors = {}
    payload = payload or {}
    new_stored = None
    if "status" in payload:
        new_stored = normalize_status_input(payload["status"])
        if new_stored is None:
            errors["status"] = (
                "状态必须是 pending / processing / resolved / rejected"
                "（兼容 new / fixed / ignored）"
            )
    reply_provided = "admin_reply" in payload
    note_provided = "internal_note" in payload
    new_reply = (
        _clean_text(payload.get("admin_reply"), "admin_reply", MAX_REPLY_LENGTH, errors)
        if reply_provided
        else None
    )
    new_note = (
        _clean_text(
            payload.get("internal_note"),
            "internal_note",
            MAX_INTERNAL_NOTE_LENGTH,
            errors,
        )
        if note_provided
        else None
    )
    if errors:
        raise FeedbackValidationError(errors)

    with transaction.atomic():
        report = (
            QuestionReport.objects.select_for_update()
            .select_related("question", "user", "handled_by")
            .get(pk=report_id)
        )
        old_stored = report.status
        old_workflow = workflow_status(old_stored)
        if new_stored is None:
            new_stored = old_stored

        status_changed = new_stored != old_stored
        reply_changed = reply_provided and new_reply != (report.admin_reply or "")
        note_changed = note_provided and new_note != (report.internal_note or "")

        now = timezone.now()
        if status_changed:
            report.status = new_stored
            # 首次处理记录处理人；已记录则保留（如 6.9.18 幂等断言）
            if report.handled_by_id is None:
                report.handled_by = operator
            # 进入终态（已解决/已驳回）时记录首次处理时间，后续不覆盖
            if report.handled_at is None and new_stored in ("fixed", "ignored"):
                report.handled_at = now
        if reply_provided:
            report.admin_reply = new_reply
        if note_provided:
            report.internal_note = new_note

        if not (status_changed or reply_changed or note_changed):
            return report

        if not status_changed and report.handled_by_id is None:
            report.handled_by = operator
        report.save()

        if status_changed:
            action = "status"
        elif reply_changed:
            action = "reply"
        else:
            action = "note"

        opinion = ""
        if status_changed:
            # 状态变更记录当时对用户公开的处理意见（本次未填则沿用当前意见）
            opinion = report.admin_reply or ""
        elif reply_changed:
            opinion = report.admin_reply or ""

        QuestionReportLog.objects.create(
            report=report,
            operator=operator,
            action=action,
            from_status=old_workflow,
            to_status=workflow_status(new_stored),
            opinion=opinion,
            internal_note=report.internal_note or "",
        )
        return report


def report_summary(queryset):
    """按工作流规范值汇总反馈数量（只读聚合）。"""
    summary = {"total": 0, "pending": 0, "processing": 0, "resolved": 0, "rejected": 0}
    rows = queryset.values("status").annotate(count=Count("id"))
    for row in rows:
        count = row["count"] or 0
        summary["total"] += count
        workflow = workflow_status(row["status"])
        if workflow in ("pending", "processing", "resolved", "rejected"):
            summary[workflow] += count
    return summary
