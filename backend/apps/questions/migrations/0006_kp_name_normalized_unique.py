from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("questions", "0005_kp_name_normalized_not_null"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="knowledgepoint",
            constraint=models.UniqueConstraint(
                fields=("subject", "name_normalized"),
                name="uniq_kp_subject_normalized_name",
            ),
        ),
    ]
