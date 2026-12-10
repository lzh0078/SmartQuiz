from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from .models import (
    Subject,
    KnowledgePoint,
    Question,
    QuestionOption,
    QuestionReport,
    DailyPaper,
    PaperQuestion,
    options_from_instance,
)
from .validators import validate_knowledge_point_name


def safe_snapshot(snapshot):
    """脱敏试卷快照：移除答案与解析，仅保留题干/题型/难度/选项/知识点。

    6.9.2-E：用于所有普通试卷读取接口；答案与解析只能通过受时间锁保护的
    独立答案接口获取，避免详情/今日/生成/列表接口泄露。
    """
    if not isinstance(snapshot, dict):
        return {}
    return {
        key: value
        for key, value in snapshot.items()
        if key not in ("answer", "explanation")
    }


class QuestionOptionSerializer(serializers.ModelSerializer):
    """题目选项序列化器。"""

    class Meta:
        model = QuestionOption
        fields = (
            "id",
            "label",
            "content",
            "sort_order",
        )
        read_only_fields = ("id",)


class QuestionSerializer(serializers.ModelSerializer):
    """题目新增、编辑及查询序列化器。"""

    options = QuestionOptionSerializer(
        many=True,
        required=False,
    )
    knowledge_points = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=KnowledgePoint.objects.all(),
        required=False,
    )

    class Meta:
        model = Question
        fields = (
            "id",
            "subject",
            "content",
            "question_type",
            "answer",
            "explanation",
            "difficulty",
            "knowledge_points",
            "options",
            "content_hash",
            "status",
            "review_status",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "content_hash",
            "review_status",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs):
        """知识点必须属于当前题目的学科。"""
        subject = attrs.get(
            "subject",
            self.instance.subject if self.instance else None,
        )
        if subject is None:
            return attrs
        if "knowledge_points" in attrs:
            points = attrs["knowledge_points"]
        elif self.instance:
            points = list(self.instance.knowledge_points.all())
        else:
            points = []
        foreign = [
            point.name
            for point in points
            if point.subject_id != subject.pk
        ]
        if foreign:
            raise serializers.ValidationError({
                "knowledge_points": (
                    "以下知识点不属于学科「%s」：%s"
                    % (subject.name, "、".join(foreign))
                )
            })
        return attrs

    @staticmethod
    def _option_payload(options):
        """把选项数据标准化为指纹计算所需的 dict 列表。"""
        payload = []
        for option in options:
            if isinstance(option, dict):
                payload.append(
                    {
                        "label": option.get("label", ""),
                        "content": option.get("content", ""),
                        "sort_order": option.get("sort_order", 0),
                    }
                )
            else:
                payload.append(
                    {
                        "label": getattr(option, "label", ""),
                        "content": getattr(option, "content", ""),
                        "sort_order": getattr(option, "sort_order", 0),
                    }
                )
        return payload

    def _check_duplicate(
        self, subject, content, question_type, answer, options_payload, exclude=None
    ):
        """写入前检测重复；同一题目自身不视为重复。"""
        duplicate = Question.find_duplicate(
            subject, content, question_type, answer, options_payload
        )
        if duplicate is not None and (exclude is None or duplicate.pk != exclude.pk):
            raise serializers.ValidationError(
                {
                    "detail": (
                        "题目重复：已存在 ID=%s 的相同题目，不覆盖原题。"
                        % duplicate.pk
                    )
                }
            )

    @transaction.atomic
    def create(self, validated_data):
        """新增题目：选项批量写入，哈希由 Question.save() 一次性算出。"""
        options_data = validated_data.pop("options", None)
        knowledge_points = validated_data.pop("knowledge_points", [])
        options_payload = self._option_payload(options_data or [])

        self._check_duplicate(
            validated_data["subject"],
            validated_data["content"],
            validated_data.get("question_type", Question.SINGLE),
            validated_data.get("answer", {}),
            options_payload,
        )

        question = Question(**validated_data)
        question._options_snapshot = options_payload
        question.save()

        if options_payload:
            QuestionOption.objects.bulk_create(
                [
                    QuestionOption(question=question, **option)
                    for option in options_payload
                ]
            )
        if knowledge_points:
            question.knowledge_points.set(knowledge_points)
        return question

    @transaction.atomic
    def update(self, instance, validated_data):
        """编辑题目：传 options 则整体替换，不传则保留原选项。"""
        options_data = validated_data.pop("options", None)
        knowledge_points = validated_data.pop("knowledge_points", None)

        if options_data is not None:
            options_payload = self._option_payload(options_data)
        else:
            options_payload = options_from_instance(instance)

        self._check_duplicate(
            validated_data.get("subject", instance.subject),
            validated_data.get("content", instance.content),
            validated_data.get("question_type", instance.question_type),
            validated_data.get("answer", instance.answer),
            options_payload,
            exclude=instance,
        )

        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance._options_snapshot = options_payload
        instance.save()

        if options_data is not None:
            # QuerySet.delete() 不触发逐条 QuestionOption.delete()，避免中间哈希重算
            instance.options.all().delete()
            if options_payload:
                QuestionOption.objects.bulk_create(
                    [
                        QuestionOption(question=instance, **option)
                        for option in options_payload
                    ]
                )
        if knowledge_points is not None:
            instance.knowledge_points.set(knowledge_points)
        return instance


