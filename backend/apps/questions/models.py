import hashlib
import json
import re
import unicodedata

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


def normalize_text(value):
    """统一 Unicode 格式、空白字符和大小写。"""
    value = unicodedata.normalize("NFKC", value or "")
    value = re.sub(r"\s+", " ", value).strip()
    return value.casefold()


def canonical_answer(answer):
    """把答案规范化为可比较的字符串；列表答案排序后再序列化。"""
    if answer is None:
        return ""
    if isinstance(answer, (list, tuple)):
        answer = sorted(
            answer,
            key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True),
        )
    return json.dumps(answer, ensure_ascii=False, sort_keys=True)


def build_content_fingerprint(content, question_type, answer, options=None):
    """
    构建题目内容指纹，用于按学科去重。

    指纹包含四个要素：
      1. 规范化题干
      2. 题目类型
      3. 规范化答案（多选题答案排序后比较）
      4. 选项内容与顺序

    options 可以是 dict 列表，也可以是 QuestionOption 实例列表。
    """
    parts = [
        normalize_text(content),
        question_type or "",
        canonical_answer(answer),
    ]

    if options:
        normalized_options = []
        for option in options:
            if isinstance(option, dict):
                label = option.get("label", "")
                text = option.get("content", "")
                order = option.get("sort_order", 0)
            else:
                label = getattr(option, "label", "")
                text = getattr(option, "content", "")
                order = getattr(option, "sort_order", 0)
            normalized_options.append(
                (order, normalize_text(label), normalize_text(text))
            )

        # 按题面顺序稳定排序，保证选项顺序参与指纹
        for order, label, text in sorted(
            normalized_options, key=lambda item: (item[0], item[1])
        ):
            parts.append(f"{label}={text}")

    raw = "\x1f".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def options_from_instance(question):
    """读取题目已保存的选项，用于重算指纹。"""
    if not question.pk:
        return []
    return list(
        question.options.order_by("sort_order").values(
            "label", "content", "sort_order"
        )
    )


