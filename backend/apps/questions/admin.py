from django import forms
from django.contrib import admin, messages
from django.utils import timezone

from .models import (
    Subject,
    KnowledgePoint,
    Question,
    QuestionOption,
    QuestionReport,
    ImportBatch,
)
from .services import (
    ResourceInUseError,
    check_knowledge_point_deletable,
    check_subject_deletable,
)
from .validators import validate_knowledge_point_name


class KnowledgePointAdminForm(forms.ModelForm):
    """知识点 Admin 表单：与 DRF 共用统一名称校验。"""

    class Meta:
        model = KnowledgePoint
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        subject = cleaned_data.get("subject")
        name = cleaned_data.get("name")
        if subject is not None and name is not None:
            validate_knowledge_point_name(subject, name, self.instance)
        return cleaned_data


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "description")
    ordering = ("id",)

    def delete_model(self, request, obj):
        """单条删除前执行关联检查。"""
        try:
            check_subject_deletable(obj)
        except ResourceInUseError as exc:
            self.message_user(request, exc.detail, level=messages.ERROR)
            return
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        """批量删除 action 同样执行关联检查，逐条放行无关联对象。"""
        blocked = []
        allowed = []
        for obj in queryset:
            try:
                check_subject_deletable(obj)
            except ResourceInUseError as exc:
                blocked.append((obj, exc.detail))
            else:
                allowed.append(obj)
        for obj, detail in blocked:
            self.message_user(
                request, "学科「%s」未删除：%s" % (obj.name, detail),
                level=messages.ERROR,
            )
        if allowed:
            super().delete_queryset(request, Subject.objects.filter(
                pk__in=[obj.pk for obj in allowed]
            ))


@admin.register(KnowledgePoint)
class KnowledgePointAdmin(admin.ModelAdmin):
    form = KnowledgePointAdminForm
    list_display = ("id", "name", "subject", "parent", "created_at")
    list_filter = ("subject",)
    search_fields = ("name", "subject__name")
    autocomplete_fields = ("subject", "parent")

    def delete_model(self, request, obj):
        try:
            check_knowledge_point_deletable(obj)
        except ResourceInUseError as exc:
            self.message_user(request, exc.detail, level=messages.ERROR)
            return
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        blocked = []
        allowed = []
        for obj in queryset:
            try:
                check_knowledge_point_deletable(obj)
            except ResourceInUseError as exc:
                blocked.append((obj, exc.detail))
            else:
                allowed.append(obj)
        for obj, detail in blocked:
            self.message_user(
                request, "知识点「%s」未删除：%s" % (obj.name, detail),
                level=messages.ERROR,
            )
        if allowed:
            super().delete_queryset(request, KnowledgePoint.objects.filter(
                pk__in=[obj.pk for obj in allowed]
            ))


class QuestionOptionInline(admin.TabularInline):
    model = QuestionOption
    extra = 2
    fields = ("label", "content", "sort_order")
    ordering = ("sort_order",)


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "content_preview",
        "subject",
        "question_type",
        "difficulty",
        "status",
        "review_status",
        "created_at",
    )
    list_filter = (
        "subject",
        "question_type",
        "difficulty",
        "status",
        "review_status",
    )
    search_fields = ("content", "explanation")
    filter_horizontal = ("knowledge_points",)
    inlines = (QuestionOptionInline,)
    list_per_page = 20
    date_hierarchy = "created_at"
    readonly_fields = ("content_hash", "created_at", "updated_at")
    actions = ("mark_approved", "mark_needs_review", "mark_rejected")

    @admin.display(description="题目内容")
    def content_preview(self, obj):
        return obj.content[:60]

    @admin.action(description="审核通过（允许进入抽题候选）")
    def mark_approved(self, request, queryset):
        count = queryset.update(review_status="approved")
        self.message_user(request, "已将 %d 道题标记为审核通过" % count)

    @admin.action(description="设为待复核（隔离出抽题候选）")
    def mark_needs_review(self, request, queryset):
        count = queryset.update(review_status="needs_review")
        self.message_user(request, "已将 %d 道题标记为待复核" % count)

    @admin.action(description="审核不通过（隔离出抽题候选）")
    def mark_rejected(self, request, queryset):
        count = queryset.update(review_status="rejected")
        self.message_user(request, "已将 %d 道题标记为审核不通过" % count)


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "file_name",
        "total_rows",
        "success_count",
        "failed_count",
        "duplicate_count",
        "status",
        "imported_at",
    )
    list_filter = ("status", "imported_at")
    search_fields = ("file_name",)
    readonly_fields = (
        "file_name",
        "total_rows",
        "success_count",
        "failed_count",
        "duplicate_count",
        "status",
        "report",
        "imported_at",
    )

    def has_add_permission(self, request):
        return False


@admin.register(QuestionReport)
class QuestionReportAdmin(admin.ModelAdmin):
    """题目报错集中处理（6.9.18）。报错只记录，题目修复由人工另行完成。"""

    list_display = (
        "id",
        "question_preview",
        "reason_type",
        "status",
        "user",
        "created_at",
    )
    list_filter = ("status", "reason_type", "created_at")
    search_fields = ("detail", "suggested_answer", "question__content")
    readonly_fields = (
        "question",
        "user",
        "created_at",
        "handled_at",
        "handled_by",
    )
    list_per_page = 20
    date_hierarchy = "created_at"

    @admin.display(description="题目摘要")
    def question_preview(self, obj):
        return obj.question.content[:40]

    def save_model(self, request, obj, form, change):
        """状态从 new 变为 fixed/ignored 时自动记录处理人与处理时间。"""
        if change and obj.pk:
            original = type(obj).objects.filter(pk=obj.pk).first()
            if (
                original is not None
                and original.status == "new"
                and obj.status in ("fixed", "ignored")
            ):
                obj.handled_at = timezone.now()
                obj.handled_by = request.user
        super().save_model(request, obj, form, change)
