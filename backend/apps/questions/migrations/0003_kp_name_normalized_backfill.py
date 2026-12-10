import re
import unicodedata

from django.db import migrations


def normalize_text(value):
    value = unicodedata.normalize("NFKC", value or "")
    value = re.sub(r"\s+", " ", value).strip()
    return value.casefold()


def backfill_name_normalized(apps, schema_editor):
    KnowledgePoint = apps.get_model("questions", "KnowledgePoint")
    alias = schema_editor.connection.alias

    # 第一遍：检查空名称，避免回填无效名称
    queryset = KnowledgePoint.objects.using(alias).only("pk", "name")
    for point in queryset.iterator(chunk_size=500):
        if not normalize_text(point.name):
            raise RuntimeError(
                f"知识点存在空名称，pk={point.pk}，停止回填"
            )

    # 第二遍：分批回填规范化名称
    batch = []
    queryset = KnowledgePoint.objects.using(alias).only("pk", "name")
    for point in queryset.iterator(chunk_size=500):
        point.name_normalized = normalize_text(point.name)
        batch.append(point)
        if len(batch) >= 500:
            KnowledgePoint.objects.using(alias).bulk_update(
                batch,
                ["name_normalized"],
                batch_size=500,
            )
            batch.clear()

    if batch:
        KnowledgePoint.objects.using(alias).bulk_update(
            batch,
            ["name_normalized"],
            batch_size=500,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("questions", "0002_kp_name_normalized_field"),
    ]

    operations = [
        migrations.RunPython(
            backfill_name_normalized,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