class Subject(models.Model):
    """学科"""

    name = models.CharField("学科名称", max_length=100, unique=True)
    description = models.TextField("学科说明", blank=True)
    is_active = models.BooleanField("是否启用", default=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "学科"
        verbose_name_plural = "学科"
        ordering = ["id"]

    def __str__(self):
        return self.name


class KnowledgePoint(models.Model):
    """知识点（支持层级）"""

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="knowledge_points",
        verbose_name="所属学科",
    )
    name = models.CharField("知识点名称", max_length=150)
    name_normalized = models.CharField(
        "规范化名称", max_length=3000, editable=False
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="children",
        verbose_name="上级知识点",
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "知识点"
        verbose_name_plural = "知识点"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["subject", "parent", "name"],
                name="uniq_kp_subject_parent_name",
            ),
            models.UniqueConstraint(
                fields=["subject", "name_normalized"],
                name="uniq_kp_subject_normalized_name",
            ),
        ]

    def save(self, *args, **kwargs):
        """维护规范化名称；空名称直接拒绝保存。"""
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)
            # 禁止只更新规范化名称，避免名称与规范化值不一致
            if "name_normalized" in update_fields and "name" not in update_fields:
                raise ValidationError(
                    "update_fields 不能只包含 name_normalized 而不包含 name"
                )
            # 更新原始名称时，必须同步更新规范化名称
            if "name" in update_fields:
                update_fields.add("name_normalized")
            kwargs["update_fields"] = update_fields
        self.name_normalized = normalize_text(self.name)
        if not self.name_normalized:
            raise ValidationError("知识点名称不能为空或仅包含空白字符")
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Question(models.Model):
    """题目主体"""

    SINGLE = "single"
    MULTIPLE = "multiple"
    JUDGMENT = "judgment"
    FILL = "fill"
    SHORT = "short_answer"

    TYPE_CHOICES = [
        (SINGLE, "单选题"),
        (MULTIPLE, "多选题"),
        (JUDGMENT, "判断题"),
        (FILL, "填空题"),
        (SHORT, "简答题"),
    ]

    STATUS_CHOICES = [
        ("draft", "草稿"),
        ("pending", "待审核"),
        ("published", "已发布"),
        ("disabled", "已停用"),
    ]

    # 6.9.2-E：独立审核状态，与 status（发布状态）完全解耦。
    # 抽题仅允许 review_status=approved，默认 needs_review 防止新题未经审核直接进入候选。
    REVIEW_CHOICES = [
        ("needs_review", "待复核"),
        ("approved", "审核通过"),
        ("rejected", "审核不通过"),
    ]

    subject = models.ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="questions",
        verbose_name="学科",
    )
    content = models.TextField("题干")
    question_type = models.CharField(
        "题目类型", max_length=20, choices=TYPE_CHOICES, default=SINGLE
    )
    answer = models.JSONField("标准答案", default=dict)
    explanation = models.TextField("答案解析", blank=True)
    difficulty = models.PositiveSmallIntegerField(
        "难度", default=2, help_text="1简单 2中等 3困难"
    )
    knowledge_points = models.ManyToManyField(
        KnowledgePoint,
        related_name="questions",
        blank=True,
        verbose_name="知识点",
    )
    content_hash = models.CharField(
        "内容指纹", max_length=64, null=True, blank=True, db_index=True
    )
    status = models.CharField(
        "状态", max_length=20, choices=STATUS_CHOICES, default="draft"
    )
    review_status = models.CharField(
        "审核状态",
        max_length=20,
        choices=REVIEW_CHOICES,
        default="needs_review",
        db_index=True,
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "题目"
        verbose_name_plural = "题目"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["subject", "content_hash"],
                name="uniq_question_subject_hash",
            )
        ]
        # 6.9.62：题库管理页服务端筛选（学科 + 审核状态 + 难度）复合索引
        indexes = [
            models.Index(
                fields=["subject", "review_status", "difficulty"],
                name="q_subject_review_diff_idx",
            )
        ]

    def save(self, *args, **kwargs):
        """
        计算内容指纹后再保存。

        - 新建且没有选项快照时，content_hash 留 NULL：
          SQLite 中 NULL 不参与唯一约束，避免两阶段写入时误判重复。
          选项保存后由 QuestionOption.save() 调用 recompute_content_hash() 补全。
        - 更新题目时，从数据库读取已保存的选项重算完整指纹。
        - 嵌套写入场景可预先设置 self._options_snapshot，一次算出完整指纹。
        """
        is_new = self._state.adding
        snapshot = getattr(self, "_options_snapshot", None)

        if snapshot is not None:
            self.content_hash = build_content_fingerprint(
                self.content, self.question_type, self.answer, snapshot
            )
        elif not is_new:
            self.content_hash = build_content_fingerprint(
                self.content,
                self.question_type,
                self.answer,
                options_from_instance(self),
            )

        super().save(*args, **kwargs)

    def recompute_content_hash(self, options=None, save=True):
        """选项变更后重算完整指纹；使用 update 避免递归触发 save()。"""
        if options is None:
            options = options_from_instance(self)

        self.content_hash = build_content_fingerprint(
            self.content, self.question_type, self.answer, options
        )
        if save and self.pk:
            type(self).objects.filter(pk=self.pk).update(
                content_hash=self.content_hash
            )
        return self.content_hash

    @classmethod
    def find_duplicate(cls, subject, content, question_type, answer, options):
        """按内容指纹检测重复，返回已有的题目或 None。"""
        fingerprint = build_content_fingerprint(
            content, question_type, answer, options
        )
        return cls.objects.filter(
            subject=subject, content_hash=fingerprint
        ).first()

    def __str__(self):
        return self.content[:50]


class QuestionOption(models.Model):
    """选择题选项"""

    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="options",
        verbose_name="所属题目",
    )
    label = models.CharField("选项标识", max_length=10)
    content = models.TextField("选项内容")
    sort_order = models.PositiveIntegerField("排序", default=0)

    class Meta:
        verbose_name = "题目选项"
        verbose_name_plural = "题目选项"
        ordering = ["sort_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["question", "label"],
                name="uniq_option_question_label",
            )
        ]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.question.recompute_content_hash()

    def delete(self, *args, **kwargs):
        question = self.question
        super().delete(*args, **kwargs)
        question.recompute_content_hash()

    def __str__(self):
        return f"{self.label}: {self.content}"


