"""学习统计与首页汇总视图（6.9.63 自 views.py 拆出）。"""

from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..auth_views import SessionAuthentication401
from ..dashboard_service import build_dashboard_summary
from ..stats_service import (
    TREND_DEFAULT_DAYS,
    TREND_MAX_DAYS,
    WEAK_DEFAULT_LIMIT,
    WEAK_MAX_LIMIT,
    build_learning_stats,
)
from .common import _bounded_int_param


class LearningStatsView(APIView):
    """GET /api/stats/overview/：当前用户的学习统计总览（只读）。

    查询参数：
      - days：趋势天数，1-30，默认 14；
      - weak_limit：返回的薄弱知识点条数，1-20，默认 5。

    返回 overview（累计作答/正确率/连续学习天数）、range（区间汇总）、
    trend（逐日作答数与正确率，含无作答日期）、weak_points（按正确率升序的
    薄弱知识点）、review_progress（错题掌握与重练进度）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        days = _bounded_int_param(
            request.query_params, "days", TREND_DEFAULT_DAYS, 1, TREND_MAX_DAYS
        )
        weak_limit = _bounded_int_param(
            request.query_params,
            "weak_limit",
            WEAK_DEFAULT_LIMIT,
            1,
            WEAK_MAX_LIMIT,
        )
        payload = build_learning_stats(
            request.user, days=days, weak_limit=weak_limit
        )
        payload["code"] = "LEARNING_STATS_OK"
        return Response(payload)


class DashboardSummaryView(APIView):
    """GET /api/dashboard/summary/：首页四卡片聚合（6.9.61，只读，登录用户）。

    一次请求替代首页旧的多请求聚合（全量题目列表 + 试卷列表 + 最多 30 次
    逐卷答案请求 + 状态 + 今日卷详情），口径见 dashboard_service 模块文档。
    返回：
      - counts：questions（题库总数）/ subjects（学科总数）；
      - mine：papers_considered（窗口内可见非练习卷数，最多 30）/ readable
        （其中已解锁可读卷数）/ answered / correct（当前用户作答数 / 答对数）；
      - today：has_paper / can_generate / subject_count / paper_id /
        question_count / answer_unlock_at。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        payload = build_dashboard_summary(request.user)
        payload["code"] = "DASHBOARD_SUMMARY_OK"
        return Response(payload)
