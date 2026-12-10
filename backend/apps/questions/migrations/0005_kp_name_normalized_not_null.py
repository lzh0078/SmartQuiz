from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("questions", "0004_kp_name_normalized_audit"),
    ]

    operations = [
        migrations.AlterField(
            model_name="knowledgepoint",
            name="name_normalized",
            field=models.CharField(
                verbose_name="规范化名称",
                max_length=3000,
                editable=False,
            ),
        ),
    ]