class QuestionPublicSerializer(serializers.ModelSerializer):
    """公开题目（刷题视图）：只输出题干、题型、难度、选项、知识点。

    6.9.2-E：不含 answer / explanation / review_status / status 等字段，
    防止未授权用户通过题库 API 直接读取或反推正确答案。选项本身不携带
    正确标记（正确信息只存在于 answer JSON），因此选项可安全下发。
    """

    options = QuestionOptionSerializer(many=True, read_only=True)
    knowledge_points = serializers.PrimaryKeyRelatedField(many=True, read_only=True)

    class Meta:
        model = Question
        fields = (
            "id",
            "subject",
            "content",
            "question_type",
            "difficulty",
            "knowledge_points",
            "options",
        )
        read_only_fields = fields


class SubjectSerializer(serializers.ModelSerializer):
    """学科 CRUD 序列化器；name 唯一性由模型 unique=True 的 DRF 校验器保证。"""

    class Meta:
        model = Subject
        fields = (
            "id",
            "name",
            "description",
            "is_active",
            "created_at",
        )
        read_only_fields = ("id", "created_at")


class KnowledgePointSerializer(serializers.ModelSerializer):
    """知识点 CRUD 序列化器：名称统一校验 + 父级同学科/自引用/循环校验。"""

    name_normalized = serializers.CharField(read_only=True)

    class Meta:
        model = KnowledgePoint
        fields = (
            "id",
            "subject",
            "name",
            "name_normalized",
            "parent",
            "created_at",
        )
        read_only_fields = ("id", "name_normalized", "created_at")

    def _validate_parent(self, subject, parent):
        """父级必须同学科、不能是自引用、不能形成父子循环。"""
        if parent is None or subject is None:
            return
        if parent.subject_id != subject.pk:
            raise serializers.ValidationError({
                "parent": "父级知识点必须属于同一学科。"
            })
        if self.instance is not None and parent.pk == self.instance.pk:
            raise serializers.ValidationError({
                "parent": "不能将自己设置为父级。"
            })
        # 沿父级链向上遍历：若遇到当前实例，说明把后代设为父级，会形成循环
        if self.instance is not None:
            node = parent
            seen = set()
            while node is not None:
                if node.pk == self.instance.pk:
                    raise serializers.ValidationError({
                        "parent": "不能将自己的后代设置为父级（会形成循环）。"
                    })
                if node.pk in seen:  # 数据库已存在的异常链，防御性中断
                    break
                seen.add(node.pk)
                node = node.parent

    def validate(self, attrs):
        subject = attrs.get(
            "subject",
            self.instance.subject if self.instance else None,
        )
        name = attrs.get("name", self.instance.name if self.instance else None)
        parent = attrs.get("parent")
        if "parent" not in attrs and self.instance is not None:
            parent = self.instance.parent

        if subject is not None and name is not None:
            try:
                validate_knowledge_point_name(
                    subject, name, instance=self.instance
                )
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"name": exc.messages})

        self._validate_parent(subject, parent)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        """由模型 save() 维护 name_normalized。"""
        return KnowledgePoint.objects.create(**validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        return instance


class PaperQuestionSerializer(serializers.ModelSerializer):
    """试卷题目：普通读取只输出脱敏快照，答案/解析走独立受保护接口。"""

    question_id = serializers.IntegerField(read_only=True)
    snapshot = serializers.SerializerMethodField()

    class Meta:
        model = PaperQuestion
        fields = (
            "id",
            "order",
            "difficulty",
            "question_id",
            "snapshot",
        )

    def get_snapshot(self, obj):
        return safe_snapshot(obj.snapshot)


class PaperAnswerItemSerializer(serializers.Serializer):
    """答案接口单题项：题号 + 正确答案 + 解析（解锁后可见）。"""

    order = serializers.IntegerField()
    question_id = serializers.IntegerField()
    answer = serializers.JSONField()
    explanation = serializers.CharField()


class DailyPaperSerializer(serializers.ModelSerializer):
    """试卷详情：含题目列表与抽题报告。"""

    items = PaperQuestionSerializer(many=True, read_only=True)
    # 6.9.12：只新增学科字段，既有字段一律保留（兼容现有前端）
    subject_id = serializers.IntegerField(read_only=True)
    subject_name = serializers.SerializerMethodField()

    class Meta:
        model = DailyPaper
        fields = (
            "id",
            "paper_date",
            "subject_id",
            "subject_name",
            "status",
            "generated_at",
            "answer_unlock_at",
            "question_count",
            "selection_report",
            "items",
        )

    def get_subject_name(self, obj):
        return obj.subject.name if obj.subject_id else None


class DailyPaperListSerializer(serializers.ModelSerializer):
    """试卷列表：不含题目明细，降低列表接口开销。"""

    # 6.9.12：历史卷 subject_id / subject_name 为 null
    subject_id = serializers.IntegerField(read_only=True)
    subject_name = serializers.SerializerMethodField()

    class Meta:
        model = DailyPaper
        fields = (
            "id",
            "paper_date",
            "subject_id",
            "subject_name",
            "status",
            "generated_at",
            "answer_unlock_at",
            "question_count",
        )

    def get_subject_name(self, obj):
        return obj.subject.name if obj.subject_id else None


class QuestionReportSerializer(serializers.ModelSerializer):
    """报错提交/管理列表共用序列化器。

    question/user/handled_* 由服务端决定，不接受前端写入；
    reason_type 由 choices 校验，非法值自动 400。
    """

    question_content = serializers.CharField(
        source="question.content", read_only=True, allow_null=True
    )
    username = serializers.CharField(
        source="user.username", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = QuestionReport
        fields = (
            "id",
            "question",
            "question_content",
            "user",
            "username",
            "reason_type",
            "detail",
            "suggested_answer",
            "status",
            "created_at",
            "handled_at",
            "handled_by",
        )
        read_only_fields = (
            "id",
            "question",
            "question_content",
            "user",
            "username",
            "status",
            "created_at",
            "handled_at",
            "handled_by",
        )


class QuestionReportStatusSerializer(serializers.ModelSerializer):
    """管理员 PATCH 处理状态：只允许改 status，其余字段只读。"""

    class Meta:
        model = QuestionReport
        fields = (
            "id",
            "question",
            "reason_type",
            "detail",
            "suggested_answer",
            "status",
            "created_at",
            "handled_at",
            "handled_by",
        )
        read_only_fields = (
            "id",
            "question",
            "reason_type",
            "detail",
            "suggested_answer",
            "created_at",
            "handled_at",
            "handled_by",
        )