class ImportBatch(models.Model):
    """Excel 导入批次及结果"""

    STATUS_CHOICES = [
        ("pending", "待处理"),
        ("success", "全部成功"),
        ("partial", "部分成功"),
        ("failed", "全部失败"),
    ]

    file_name = models.CharField("文件名", max_length=255)
    subject = models.ForeignKey(
        Subject,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="import_batches",
        verbose_name="导入学科",
    )
    total_rows = models.PositiveIntegerField("总行数", default=0)
    success_count = models.PositiveIntegerField("成功数", default=0)
    failed_count = models.PositiveIntegerField("失败数", default=0)
    duplicate_count = models.PositiveIntegerField("重复数", default=0)
    status = models.CharField(
        "状态", max_length=20, choices=STATUS_CHOICES, default="pending"
    )
    report = models.JSONField("导入报告", default=list, blank=True)
    imported_at = models.DateTimeField("导入时间", auto_now_add=True)
    # 6.9.25 网页导入审计：谁传的、原文件名、试跑/正式
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="import_batches",
        verbose_name="上传人",
    )
    source_filename = models.CharField("原始文件名", max_length=255, blank=True)
    MODE_CHOICES = [
        ("apply", "正式导入"),
        ("preview", "试跑预览"),
    ]
    mode = models.CharField(
        "导入模式", max_length=10, choices=MODE_CHOICES, default="apply"
    )

    class Meta:
        verbose_name = "导入批次"
        verbose_name_plural = "导入批次"
        ordering = ["-imported_at"]

    def __str__(self):
        return f"{self.file_name} ({self.imported_at:%Y-%m-%d %H:%M})"


def build_question_snapshot(question):
    """冻结题目内容，保证历史试卷不受题库后续修改/删除影响。

    快照包含题干、题型、答案、解析、难度、知识点名称与选项（按题面顺序）。
    """
    return {
        "question_id": question.pk,
        "content": question.content,
        "question_type": question.question_type,
        "answer": question.answer,
        "explanation": question.explanation,
        "difficulty": question.difficulty,
        "knowledge_points": [
            {"id": point.pk, "name": point.name}
            for point in question.knowledge_points.all().order_by("id")
        ],
        "options": [
            {
                "label": option.label,
                "content": option.content,
                "sort_order": option.sort_order,
            }
            for option in question.options.all().order_by("sort_order")
        ],
    }


class DailyPaper(models.Model):
    """每日试卷（每个学科每天一份；历史无学科卷以 subject=NULL 保留）。

    6.9.26：新增 source 区分日常卷(daily)/重练卷(retest)。
      - 唯一约束只约束 source=daily，重练卷同一天允许多份；
      - retest 卷用 owner 记录归属用户，用于「当日未提交即复用」幂等。
    """

    STATUS_READY = "ready"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_READY, "已生成"),
        (STATUS_FAILED, "生成失败"),
    ]
    SOURCE_DAILY = "daily"
    SOURCE_RETEST = "retest"
    SOURCE_PRACTICE = "practice"
    SOURCE_CHOICES = [
        (SOURCE_DAILY, "日常卷"),
        (SOURCE_RETEST, "重练卷"),
        (SOURCE_PRACTICE, "练习卷"),
    ]

    paper_date = models.DateField("试卷日期")
    # 6.9.12：按学科独立出卷。NULL 代表历史综合卷（保留只读）。
    subject = models.ForeignKey(
        Subject,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="daily_papers",
        verbose_name="学科",
    )
    status = models.CharField(
        "生成状态", max_length=20, choices=STATUS_CHOICES, default=STATUS_READY
    )
    generated_at = models.DateTimeField("生成时间", auto_now_add=True)
    # 预留：从生成时间起 30 分钟解锁答案；6.9 阶段只写入不判断、不展示。
    answer_unlock_at = models.DateTimeField(
        "答案解锁时间", null=True, blank=True
    )
    question_count = models.PositiveSmallIntegerField("题目数量", default=0)
    # 抽题报告快照（各难度候选数/复用数/提示语），便于审计与前端展示。
    selection_report = models.JSONField("抽题报告", default=dict, blank=True)
    # 6.9.26：日常卷 daily / 重练卷 retest，默认 daily 保证历史语义不变。
    source = models.CharField(
        "试卷来源", max_length=10, choices=SOURCE_CHOICES, default=SOURCE_DAILY
    )
    # 重练卷归属用户（仅 retest 使用；日常卷为 NULL）。删除用户时保留卷内容快照。
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="retest_papers",
        verbose_name="重练卷归属用户",
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "每日试卷"
        verbose_name_plural = "每日试卷"
        ordering = ["-paper_date"]
        constraints = [
            # 只约束日常卷：condition 叠加 source=daily，重练卷同一天可多份。
            models.UniqueConstraint(
                fields=["paper_date", "subject"],
                name="uniq_paper_date_subject",
                condition=Q(subject__isnull=False, source="daily"),
            ),
            models.UniqueConstraint(
                fields=["paper_date"],
                name="uniq_paper_date_legacy",
                condition=Q(subject__isnull=True, source="daily"),
            ),
        ]

    def __str__(self):
        return f"{self.paper_date} 试卷（{self.question_count} 题）"


