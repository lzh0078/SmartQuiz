"""题库视图（QuestionViewSet：CRUD、服务端分页与筛选，6.9.63 自 views.py 拆出）。"""

from django.db import IntegrityError
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from ..models import Question
from ..serializers import QuestionPublicSerializer, QuestionSerializer
from .common import _optional_int, _paginate_queryset


class QuestionViewSet(viewsets.ModelViewSet):
    """题目 CRUD。

    6.9.2-E 安全边界（6.9.6 收紧）：
      - 读：**需登录**；非管理员只拿到脱敏序列化（无答案/解析/审核态）；
        此前 IsAuthenticatedOrReadOnly 让整个题库对匿名（现已公网可达）可读，已改为 IsAuthenticated；
        管理员（is_staff）拿到完整字段，便于题库管理。
      - 写：仅管理员可增删改，防止普通登录用户绕过审核流程直接改状态/答案。
      - review_status 在序列化器中设为只读，任何 API 写都无法直接置为 approved；
        审核必须通过 review 动作（管理员专用）完成，留下明确入口。
      - 支持 ?review_status=xxx 过滤，便于待复核题查询。
    """

    serializer_class = QuestionSerializer
    # 6.9.6：公网暴露治理——匿名不得列出题库
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = (
            Question.objects.all()
            .select_related("subject")
            .prefetch_related("options", "knowledge_points")
            .order_by("-created_at", "-id")
        )
        return self._filter_queryset(queryset)

    def _filter_queryset(self, queryset):
        """6.9.62：服务端筛选（题库管理页分页使用），全部可选。

        - review_status：沿用旧行为，仅合法值生效（非法值忽略）
        - subject / knowledge_point：正整数 ID
        - question_type：Question.TYPE_CHOICES 内
        - difficulty：1-3
        - search：题干包含（不区分大小写）
        """
        params = self.request.query_params
        review_status = params.get("review_status")
        if review_status in dict(Question.REVIEW_CHOICES):
            queryset = queryset.filter(review_status=review_status)
        subject_id = _optional_int(params.get("subject"), "subject")
        if subject_id is not None:
            queryset = queryset.filter(subject_id=subject_id)
        kp_id = _optional_int(params.get("knowledge_point"), "knowledge_point")
        if kp_id is not None:
            queryset = queryset.filter(knowledge_points__id=kp_id)
        qtype = params.get("question_type") or None
        if qtype is not None:
            if qtype not in dict(Question.TYPE_CHOICES):
                raise ValidationError({"question_type": "不支持的题型"})
            queryset = queryset.filter(question_type=qtype)
        difficulty = _optional_int(params.get("difficulty"), "difficulty")
        if difficulty is not None:
            if difficulty not in (1, 2, 3):
                raise ValidationError({"difficulty": "难度须为 1-3"})
            queryset = queryset.filter(difficulty=difficulty)
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(content__icontains=search)
        return queryset

    def list(self, request, *args, **kwargs):
        """6.9.62：带 page/page_size 时返回分页结构，不带时保持旧裸数组契约。

        分页结构：{count, page, page_size, total_pages, results}（复用
        _paginate_queryset）。非管理员仍由 get_serializer_class 输出脱敏字段。
        """
        params = request.query_params
        if "page" in params or "page_size" in params:
            queryset = self.filter_queryset(self.get_queryset())
            payload = _paginate_queryset(
                request, queryset, self.get_serializer_class(), default_page_size=20
            )
            return Response(payload)
        return super().list(request, *args, **kwargs)

    def get_serializer_class(self):
        user = getattr(self.request, "user", None)
        if user is not None and user.is_authenticated and user.is_staff:
            return QuestionSerializer
        return QuestionPublicSerializer

    def get_permissions(self):
        # 写操作（create/update/partial_update/destroy/review）仅管理员
        if self.action in ("create", "update", "partial_update", "destroy", "review"):
            return [IsAdminUser()]
        return super().get_permissions()

    def _save_with_duplicate_guard(self, serializer):
        """在 serializer.save() 外层兜底并发写入的数据库唯一约束冲突。

        Serializer 的 create/update 已自带 transaction.atomic，异常传播到这里时
        内层事务已回滚，不能再包裹新事务；直接转成 DRF ValidationError 返回 400。
        """
        try:
            serializer.save()
        except IntegrityError:
            raise serializers.ValidationError(
                {
                    "detail": (
                        "题目重复：数据库中已存在相同指纹的题目"
                        "（唯一约束拦截），未覆盖原题。"
                    )
                }
            )

    def perform_create(self, serializer):
        self._save_with_duplicate_guard(serializer)

    def perform_update(self, serializer):
        self._save_with_duplicate_guard(serializer)

    @action(detail=True, methods=["post"], url_path="review")
    def review(self, request, pk=None):
        """管理员审核：仅接受 needs_review / approved / rejected 三态。"""
        question = self.get_object()
        target = request.data.get("review_status")
        if target not in dict(Question.REVIEW_CHOICES):
            raise ValidationError(
                {"review_status": "必须是 needs_review / approved / rejected"}
            )
        question.review_status = target
        question.save(update_fields=["review_status", "updated_at"])
        return Response(
            {
                "id": question.pk,
                "review_status": question.review_status,
                "detail": "审核状态已更新",
            }
        )
