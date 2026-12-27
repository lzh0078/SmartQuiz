"""题目反馈（报错）提交、管理端列表/汇总/详情与我的反馈视图（6.9.63 自 views.py 拆出）。"""

from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..auth_views import SessionAuthentication401
from ..feedback_service import (
    FeedbackValidationError,
    apply_report_update,
    build_report_question_snapshot,
    normalize_status_input,
    report_summary,
)
from ..models import Question, QuestionReport
from ..serializers import (
    MyQuestionReportDetailSerializer,
    MyQuestionReportListSerializer,
    QuestionReportAdminDetailSerializer,
    QuestionReportSerializer,
    QuestionReportStatusSerializer,
)
from .common import _paginate_queryset, _parse_date


class QuestionReportSubmitView(APIView):
    """提交题目报错（登录用户）。

    6.9.18：只记录，绝不修改题目字段。同一用户同一题重复提交返回 200 +
    code=REPORT_EXISTS，不报错；未登录 401。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        question = Question.objects.filter(pk=pk).first()
        if question is None:
            return Response(
                {"code": "QUESTION_NOT_FOUND", "detail": "题目不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = QuestionReportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        snapshot = build_report_question_snapshot(
            Question.objects.select_related("subject")
            .prefetch_related("options", "knowledge_points")
            .get(pk=question.pk)
        )

        existing = QuestionReport.objects.filter(
            question=question, user=request.user
        ).first()
        if existing is not None:
            return Response(
                {
                    "code": "REPORT_EXISTS",
                    "id": existing.pk,
                    "detail": "该题你已提交过反馈",
                }
            )

        try:
            with transaction.atomic():
                report = QuestionReport.objects.create(
                    question=question,
                    user=request.user,
                    reason_type=payload.get("reason_type", "other"),
                    detail=payload.get("detail", ""),
                    suggested_answer=payload.get("suggested_answer", ""),
                    question_snapshot=snapshot,
                )
        except IntegrityError:
            # 并发下唯一约束兜底：另一请求先落库，按已提交处理
            report = QuestionReport.objects.filter(
                question=question, user=request.user
            ).first()
            if report is not None:
                return Response(
                    {
                        "code": "REPORT_EXISTS",
                        "id": report.pk,
                        "detail": "该题你已提交过反馈",
                    }
                )
            raise

        return Response(
            {"code": "REPORT_OK", "id": report.pk},
            status=status.HTTP_201_CREATED,
        )


def _positive_int_param(params, key, default, max_value=None):
    raw = params.get(key)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({key: "必须为正整数"})
    if value < 1:
        raise ValidationError({key: "必须为正整数"})
    if max_value is not None and value > max_value:
        raise ValidationError({key: "不能超过 %d" % max_value})
    return value


def _paginate_queryset(request, queryset, serializer_class, default_page_size=20):
    page = _positive_int_param(request.query_params, "page", 1)
    page_size = _positive_int_param(
        request.query_params, "page_size", default_page_size, max_value=100
    )
    count = queryset.count()
    start = (page - 1) * page_size
    items = list(queryset[start:start + page_size])
    data = serializer_class(items, many=True).data
    total_pages = (count + page_size - 1) // page_size if count else 0
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "results": data,
    }


def _filter_reports(queryset, params, *, include_status=True):
    """反馈列表通用过滤：状态/类型/学科/题目ID/用户/提交日期。"""
    if include_status:
        status_value = params.get("status")
        if status_value not in (None, ""):
            stored = normalize_status_input(status_value)
            if stored is None:
                raise ValidationError(
                    {"status": "状态必须是 pending/processing/resolved/rejected（或旧值 new/fixed/ignored）"}
                )
            queryset = queryset.filter(status=stored)
    reason_value = params.get("reason_type")
    if reason_value not in (None, ""):
        if reason_value not in dict(QuestionReport.REASON_CHOICES):
            raise ValidationError({"reason_type": "未知的反馈类型"})
        queryset = queryset.filter(reason_type=reason_value)
    subject_value = params.get("subject")
    if subject_value not in (None, ""):
        if not str(subject_value).isdigit():
            raise ValidationError({"subject": "学科 ID 必须为数字"})
        queryset = queryset.filter(question__subject_id=int(subject_value))
    question_value = params.get("question_id")
    if question_value not in (None, ""):
        if not str(question_value).isdigit():
            raise ValidationError({"question_id": "题目 ID 必须为数字"})
        queryset = queryset.filter(question_id=int(question_value))
    user_value = params.get("user")
    if user_value not in (None, ""):
        user_value = str(user_value).strip()
        if user_value.isdigit():
            queryset = queryset.filter(
                Q(user_id=int(user_value)) | Q(user__username=user_value)
            )
        else:
            queryset = queryset.filter(user__username__icontains=user_value)
    date_from = _parse_date(params.get("date_from"))
    date_to = _parse_date(params.get("date_to"))
    if date_from is not None:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to is not None:
        queryset = queryset.filter(created_at__date__lte=date_to)
    return queryset


def _report_admin_queryset():
    return QuestionReport.objects.select_related(
        "question", "question__subject", "user", "handled_by"
    )


class QuestionReportListView(ListAPIView):
    """报错列表（仅管理员）。

    兼容旧契约：不带 page/page_size 时仍返回裸数组，旧过滤参数不变。
    6.9.42：带 page/page_size 时返回分页结构 {count,page,page_size,total_pages,results,summary}；
    新增 question_id / user / date_from / date_to 过滤；summary 按除状态外的当前过滤条件统计。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]
    serializer_class = QuestionReportSerializer

    def get_queryset(self):
        queryset = _report_admin_queryset().order_by("-created_at", "-id")
        return _filter_reports(queryset, self.request.query_params)

    def list(self, request, *args, **kwargs):
        params = request.query_params
        base = _report_admin_queryset()
        filtered = _filter_reports(base, params).order_by("-created_at", "-id")
        if "page" in params or "page_size" in params:
            payload = _paginate_queryset(request, filtered, QuestionReportSerializer)
            payload["summary"] = report_summary(_filter_reports(base, params, include_status=False))
            return Response(payload)
        return Response(QuestionReportSerializer(filtered, many=True).data)


