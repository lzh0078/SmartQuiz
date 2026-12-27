"""网页导入 API（仅管理员；文件在内存解析，不落盘，6.9.63 自 views.py 拆出）。"""

from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from ..audit_log import write_event
from ..auth_views import SessionAuthentication401
from ..import_service import ImportInputError, apply_import, parse_upload, preview_import
from ..login_rate import client_ip
from ..models import ImportBatch, Subject


class ImportBatchListSerializer(serializers.ModelSerializer):
    """批次列表：不携带 report 明细，降低列表接口开销。"""

    subject_name = serializers.SerializerMethodField()
    uploaded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = ImportBatch
        fields = (
            "id",
            "file_name",
            "source_filename",
            "subject",
            "subject_name",
            "total_rows",
            "success_count",
            "duplicate_count",
            "failed_count",
            "status",
            "mode",
            "uploaded_by",
            "uploaded_by_name",
            "imported_at",
        )

    def get_subject_name(self, obj):
        return obj.subject.name if obj.subject_id else None

    def get_uploaded_by_name(self, obj):
        return obj.uploaded_by.username if obj.uploaded_by_id else None


class ImportBatchDetailSerializer(ImportBatchListSerializer):
    """批次详情：额外返回逐行失败原因（report.items）。"""

    class Meta(ImportBatchListSerializer.Meta):
        fields = ImportBatchListSerializer.Meta.fields + ("report",)


def _import_subject(request):
    """从表单字段解析学科；缺失/非法/不存在统一 400。"""
    raw = request.data.get("subject")
    if raw in (None, ""):
        raise ValidationError({"subject": "请选择学科"})
    try:
        return Subject.objects.get(pk=int(raw))
    except (TypeError, ValueError):
        raise ValidationError({"subject": "学科 ID 必须为数字"})
    except Subject.DoesNotExist:
        raise ValidationError({"subject": "学科不存在"})


def _import_upload(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise ValidationError({"file": "请选择上传文件"})
    return uploaded


def _audit_import(kind, request, filename, rows, result, http_status, subject=None):
    """导入审计：只写白名单字段，绝不写文件内容或凭据。"""
    write_event(
        kind,
        ip=client_ip(request),
        path=request.path,
        status=http_status,
        username=getattr(request.user, "username", "") or "",
        filename=str(filename or "")[:120],
        rows=rows,
        result=str(result)[:120],
        subject=subject.name if subject is not None else "",
    )


def _parse_import_request(request, subject):
    """公共前置：取出上传对象 → 内存解析 → 返回 (uploaded, rows) 或 Response 错误。"""
    uploaded = _import_upload(request)
    try:
        rows = parse_upload(
            uploaded.read(), uploaded.name, uploaded.content_type, subject.name
        )
    except ImportInputError as exc:
        return None, None, Response(
            {"code": "IMPORT_INVALID", "detail": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return uploaded, rows, None


class ImportPreviewView(APIView):
    """POST /api/imports/preview/：只校验不写库，返回逐行错误与统计。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def post(self, request):
        try:
            subject = _import_subject(request)
            uploaded, rows, error = _parse_import_request(request, subject)
        except ValidationError:
            # 学科/文件字段缺失也要留下审计痕迹（不记请求体内容）
            _audit_import(
                "import_preview", request, "", 0, "invalid",
                status.HTTP_400_BAD_REQUEST,
            )
            raise
        if error is not None:
            _audit_import(
                "import_preview", request, getattr(uploaded, "name", ""),
                0, "invalid", error.status_code, subject,
            )
            return error
        stats = preview_import(rows, subject, request.user)
        _audit_import(
            "import_preview", request, uploaded.name, stats["total"],
            f"ok={stats['ok']} duplicate={stats['duplicate']} invalid={stats['invalid']} "
            f"near={stats.get('near_duplicate', 0)}",
            status.HTTP_200_OK, subject,
        )
        return Response({"code": "PREVIEW_OK", **stats})


class ImportApplyView(APIView):
    """POST /api/imports/：正式导入（confirm=true）；GET：批次列表（分页）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request):
        try:
            page = max(1, int(request.query_params.get("page", 1)))
            page_size = min(100, max(1, int(request.query_params.get("page_size", 20))))
        except (TypeError, ValueError):
            raise ValidationError({"page": "page / page_size 必须为整数"})
        queryset = ImportBatch.objects.select_related(
            "subject", "uploaded_by"
        ).all()
        total = queryset.count()
        rows = queryset[(page - 1) * page_size:page * page_size]
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": ImportBatchListSerializer(rows, many=True).data,
        })

    def post(self, request):
        confirm = str(request.data.get("confirm", "")).strip().lower()
        if confirm not in ("true", "1", "yes"):
            return Response(
                {
                    "code": "CONFIRM_REQUIRED",
                    "detail": "正式导入必须携带 confirm=true（请先调用 preview）",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            subject = _import_subject(request)
            uploaded, rows, error = _parse_import_request(request, subject)
        except ValidationError:
            _audit_import(
                "import_apply", request, "", 0, "invalid",
                status.HTTP_400_BAD_REQUEST,
            )
            raise
        if error is not None:
            _audit_import(
                "import_apply", request, getattr(uploaded, "name", ""),
                0, "invalid", error.status_code, subject,
            )
            return error
        result = apply_import(
            rows, subject, request.user,
            source_filename=uploaded.name,
            batch_name=f"网页导入: {uploaded.name}",
        )
        _audit_import(
            "import_apply", request, uploaded.name, result["total"],
            f"success={result['success']} duplicate={result['duplicate']} "
            f"failed={result['failed']} near={result.get('near_duplicate', 0)} "
            f"batch={result['batch_id']}",
            status.HTTP_201_CREATED, subject,
        )
        return Response({"code": "IMPORT_OK", **result}, status=status.HTTP_201_CREATED)


class ImportDetailView(RetrieveAPIView):
    """GET /api/imports/{id}/：批次详情 + 逐行失败原因（仅管理员）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]
    serializer_class = ImportBatchDetailSerializer
    queryset = ImportBatch.objects.select_related("subject", "uploaded_by").all()
