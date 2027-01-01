"""错题本 + 重练视图（登录用户；只读优先，6.9.63 自 views.py 拆出）。"""

from django.db.models import Count, Q
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..auth_views import SessionAuthentication401
from ..models import WrongQuestion
from ..paper_service import PaperGenerationError, get_or_create_retest_paper
from ..serializers import DailyPaperSerializer
from ..wrong_book_service import (
    aggregate_by_knowledge_point,
    list_wrong_questions,
)


def _wrong_book_pagination(request):
    """解析错题列表分页参数，统一 400 错误。"""
    try:
        page = max(1, int(request.query_params.get("page", 1)))
        page_size = min(100, max(1, int(request.query_params.get("page_size", 20))))
    except (TypeError, ValueError):
        raise ValidationError({"page": "page / page_size 必须为整数"})
    return page, page_size


def _serialize_wrong_entry(entry):
    """错题详情序列化：题干快照、原答案、当时作答、解析、答错次数。"""
    snap = entry.snapshot or {}
    return {
        "id": entry.pk,
        "question_id": entry.question_id,
        "content": snap.get("content", ""),
        "question_type": snap.get("question_type", ""),
        "answer": snap.get("answer", {}),
        "explanation": snap.get("explanation", ""),
        "options": snap.get("options", []),
        "knowledge_points": snap.get("knowledge_points", []),
        "user_answer": entry.last_wrong_answer or {},
        "wrong_count": entry.wrong_count,
        "correct_streak": entry.correct_streak,
        "is_mastered": entry.mastered_at is not None,
        "last_wrong_at": entry.last_wrong_at,
        "mastered_at": entry.mastered_at,
    }


class WrongBookSummaryView(APIView):
    """GET /api/wrong-book/summary/：按知识点聚合当前用户错题。

    每个知识点返回错题数 / 未掌握数 / 已掌握数 / 最近错误时间（按知识点计数）；
    顶层 total/unmastered_total/mastered_total 按唯一错题记录统计（6.9.37）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        groups = aggregate_by_knowledge_point(request.user)
        # 6.9.37：汇总数字必须按 WrongQuestion 唯一记录统计。
        # groups 内的 total/unmastered/mastered 仍是按知识点计数（一题多知识点会重复），
        # 供按知识点重练使用，不能拿来当用户级错题总数。
        # 6.9.67：未掌握/已掌握由两次 count() 合并为一次条件聚合。
        totals = WrongQuestion.objects.filter(user=request.user).aggregate(
            unmastered_total=Count("id", filter=Q(mastered_at__isnull=True)),
            mastered_total=Count("id", filter=Q(mastered_at__isnull=False)),
        )
        unmastered_total = totals["unmastered_total"] or 0
        mastered_total = totals["mastered_total"] or 0
        return Response(
            {
                "code": "WRONG_SUMMARY_OK",
                "total": unmastered_total + mastered_total,
                "unmastered_total": unmastered_total,
                "mastered_total": mastered_total,
                "groups": groups,
            }
        )


class WrongBookItemsView(APIView):
    """GET /api/wrong-book/items/：分页返回错题详情（只读）。

    查询参数：
      - knowledge_point_id：按知识点筛选；
      - include_mastered=1：包含已掌握（默认只返回未掌握）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        page, page_size = _wrong_book_pagination(request)
        kp_raw = request.query_params.get("knowledge_point_id")
        knowledge_point_id = None
        if kp_raw not in (None, ""):
            if not str(kp_raw).isdigit():
                raise ValidationError({"knowledge_point_id": "知识点 ID 必须为数字"})
            knowledge_point_id = int(kp_raw)
        include_mastered = str(request.query_params.get("include_mastered", "")).lower() in (
            "1", "true", "yes"
        )
        queryset = list_wrong_questions(
            request.user,
            knowledge_point_id=knowledge_point_id,
            include_mastered=include_mastered,
        )
        total = queryset.count()
        rows = queryset[(page - 1) * page_size:page * page_size]
        return Response(
            {
                "code": "WRONG_ITEMS_OK",
                "count": total,
                "page": page,
                "page_size": page_size,
                "results": [_serialize_wrong_entry(entry) for entry in rows],
            }
        )


class WrongBookRetestView(APIView):
    """POST /api/wrong-book/retest/：从错题池生成重练卷（幂等）。

    复用 paper_service.get_or_create_retest_paper：当天同筛选条件已有未提交
    重练卷则直接复用；返回结构与日常卷一致（DailyPaperSerializer），
    前端据此跳转同一答题页。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        kp_raw = request.data.get("knowledge_point_id")
        knowledge_point_id = None
        if kp_raw not in (None, ""):
            if not str(kp_raw).isdigit():
                raise ValidationError({"knowledge_point_id": "知识点 ID 必须为数字"})
            knowledge_point_id = int(kp_raw)
        try:
            limit = int(request.data.get("limit", 10))
        except (TypeError, ValueError):
            raise ValidationError({"limit": "题量必须为整数"})
        if limit < 1 or limit > 50:
            raise ValidationError({"limit": "题量须在 1-50 之间"})

        try:
            paper, created = get_or_create_retest_paper(
                request.user, knowledge_point_id=knowledge_point_id, limit=limit
            )
        except PaperGenerationError as exc:
            return Response(
                {"code": exc.code, "detail": exc.message},
                status=status.HTTP_409_CONFLICT,
            )
        # 不改动 DailyPaperSerializer，避免破坏 6.9.12「today?subject= 严格旧结构」
        # 约定；重练卷的来源标记在该 API 响应里单独给出。
        paper_payload = dict(DailyPaperSerializer(paper).data)
        paper_payload["source"] = paper.source
        return Response(
            {
                "code": "RETEST_CREATED" if created else "RETEST_REUSED",
                "created": created,
                "paper": paper_payload,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
