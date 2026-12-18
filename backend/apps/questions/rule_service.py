"""6.9.43 学科每日出卷规则：校验、快照、生效判定、创建/修改/审计（不负责抽题）。

抽题由 rule_selection.py（纯算法）与 paper_service.py（候选集/去重/落库）完成，
避免同一规则在多处各写一套。本模块只处理规则配置本身与数据库事务。
"""

from datetime import datetime, time as dt_time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import DailyPaperRule, DailyPaperRuleLog, Subject
from .rule_selection import DIFFICULTY_ORDER, TYPE_LABELS, TYPE_ORDER

MAX_TOTAL_QUESTIONS = 500
MAX_NOTE_LENGTH = 500
MAX_CHANGE_NOTE_LENGTH = 500
CONFIG_KEYS = (
    "name",
    "total_questions",
    "type_counts",
    "difficulty_counts",
    "is_enabled",
    "effective_from",
    "effective_until",
    "note",
)


class RuleValidationError(Exception):
    """规则配置校验失败；errors 为 {field: message}。"""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(str(v) for v in errors.values()))


class RuleConflictError(Exception):
    """同一学科多个规则冲突（重复创建）。"""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(str(v) for v in errors.values()))


class RuleVersionConflict(Exception):
    """并发修改导致规则版本号不匹配。"""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(str(v) for v in errors.values()))


class RuleNotFound(Exception):
    pass


def _parse_datetime_value(value, field, errors):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        parsed = parse_datetime(value.strip())
        if parsed is None:
            errors[field] = "时间格式不正确，需 ISO 8601（如 2026-12-20T00:00:00+08:00）"
            return None
    else:
        errors[field] = "时间格式不正确"
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def validate_rule_config(data):
    """校验并归一化规则配置，返回 (cleaned, errors)。

    cleaned:
      name: str
      total_questions: int
      type_counts: {"single": n, ...}（补齐全部 5 种题型）
      difficulty_counts: {"1": n, "2": n, "3": n}
      is_enabled: bool
      effective_from / effective_until: aware datetime | None
      note: str
    """
    data = data if isinstance(data, dict) else {}
    errors = {}
    cleaned = {}

    name = data.get("name", "默认出卷规则")
    if not isinstance(name, str) or not name.strip():
        errors["name"] = "规则名称不能为空"
        cleaned["name"] = "默认出卷规则"
    else:
        name = name.strip()
        if len(name) > 100:
            errors["name"] = "规则名称不能超过 100 个字符"
        cleaned["name"] = name

    total = data.get("total_questions")
    total_valid = False
    if total is None:
        errors["total_questions"] = "每日总题数为必填项"
        total = 0
    elif isinstance(total, bool) or not isinstance(total, int):
        errors["total_questions"] = "每日总题数必须为正整数"
        total = 0
    elif total < 1:
        errors["total_questions"] = "每日总题数必须为正整数（至少 1 题）"
    elif total > MAX_TOTAL_QUESTIONS:
        errors["total_questions"] = "每日总题数不能超过 %d 题" % MAX_TOTAL_QUESTIONS
    else:
        total_valid = True
    cleaned["total_questions"] = total

    raw_type_counts = data.get("type_counts")
    cleaned_types = {key: 0 for key in TYPE_ORDER}
    if raw_type_counts is None:
        errors["type_counts"] = "题型数量配置为必填项"
    elif not isinstance(raw_type_counts, dict):
        errors["type_counts"] = "题型数量配置必须是对象（键为题型，值为非负整数）"
    else:
        unknown = [str(k) for k in raw_type_counts if str(k) not in TYPE_ORDER]
        if unknown:
            errors["type_counts"] = "存在未知题型：%s（支持：%s）" % (
                "、".join(unknown),
                "、".join(TYPE_ORDER),
            )
        else:
            for raw_key, raw_value in raw_type_counts.items():
                key = str(raw_key)
                label = TYPE_LABELS[key]
                if isinstance(raw_value, bool) or not isinstance(raw_value, int):
                    errors["type_counts"] = "题型「%s」数量必须为非负整数" % label
                    break
                if raw_value < 0:
                    errors["type_counts"] = "题型「%s」数量不能为负数" % label
                    break
                cleaned_types[key] = raw_value
            else:
                if total_valid:
                    type_sum = sum(cleaned_types.values())
                    if type_sum != total:
                        errors["type_counts"] = (
                            "题型数量合计 %d 与每日总题数 %d 不一致（差 %d）"
                            % (type_sum, total, abs(type_sum - total))
                        )
    cleaned["type_counts"] = cleaned_types

    raw_difficulty = data.get("difficulty_counts")
    cleaned_difficulty = {key: 0 for key in DIFFICULTY_ORDER}
    if raw_difficulty is None:
        errors["difficulty_counts"] = "难度数量配置为必填项"
    elif not isinstance(raw_difficulty, dict):
        errors["difficulty_counts"] = "难度数量配置必须是对象（键为难度 1/2/3，值为非负整数）"
    else:
        unknown_diff = [str(k) for k in raw_difficulty if str(k) not in DIFFICULTY_ORDER]
        if unknown_diff:
            errors["difficulty_counts"] = "存在未知难度：%s（仅支持 1=简单、2=中等、3=困难）" % (
                "、".join(unknown_diff)
            )
        else:
            for raw_key, raw_value in raw_difficulty.items():
                key = str(raw_key)
                if isinstance(raw_value, bool) or not isinstance(raw_value, int):
                    errors["difficulty_counts"] = (
                        "难度 %s 的数量必须为非负整数" % key
                    )
                    break
                if raw_value < 0:
                    errors["difficulty_counts"] = "难度 %s 的数量不能为负数" % key
                    break
                cleaned_difficulty[key] = raw_value
            else:
                if total_valid:
                    diff_sum = sum(cleaned_difficulty.values())
                    if diff_sum != total:
                        errors["difficulty_counts"] = (
                            "难度数量合计 %d 与每日总题数 %d 不一致（差 %d）"
                            % (diff_sum, total, abs(diff_sum - total))
                        )
    cleaned["difficulty_counts"] = cleaned_difficulty

    is_enabled = data.get("is_enabled", True)
    if not isinstance(is_enabled, bool):
        errors["is_enabled"] = "启用状态必须为布尔值"
        is_enabled = True
    cleaned["is_enabled"] = is_enabled

    effective_from = _parse_datetime_value(
        data.get("effective_from"), "effective_from", errors
    )
    effective_until = _parse_datetime_value(
        data.get("effective_until"), "effective_until", errors
    )
    if (
        effective_from is not None
        and effective_until is not None
        and effective_until <= effective_from
    ):
        errors["effective_until"] = "失效时间必须晚于生效时间"
    cleaned["effective_from"] = effective_from
    cleaned["effective_until"] = effective_until

    note = data.get("note", "")
    if note is None:
        note = ""
    if not isinstance(note, str):
        errors["note"] = "规则备注必须为字符串"
        note = ""
    elif len(note) > MAX_NOTE_LENGTH:
        errors["note"] = "规则备注不能超过 %d 个字符" % MAX_NOTE_LENGTH
    cleaned["note"] = note

    return cleaned, errors


