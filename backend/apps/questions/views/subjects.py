"""学科与知识点视图（6.9.63 自 views.py 拆出）。"""

from django.db import IntegrityError
from rest_framework import serializers, status, viewsets
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from ..models import KnowledgePoint, Subject
from ..serializers import KnowledgePointSerializer, SubjectSerializer
from ..services import (
    ResourceInUseError,
    check_knowledge_point_deletable,
    check_subject_deletable,
)


class SubjectListSerializer(serializers.ModelSerializer):
    """学科只读序列化器。"""

    class Meta:
        model = Subject
        fields = (
            "id",
            "name",
            "description",
            "is_active",
            "created_at",
        )


class KnowledgePointListSerializer(serializers.ModelSerializer):
    """知识点只读序列化器。"""

    class Meta:
        model = KnowledgePoint
        fields = (
            "id",
            "subject",
            "name",
            "parent",
            "created_at",
        )


class SubjectListView(ListAPIView):
    """获取学科列表。"""

    serializer_class = SubjectListSerializer
    queryset = Subject.objects.all().order_by("id")


class KnowledgePointListView(ListAPIView):
    """获取知识点列表，支持 ?subject=<id> 按学科过滤。"""

    serializer_class = KnowledgePointListSerializer

    def get_queryset(self):
        queryset = KnowledgePoint.objects.all().order_by("id")
        subject_id = self.request.query_params.get("subject")
        if subject_id and subject_id.isdigit():
            queryset = queryset.filter(subject_id=int(subject_id))
        return queryset


class SubjectViewSet(viewsets.ModelViewSet):
    """学科 CRUD；读开放（全局 IsAuthenticatedOrReadOnly），写仅管理员。

    6.9.3-B：普通登录用户不得创建/修改/删除学科，后端强制 IsAdminUser。
    """

    serializer_class = SubjectSerializer
    queryset = Subject.objects.all().order_by("id")

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsAdminUser()]
        return super().get_permissions()

    def destroy(self, request, *args, **kwargs):
        """删除前检查关联，冲突返回 409；get_object 保证不存在返回 404。"""
        instance = self.get_object()
        try:
            check_subject_deletable(instance)
        except ResourceInUseError as exc:
            return Response(
                {"code": "RESOURCE_IN_USE", "detail": exc.detail},
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class KnowledgePointViewSet(viewsets.ModelViewSet):
    """知识点 CRUD；支持 ?subject=<id> 过滤，读开放、写仅管理员。

    6.9.3-B：普通登录用户不得创建/修改/删除知识点，后端强制 IsAdminUser。
    """

    serializer_class = KnowledgePointSerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsAdminUser()]
        return super().get_permissions()

    def get_queryset(self):
        queryset = KnowledgePoint.objects.all().order_by("id")
        subject_id = self.request.query_params.get("subject")
        if subject_id and subject_id.isdigit():
            queryset = queryset.filter(subject_id=int(subject_id))
        return queryset

    def _save_with_integrity_guard(self, serializer):
        """并发唯一约束冲突兜底：转成 400，不泄漏 500。"""
        try:
            serializer.save()
        except IntegrityError:
            raise serializers.ValidationError(
                {
                    "name": (
                        "该学科下已存在相同名称的知识点"
                        "（数据库唯一约束拦截），请更换名称。"
                    )
                }
            )

    def perform_create(self, serializer):
        self._save_with_integrity_guard(serializer)

    def perform_update(self, serializer):
        self._save_with_integrity_guard(serializer)

    def destroy(self, request, *args, **kwargs):
        """删除前检查子级与题目关联，冲突返回 409。"""
        instance = self.get_object()
        try:
            check_knowledge_point_deletable(instance)
        except ResourceInUseError as exc:
            return Response(
                {"code": "RESOURCE_IN_USE", "detail": exc.detail},
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)