class PaperQuestion(models.Model):
    """试卷题目：保存顺序、难度与内容快照，题目外键用 PROTECT 防误删。"""

    paper = models.ForeignKey(
        DailyPaper,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="所属试卷",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.PROTECT,
        related_name="paper_questions",
        verbose_name="关联题目",
    )
    order = models.PositiveSmallIntegerField("题目顺序", default=0)
    difficulty = models.PositiveSmallIntegerField("难度快照", default=2)
    snapshot = models.JSONField("内容快照", default=dict)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "试卷题目"
        verbose_name_plural = "试卷题目"
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(
                fields=["paper", "order"], name="uniq_paper_question_order"
            ),
            models.UniqueConstraint(
                fields=["paper", "question"], name="uniq_paper_question"
            ),
        ]

    def __str__(self):
        return f"{self.paper.paper_date} 第{self.order}题（{self.question_id}）"


class AnswerRecord(models.Model):
    """作答记录（6.9.2-E 最小实现）。

    答题结果按「试卷 + 题目 + 用户」唯一关联，重复提交走 update_or_create，
    不会产生不一致的多条记录。判分由服务端在提交时完成，但对错结果不随提交
    接口返回（防止通过反复试探暴力反推答案）；解锁后由答案接口一并返回。
    """

    paper = models.ForeignKey(
        DailyPaper,
        on_delete=models.CASCADE,
        related_name="answers",
        verbose_name="所属试卷",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.PROTECT,
        related_name="answer_records",
        verbose_name="关联题目",
    )
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="smartquiz_answers",
        verbose_name="作答用户",
    )
    answer = models.JSONField("用户答案", default=dict)
    is_correct = models.BooleanField("是否正确", default=False)
    submitted_at = models.DateTimeField("提交时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "作答记录"
        verbose_name_plural = "作答记录"
        ordering = ["paper", "question_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["paper", "question", "user"],
                name="uniq_answer_paper_question_user",
            )
        ]
        # 6.9.62：按用户 + 试卷聚合作答（首页汇总 / 试卷报告 / 解锁判断）复合索引
        indexes = [
            models.Index(
                fields=["user", "paper"],
                name="answerrecord_user_paper_idx",
            )
        ]

    def __str__(self):
        return f"{self.paper.paper_date} 第{self.question_id}题 用户{self.user_id}"