def _iso(value):
    return value.isoformat() if value else None


def rule_snapshot(rule):
    """规则的完整可序列化快照（用于审计日志与试卷快照）。"""
    return {
        "id": rule.pk,
        "subject_id": rule.subject_id,
        "subject_name": rule.subject.name if rule.subject_id else "",
        "name": rule.name,
        "total_questions": rule.total_questions,
        "type_counts": {key: int((rule.type_counts or {}).get(key, 0)) for key in TYPE_ORDER},
        "difficulty_counts": {
            key: int((rule.difficulty_counts or {}).get(key, 0))
            for key in DIFFICULTY_ORDER
        },
        "is_enabled": bool(rule.is_enabled),
        "effective_from": _iso(rule.effective_from),
        "effective_until": _iso(rule.effective_until),
        "note": rule.note or "",
        "version": rule.version,
    }


def _rule_config_for_merge(rule):
    """把已存规则转成校验函数可直接接受的原始配置形态。"""
    return {
        "name": rule.name,
        "total_questions": rule.total_questions,
        "type_counts": {
            key: int((rule.type_counts or {}).get(key, 0)) for key in TYPE_ORDER
        },
        "difficulty_counts": {
            key: int((rule.difficulty_counts or {}).get(key, 0))
            for key in DIFFICULTY_ORDER
        },
        "is_enabled": bool(rule.is_enabled),
        "effective_from": rule.effective_from,
        "effective_until": rule.effective_until,
        "note": rule.note or "",
    }


def _change_note(data):
    raw = data.get("change_note") if isinstance(data, dict) else ""
    if not isinstance(raw, str):
        return ""
    return raw.strip()[:MAX_CHANGE_NOTE_LENGTH]


def resolve_subject(subject_id):
    if subject_id in (None, "") or isinstance(subject_id, bool):
        raise RuleValidationError({"subject": "学科为必填项"})
    try:
        subject_pk = int(subject_id)
    except (TypeError, ValueError):
        raise RuleValidationError({"subject": "学科 ID 必须为数字"})
    subject = Subject.objects.filter(pk=subject_pk).first()
    if subject is None:
        raise RuleValidationError({"subject": "学科不存在，不能配置出卷规则"})
    return subject


