"""学科与知识点统一业务校验。

名称规范化规则直接复用 models.normalize_text，确保 Admin 与 DRF 口径完全一致。
本模块只负责应用层校验；数据库唯一约束仍是并发写入的最终防线。
"""

from django.core.exceptions import ValidationError

from .models import KnowledgePoint, normalize_text


def validate_knowledge_point_name(subject, name, instance=None):
    """校验知识点名称：非空 + 同一学科内全局唯一（不区分父级）。

    编辑时传入 instance 可排除自身，避免把自身误判为重复。
    成功时返回规范化后的名称，供调用方复用。
    """
    normalized = normalize_text(name)
    if not normalized:
        raise ValidationError("知识点名称不能为空或仅包含空白字符")

    # subject 缺失时交由上层字段必填校验处理，这里只保证空名称校验
    if subject is None:
        return normalized

    queryset = KnowledgePoint.objects.filter(
        subject=subject, name_normalized=normalized
    )
    if instance is not None and instance.pk:
        queryset = queryset.exclude(pk=instance.pk)

    if queryset.exists():
        raise ValidationError(
            "同一学科下已存在相同名称的知识点"
            "（忽略大小写、全角半角与空白差异）"
        )

    return normalized
