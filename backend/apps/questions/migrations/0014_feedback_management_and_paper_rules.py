"""6.9.42/6.9.43：反馈处理流程字段/日志 + 学科每日出卷规则与审计。

仅新增字段与表，不改写任何既有数据：
  - QuestionReport 既有 old status（new/fixed/ignored）仍在新 choices 内，语义不变；
  - 新增字段均有安全默认值（空字符串 / 空 dict / NULL）；
  - 新增表初始为空，不影响既有试卷、题目、答题与错题数据。
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("questions", "0013_wrong_question_retest"),
    ]

    operations = [
        migrations.AlterField(
            model_name="questionreport",
            name="reason_type",
            field=models.CharField(
                choices=[
                    ("stem", "题目内容错误（题干）"),
                    ("option", "选项内容错误"),
                    ("answer", "题目答案错误"),
                    ("explanation", "解析错误"),
                    ("image", "题目图片或公式错误"),
                    ("other", "题目其他问题"),
                    ("suggestion", "其他建议"),
                ],
                default="other",
                max_length=20,
                verbose_name="问题类型",
            ),
        ),
        migrations.AlterField(
            model_name="questionreport",
            name="status",
            field=models.CharField(
                choices=[
                    ("new", "待处理"),
                    ("processing", "处理中"),
                    ("fixed", "已解决"),
                    ("ignored", "已驳回"),
                ],
                default="new",
                max_length=20,
                verbose_name="处理状态",
            ),
        ),
        migrations.AddField(
            model_name="questionreport",
            name="admin_reply",
            field=models.TextField(blank=True, default="", verbose_name="管理员处理意见"),
        ),
        migrations.AddField(
            model_name="questionreport",
            name="internal_note",
            field=models.TextField(blank=True, default="", verbose_name="内部备注"),
        ),
        migrations.AddField(
            model_name="questionreport",
            name="question_snapshot",
            field=models.JSONField(
                blank=True, default=dict, verbose_name="题目信息快照"
            ),
        ),
        migrations.AddField(
            model_name="questionreport",
            name="updated_at",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="更新时间"
            ),
        ),
        migrations.CreateModel(
            name="QuestionReportLog",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("status", "状态变更"),
                            ("reply", "处理意见"),
                            ("note", "内部备注"),
                        ],
                        default="status",
                        max_length=10,
                        verbose_name="操作类型",
                    ),
                ),
                (
                    "from_status",
                    models.CharField(
                        blank=True, default="", max_length=20, verbose_name="原状态"
                    ),
                ),
                (
                    "to_status",
                    models.CharField(
                        blank=True, default="", max_length=20, verbose_name="新状态"
                    ),
                ),
                (
                    "opinion",
                    models.TextField(blank=True, default="", verbose_name="处理意见"),
                ),
                (
                    "internal_note",
                    models.TextField(
                        blank=True, default="", verbose_name="内部备注快照"
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(
                        auto_now_add=True, verbose_name="操作时间"
                    ),
                ),
                (
                    "operator",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="report_process_logs",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="操作管理员",
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="logs",
                        to="questions.questionreport",
                        verbose_name="反馈",
                    ),
                ),
            ],
            options={
                "verbose_name": "反馈处理记录",
                "verbose_name_plural": "反馈处理记录",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="DailyPaperRule",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "name",
                    models.CharField(
                        default="默认出卷规则", max_length=100, verbose_name="规则名称"
                    ),
                ),
                (
                    "total_questions",
                    models.PositiveSmallIntegerField(
                        default=20, verbose_name="每日总题数"
                    ),
                ),
                (
                    "type_counts",
                    models.JSONField(
                        blank=True, default=dict, verbose_name="题型数量配置"
                    ),
                ),
                (
                    "difficulty_counts",
                    models.JSONField(
                        blank=True, default=dict, verbose_name="难度数量配置"
                    ),
                ),
                (
                    "is_enabled",
                    models.BooleanField(default=True, verbose_name="是否启用"),
                ),
                (
                    "effective_from",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="生效时间"
                    ),
                ),
                (
                    "effective_until",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="失效时间"
                    ),
                ),
                (
                    "note",
                    models.TextField(blank=True, default="", verbose_name="规则备注"),
                ),
                (
                    "version",
                    models.PositiveIntegerField(default=1, verbose_name="规则版本号"),
                ),
                (
                    "created_at",
                    models.DateTimeField(
                        auto_now_add=True, verbose_name="创建时间"
                    ),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True, verbose_name="修改时间"),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_paper_rules",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="创建人",
                    ),
                ),
                (
                    "subject",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="paper_rule",
                        to="questions.subject",
                        verbose_name="学科",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="updated_paper_rules",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="修改人",
                    ),
                ),
            ],
            options={
                "verbose_name": "每日出卷规则",
                "verbose_name_plural": "每日出卷规则",
                "ordering": ["subject_id"],
            },
        ),
        migrations.AddConstraint(
            model_name="dailypaperrule",
            constraint=models.UniqueConstraint(
                fields=("subject",), name="uniq_paper_rule_per_subject"
            ),
        ),
        migrations.CreateModel(
            name="DailyPaperRuleLog",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "subject_name",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=100,
                        verbose_name="学科名称快照",
                    ),
                ),
                (
                    "version",
                    models.PositiveIntegerField(default=1, verbose_name="规则版本号"),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[("create", "创建规则"), ("update", "修改规则")],
                        default="update",
                        max_length=10,
                        verbose_name="操作类型",
                    ),
                ),
                (
                    "before",
                    models.JSONField(
                        blank=True, default=dict, verbose_name="修改前规则"
                    ),
                ),
                (
                    "after",
                    models.JSONField(
                        blank=True, default=dict, verbose_name="修改后规则"
                    ),
                ),
                (
                    "note",
                    models.CharField(
                        blank=True, default="", max_length=500, verbose_name="修改说明"
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(
                        auto_now_add=True, verbose_name="修改时间"
                    ),
                ),
                (
                    "operator",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="paper_rule_logs",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="修改人",
                    ),
                ),
                (
                    "rule",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="logs",
                        to="questions.dailypaperrule",
                        verbose_name="规则",
                    ),
                ),
            ],
            options={
                "verbose_name": "出卷规则审计记录",
                "verbose_name_plural": "出卷规则审计记录",
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]