def get_rule_for_subject(subject_id):
    return DailyPaperRule.objects.select_related("subject").filter(
        subject_id=subject_id
    ).first()


def active_rule_for(subject, target_date):
    """指定日期生效的规则：已启用且在生效/失效时间窗内，否则 None（走默认出卷）。"""
    if subject is None:
        return None
    rule = DailyPaperRule.objects.select_related("subject").filter(subject=subject).first()
    if rule is None or not rule.is_enabled:
        return None
    tz = timezone.get_current_timezone()
    day_start = timezone.make_aware(
        datetime.combine(target_date, dt_time.min), tz
    )
    day_end = day_start + timedelta(days=1)
    if rule.effective_from is not None and rule.effective_from >= day_end:
        return None
    if rule.effective_until is not None and rule.effective_until < day_start:
        return None
    return rule


def create_rule(operator, data):
    """创建学科规则（每学科仅一条；保存同事务写审计记录）。"""
    data = data if isinstance(data, dict) else {}
    subject = resolve_subject(data.get("subject"))
    cleaned, errors = validate_rule_config(data)
    if errors:
        raise RuleValidationError(errors)
    change_note = _change_note(data) or "创建规则"

    try:
        with transaction.atomic():
            if DailyPaperRule.objects.filter(subject=subject).exists():
                raise RuleConflictError(
                    {"subject": "该学科已存在出卷规则，请修改现有规则，不能重复创建"}
                )
            rule = DailyPaperRule.objects.create(
                subject=subject,
                name=cleaned["name"],
                total_questions=cleaned["total_questions"],
                type_counts=cleaned["type_counts"],
                difficulty_counts=cleaned["difficulty_counts"],
                is_enabled=cleaned["is_enabled"],
                effective_from=cleaned["effective_from"],
                effective_until=cleaned["effective_until"],
                note=cleaned["note"],
                version=1,
                created_by=operator,
                updated_by=operator,
            )
            after = rule_snapshot(rule)
            DailyPaperRuleLog.objects.create(
                rule=rule,
                subject_name=subject.name,
                version=rule.version,
                action="create",
                operator=operator,
                before={},
                after=after,
                note=change_note,
            )
            return rule
    except IntegrityError:
        raise RuleConflictError(
            {"subject": "该学科已存在出卷规则，请修改现有规则，不能重复创建"}
        )


def update_rule(rule_id, operator, data):
    """修改规则：整单事务校验、版本 +1、写修改前后快照；无变化不升版本。"""
    data = data if isinstance(data, dict) else {}
    with transaction.atomic():
        rule = (
            DailyPaperRule.objects.select_for_update()
            .select_related("subject")
            .filter(pk=rule_id)
            .first()
        )
        if rule is None:
            raise RuleNotFound()

        if data.get("version") not in (None, ""):
            try:
                client_version = int(data.get("version"))
            except (TypeError, ValueError):
                raise RuleVersionConflict({"version": "规则版本号必须为整数"})
            if client_version != rule.version:
                raise RuleVersionConflict(
                    {
                        "version": (
                            "规则版本冲突：当前版本为 v%d，提交版本为 v%d，请刷新后重试"
                            % (rule.version, client_version)
                        )
                    }
                )

        merged = _rule_config_for_merge(rule)
        for key in CONFIG_KEYS:
            if key in data:
                merged[key] = data[key]
        # 生效/失效时间允许显式清空
        cleaned, errors = validate_rule_config(merged)
        if errors:
            raise RuleValidationError(errors)

        before = rule_snapshot(rule)
        before_cfg = _rule_config_for_merge(rule)
        changed = any(
            cleaned[key] != before_cfg[key] for key in CONFIG_KEYS
        )
        if not changed:
            return rule, False

        rule.name = cleaned["name"]
        rule.total_questions = cleaned["total_questions"]
        rule.type_counts = cleaned["type_counts"]
        rule.difficulty_counts = cleaned["difficulty_counts"]
        rule.is_enabled = cleaned["is_enabled"]
        rule.effective_from = cleaned["effective_from"]
        rule.effective_until = cleaned["effective_until"]
        rule.note = cleaned["note"]
        rule.version = rule.version + 1
        rule.updated_by = operator
        rule.save()
        after = rule_snapshot(rule)
        DailyPaperRuleLog.objects.create(
            rule=rule,
            subject_name=rule.subject.name if rule.subject_id else "",
            version=rule.version,
            action="update",
            operator=operator,
            before=before,
            after=after,
            note=_change_note(data) or "更新规则配置",
        )
        return rule, True
