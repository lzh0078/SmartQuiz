from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("questions", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="knowledgepoint",
            name="name_normalized",
            field=models.CharField(
                verbose_name="规范化名称",
                max_length=3000,
                editable=False,
                null=True,
            ),
        ),
    ]