class QuestionReport(models.Model):
    """题目报错反馈（6.9.18）。

    只记录用户反馈，绝不修改题目本身；审核/修复是管理员的人工动作。
    同一用户对同一题只能提交一次（数据库唯一约束兜底并发）。
    """

    # 6.9.42：保留 6.9.18 的全部 reason_type 取值（兼容既有数据/调用），
    # 新增 suggestion（其他建议）。中文标签对齐任务书分类。
    REASON_CHOICES = [
        ("stem", "题目内容错误（题干）"),
        ("option", "选项内容错误"),
        ("answer", "题目答案错误"),
        ("explanation", "解析错误"),
        ("image", "题目图片或公式错误"),
        ("other", "题目其他问题"),
        ("suggestion", "其他建议"),
    ]
    # 6.9.42：状态机扩展为 pending/processing/resolved/rejected。
    # 为兼容 6.9.18 既有数据与测试，落库值保持 new/processing/fixed/ignored：
    #   new=待处理(pending)  processing=处理中
    #   fixed=已解决(resolved)  ignored=已驳回(rejected)
    STATUS_CHOICES = [
        ("new", "待处理"),
        ("processing", "处理中"),
        ("fixed", "已解决"),
        ("ignored", "已驳回"),
    ]

    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="reports",
        verbose_name="所属题目",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="question_reports",
        verbose_name="提交用户",
    )
    reason_type = models.CharField(
        "问题类型", max_length=20, choices=REASON_CHOICES, default="other"
    )
    detail = models.TextField("具体说明", blank=True)
    suggested_answer = models.CharField("建议答案", max_length=200, blank=True)
    status = models.CharField(
        "处理状态", max_length=20, choices=STATUS_CHOICES, default="new"
    )
    # 6.9.42：管理员处理意见（对提交用户公开）与内部备注（仅管理员可见）。
    admin_reply = models.TextField("管理员处理意见", blank=True, default="")
    internal_note = models.TextField("内部备注", blank=True, default="")
    # 6.9.42：提交时的题目信息快照，题库后续修改不影响历史反馈追溯。
    question_snapshot = models.JSONField("题目信息快照", default=dict, blank=True)
    created_at = models.DateTimeField("提交时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", null=True, blank=True)
    handled_at = models.DateTimeField("处理时间", null=True, blank=True)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="handled_reports",
        verbose_name="处理人",
    )

    class Meta:
        verbose_name = "题目报错"
        verbose_name_plural = "题目报错"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["question", "user"], name="uniq_report_per_user_question"
            )
        ]

    def save(self, *args, **kwargs):
        self.updated_at = timezone.now()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = list(set(update_fields) | {"updated_at"})
        super().save(*args, **kwargs)

    def __str__(self):
        return f"题目{self.question_id} 报错（{self.get_reason_type_display()}）"


class QuestionReportLog(models.Model):
    """6.9.42 反馈处理历史：状态变更 / 处理意见 / 内部备注。

    from_status / to_status 使用工作流规范值 pending/processing/resolved/rejected；
    opinion 是对提交用户公开的处理意见，internal_note 是当时内部备注快照（仅管理员可见）。
    """

    ACTION_CHOICES = [
        ("status", "状态变更"),
        ("reply", "处理意见"),
        ("note", "内部备注"),
    ]

    report = models.ForeignKey(
        QuestionReport,
        on_delete=models.CASCADE,
        related_name="logs",
        verbose_name="反馈",
    )
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="report_process_logs",
        verbose_name="操作管理员",
    )
    action = models.CharField(
        "操作类型", max_length=10, choices=ACTION_CHOICES, default="status"
    )
    from_status = models.CharField("原状态", max_length=20, blank=True, default="")
    to_status = models.CharField("新状态", max_length=20, blank=True, default="")
    opinion = models.TextField("处理意见", blank=True, default="")
    internal_note = models.TextField("内部备注快照", blank=True, default="")
    created_at = models.DateTimeField("操作时间", auto_now_add=True)

    class Meta:
        verbose_name = "反馈处理记录"
        verbose_name_plural = "反馈处理记录"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"反馈{self.report_id} {self.action} {self.from_status}->{self.to_status}"