class QuestionReportSummaryView(APIView):
    """管理员反馈数量汇总（支持除状态外的相同过滤条件）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request):
        queryset = _filter_reports(
            _report_admin_queryset(), request.query_params, include_status=False
        )
        return Response(report_summary(queryset))


class QuestionReportDetailView(APIView):
    """报错详情与处理（仅管理员）。

    GET 返回完整快照 + 全部处理历史（含内部备注）；
    PATCH 支持 status（工作流名或旧值）/ admin_reply / internal_note，仅内部处理。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def _get_report(self, pk):
        report = _report_admin_queryset().filter(pk=pk).first()
        if report is None:
            return None
        return report

    def get(self, request, pk):
        report = self._get_report(pk)
        if report is None:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(QuestionReportAdminDetailSerializer(report).data)

    def patch(self, request, pk):
        if self._get_report(pk) is None:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = QuestionReportStatusSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            apply_report_update(pk, request.user, serializer.validated_data)
        except FeedbackValidationError as exc:
            raise ValidationError(exc.errors)
        except QuestionReport.DoesNotExist:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        report = self._get_report(pk)
        return Response(QuestionReportAdminDetailSerializer(report).data)


class MyQuestionReportListView(APIView):
    """6.9.42 普通用户查看自己提交的反馈（仅本人，分页，绝不含内部备注）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = (
            QuestionReport.objects.filter(user=request.user)
            .select_related("question", "question__subject", "handled_by")
            .order_by("-created_at", "-id")
        )
        queryset = _filter_reports(queryset, request.query_params)
        payload = _paginate_queryset(
            request, queryset, MyQuestionReportListSerializer, default_page_size=10
        )
        return Response(payload)


class MyQuestionReportDetailView(APIView):
    """6.9.42 普通用户查看单条自己的反馈详情；他人反馈一律 404（不泄露存在性）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        report = (
            QuestionReport.objects.filter(pk=pk, user=request.user)
            .select_related("question", "question__subject", "handled_by")
            .first()
        )
        if report is None:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在或无权查看"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(MyQuestionReportDetailSerializer(report).data)
