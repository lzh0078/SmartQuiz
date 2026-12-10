import re
import unicodedata

from django.db import migrations
from django.db.models import Count, Q


def normalize_text(value):
    value = unicodedata.normalize("NFKC", value or "")
    value = re.sub(r"\s+", " ", value).strip()
    return value.casefold()


def audit_name_normalized(apps, schema_editor):
    KnowledgePoint = apps.get_model("questions", "KnowledgePoint")
    alias = schema_editor.connection.alias
    queryset = KnowledgePoint.objects.using(alias)

    null_count = queryset.filter(name_normalized__isnull=True).count()
    empty_count = queryset.filter(
        Q(name_normalized="") | Q(name_normalized__isnull=True)
    ).count()

    if null_count or empty_count:
        raise RuntimeError(
            f"规范化名称存在空值：NULL={null_count}, EMPTY={empty_count}"
        )

    # 检查规范化值是否与原始名称逐条对应
    mismatches = []
    for point in queryset.only("pk", "name", "name_normalized").iterator(
        chunk_size=500
    ):
        expected = normalize_text(point.name)
        if point.name_normalized != expected:
            mismatches.append(
                (point.pk, point.name, point.name_normalized, expected)
            )

    if mismatches:
        raise RuntimeError(
            f"规范化结果与原始名称不一致，共 {len(mismatches)} 条："
            f"{mismatches[:20]}"
        )

    # 检查同一学科下是否有重复的规范化名称
    duplicates = list(
        queryset.values("subject_id", "name_normalized")
        .annotate(cnt=Count("pk"))
        .filter(cnt__gt=1)
        .order_by("subject_id", "name_normalized")
    )

    if duplicates:
        raise RuntimeError(
            f"同一学科下存在重复规范化名称，共 {len(duplicates)} 组："
            f"{duplicates[:20]}"
        )

    print("M3 AUDIT PASS：规范化结果正确，无空值，无同学科重复")


class Migration(migrations.Migration):
    dependencies = [
        ("questions", "0003_kp_name_normalized_backfill"),
    ]

    operations = [
        migrations.RunPython(
            audit_name_normalized,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
