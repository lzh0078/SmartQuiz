"""每日出卷规则管理 API（仅管理员；预览只读，6.9.63 自 views.py 拆出）。"""

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from ..auth_views import SessionAuthentication401
from ..models import DailyPaperRule, DailyPaperRuleLog
from ..paper_service import preview_subject_rule
from ..rule_service import (
    RuleConflictError,
    RuleNotFound,
    RuleValidationError,
    RuleVersionConflict,
    create_rule,
    resolve_subject,
    update_rule,
    validate_rule_config,
)
from ..serializers import PaperRuleLogSerializer, PaperRuleSerializer
from .common import _parse_date


def _rule_queryset():
    return DailyPaperRule.objects.select_related(
        "subject", "created_by", "updated_by"
    )


class PaperRuleListCreateView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request):
        queryset = _rule_queryset().order_by("subject_id")
        subject_value = request.query_params.get("subject")
        if subject_value not in (None, ""):
            if not str(subject_value).isdigit():
                raise ValidationError({"subject": "学科 ID 必须为数字"})
            queryset = queryset.filter(subject_id=int(subject_value))
        return Response(PaperRuleSerializer(queryset, many=True).data)

    def post(self, request):
        try:
            rule = create_rule(request.user, request.data)
        except RuleValidationError as exc:
            raise ValidationError(exc.errors)
        except RuleConflictError as exc:
            return Response(
                {
                    "code": "RULE_EXISTS",
                    "detail": next(iter(exc.errors.values())),
                    "errors": exc.errors,
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            PaperRuleSerializer(rule).data, status=status.HTTP_201_CREATED
        )


class PaperRuleDetailView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def _get_rule(self, pk):
        return _rule_queryset().filter(pk=pk).first()

    def get(self, request, pk):
        rule = self._get_rule(pk)
        if rule is None:
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(PaperRuleSerializer(rule).data)

    def patch(self, request, pk):
        if self._get_rule(pk) is None:
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            rule, changed = update_rule(pk, request.user, request.data)
        except RuleNotFound:
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except RuleValidationError as exc:
            raise ValidationError(exc.errors)
        except RuleVersionConflict as exc:
            return Response(
                {
                    "code": "RULE_VERSION_CONFLICT",
                    "detail": next(iter(exc.errors.values())),
                    "errors": exc.errors,
                },
                status=status.HTTP_409_CONFLICT,
            )
        data = dict(PaperRuleSerializer(rule).data)
        data["updated"] = changed
        return Response(data)


class PaperRuleHistoryView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request, pk):
        if not DailyPaperRule.objects.filter(pk=pk).exists():
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        logs = (
            DailyPaperRuleLog.objects.filter(rule_id=pk)
            .select_related("operator")
            .order_by("-created_at", "-id")
        )
        return Response(PaperRuleLogSerializer(logs, many=True).data)


class PaperRulePreviewView(APIView):
    """规则只读预览：校验草稿配置并计算可用题量与缺口，不写任何业务表。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        try:
            subject = resolve_subject(data.get("subject"))
        except RuleValidationError as exc:
            raise ValidationError(exc.errors)
        cleaned, errors = validate_rule_config(data)
        if errors:
            raise ValidationError(errors)
        target_date = _parse_date(data.get("date"))
        return Response(preview_subject_rule(subject, cleaned, target_date))