class DailyPaperRule(models.Model):
    """6.9.43 学科每日出卷规则（每学科至多一条当前规则，修改递增版本号）。

    题型数量保存为 {question_type: count}，难度数量保存为 {"1": n, "2": n, "3": n}。
    每次保存由服务层校验并在同一事务写入 DailyPaperRuleLog（修改前后快照）。
    同一学科唯一约束保证不会出现两条互相冲突的当前规则。
    """

    subject = models.OneToOneField(
        Subject,
        on_delete=models.PROTECT,
        related_name="paper_rule",
        verbose_name="学科",
    )
    name = models.CharField("规则名称", max_length=100, default="默认出卷规则")
    total_questions = models.PositiveSmallIntegerField("每日总题数", default=20)
    type_counts = models.JSONField("题型数量配置", default=dict, blank=True)
    difficulty_counts = models.JSONField("难度数量配置", default=dict, blank=True)
    is_enabled = models.BooleanField("是否启用", default=True)
    effective_from = models.DateTimeField("生效时间", null=True, blank=True)
    effective_until = models.DateTimeField("失效时间", null=True, blank=True)
    note = models.TextField("规则备注", blank=True, default="")
    version = models.PositiveIntegerField("规则版本号", default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_paper_rules",
        verbose_name="创建人",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_paper_rules",
        verbose_name="修改人",
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("修改时间", auto_now=True)

    class Meta:
        verbose_name = "每日出卷规则"
        verbose_name_plural = "每日出卷规则"
        ordering = ["subject_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["subject"], name="uniq_paper_rule_per_subject"
            )
        ]

    def __str__(self):
        return f"{self.subject_id} {self.name} v{self.version}"


class DailyPaperRuleLog(models.Model):
    """6.9.43 出卷规则修改审计：记录修改人/时间/前后快照/版本号/说明。"""

    ACTION_CHOICES = [
        ("create", "创建规则"),
        ("update", "修改规则"),
    ]

    rule = models.ForeignKey(
        DailyPaperRule,
        on_delete=models.CASCADE,
        related_name="logs",
        verbose_name="规则",
    )
    subject_name = models.CharField("学科名称快照", max_length=100, blank=True, default="")
    version = models.PositiveIntegerField("规则版本号", default=1)
    action = models.CharField(
        "操作类型", max_length=10, choices=ACTION_CHOICES, default="update"
    )
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="paper_rule_logs",
        verbose_name="修改人",
    )
    before = models.JSONField("修改前规则", default=dict, blank=True)
    after = models.JSONField("修改后规则", default=dict, blank=True)
    note = models.CharField("修改说明", max_length=500, blank=True, default="")
    created_at = models.DateTimeField("修改时间", auto_now_add=True)

    class Meta:
        verbose_name = "出卷规则审计记录"
        verbose_name_plural = "出卷规则审计记录"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"规则{self.rule_id} v{self.version} {self.action}"


class WrongQuestion(models.Model):
    """错题池（6.9.26）：按用户维度沉淀答错的题目。

    - 进入条件：任意一次提交被判为答错（AnswerRecord.is_correct=False）。
    - 同一 (user, question) 只保留一条：答错次数累加、最近答错时间刷新。
    - 连续答对 MASTERED_STREAK 次后写 mastered_at（软删除标记，不物理删除，
      列表默认只展示未掌握；已掌握仍保留便于回顾）。
    - 已掌握后再答错：correct_streak 归零、mastered_at 清空、重新进入未掌握列表。
    - knowledge_points 不冗余存储：聚合时直接读 question.knowledge_points，
      快照字段只保存题目当时内容（保证历史展示不受题库改动影响）。
    """

    MASTERED_STREAK = 2

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wrong_questions",
        verbose_name="所属用户",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.PROTECT,
        related_name="wrong_entries",
        verbose_name="关联题目",
    )
    wrong_count = models.PositiveIntegerField("答错次数", default=0)
    last_wrong_at = models.DateTimeField("最近答错时间")
    correct_streak = models.PositiveIntegerField("连续答对次数", default=0)
    mastered_at = models.DateTimeField(
        "已掌握时间", null=True, blank=True, db_index=True
    )
    # 最近一次答错时的题目快照：content / answer / explanation / options /
    # knowledge_points / question_type，避免题库后续修改影响历史回顾。
    snapshot = models.JSONField("题目快照", default=dict)
    # 用户当时作答：来自最近一次答错的 AnswerRecord.answer。
    last_wrong_answer = models.JSONField("当时作答", default=dict)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "错题"
        verbose_name_plural = "错题"
        ordering = ["-last_wrong_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "question"], name="uniq_wrong_per_user_question"
            )
        ]

    @property
    def is_mastered(self):
        return self.mastered_at is not None

    def __str__(self):
        return f"用户{self.user_id} 错题{self.question_id}（错{self.wrong_count}次）"
