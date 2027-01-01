"""6.9.67 代码质量回归：首页/错题汇总条件聚合与反馈分页辅助复用。

覆盖：
  - 首页汇总 _build_mine：作答数与答对数由一次条件聚合得到，仅 1 条 AnswerRecord 查询；
  - 错题汇总：未掌握/已掌握由一次条件聚合得到，数字正确且仅 1 条聚合查询；
  - 反馈视图（views.reports）不再重复定义分页/整数参数辅助，与 views.common 共用同一实现。
"""

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from . import dashboard_service
from .models import AnswerRecord, DailyPaper, Question, Subject, WrongQuestion
from .views import common as view_common
from .views import reports as view_reports

User = get_user_model()


def _sql_list(ctx):
    return [q["sql"] for q in ctx.captured_queries]


class DashboardMineAggregateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="agg_dash", password="pw12345")
        self.subject = Subject.objects.create(name="聚合学科")
        self.paper = DailyPaper.objects.create(
            paper_date=timezone.localdate(),
            subject=self.subject,
            source=DailyPaper.SOURCE_DAILY,
        )
        self.paper.answer_unlock_at = timezone.now() - timedelta(minutes=1)
        self.paper.save(update_fields=["answer_unlock_at"])
        self.questions = []
        for i in range(4):
            q = Question.objects.create(
                subject=self.subject,
                content="聚合题-%d" % i,
                question_type="fill",
                answer={"text": "1"},
                explanation="解析",
                status="published",
                review_status="approved",
            )
            self.questions.append(q)
        for i, q in enumerate(self.questions):
            AnswerRecord.objects.create(
                user=self.user,
                paper=self.paper,
                question=q,
                answer={"text": "1"},
                is_correct=(i < 3),
            )

    def test_build_mine_single_answerrecord_query(self):
        now = timezone.now()
        with CaptureQueriesContext(connection) as ctx:
            result = dashboard_service._build_mine(self.user, now)
        self.assertEqual(result["answered"], 4)
        self.assertEqual(result["correct"], 3)
        self.assertEqual(result["papers_considered"], 1)
        self.assertEqual(result["readable"], 1)
        answer_queries = [sql for sql in _sql_list(ctx) if "questions_answerrecord" in sql]
        self.assertEqual(len(answer_queries), 1, answer_queries)
        self.assertIn("COUNT(", answer_queries[0].upper())

    def test_build_mine_no_readable_papers_zero(self):
        now = timezone.now() - timedelta(days=2)
        with CaptureQueriesContext(connection) as ctx:
            result = dashboard_service._build_mine(self.user, now)
        self.assertEqual(result["answered"], 0)
        self.assertEqual(result["correct"], 0)
        self.assertEqual(result["readable"], 0)
        answer_queries = [sql for sql in _sql_list(ctx) if "questions_answerrecord" in sql]
        # 无可读试卷时 IN () 为空，Django 直接短路，不发出任何作答查询
        self.assertEqual(len(answer_queries), 0, answer_queries)

    def test_dashboard_api_still_returns_same_numbers(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get("/api/dashboard/summary/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["mine"]["answered"], 4)
        self.assertEqual(payload["mine"]["correct"], 3)
        self.assertEqual(payload["counts"]["subjects"], 1)


class WrongBookSummaryAggregateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="agg_wb", password="pw12345")
        self.subject = Subject.objects.create(name="错题学科")
        self.question = Question.objects.create(
            subject=self.subject,
            content="错题-1",
            question_type="fill",
            answer={"text": "1"},
            explanation="解析",
            status="published",
            review_status="approved",
        )
        self.other = Question.objects.create(
            subject=self.subject,
            content="错题-2",
            question_type="fill",
            answer={"text": "1"},
            explanation="解析",
            status="published",
            review_status="approved",
        )
        now = timezone.now()
        WrongQuestion.objects.create(
            user=self.user,
            question=self.question,
            wrong_count=1,
            correct_streak=0,
            last_wrong_at=now,
        )
        WrongQuestion.objects.create(
            user=self.user,
            question=self.other,
            wrong_count=2,
            correct_streak=2,
            last_wrong_at=now,
            mastered_at=now,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_summary_counts_and_single_aggregate_query(self):
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get("/api/wrong-book/summary/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["unmastered_total"], 1)
        self.assertEqual(payload["mastered_total"], 1)
        # 聚合只针对 wrongquestion 表做一次 COUNT(...) 条件聚合（另一条为聚合/分组查询）
        wq_sql = [sql for sql in _sql_list(ctx) if "questions_wrongquestion" in sql]
        aggregate_sql = [
            sql for sql in wq_sql if "COUNT(" in sql.upper() and "GROUP BY" not in sql.upper()
        ]
        self.assertEqual(len(aggregate_sql), 1, wq_sql)
        sql_upper = aggregate_sql[0].upper()
        self.assertTrue("FILTER (" in sql_upper or "CASE" in sql_upper, sql_upper)


class ReportsHelpersReuseTests(TestCase):
    def test_reports_uses_common_pagination_helpers(self):
        self.assertIs(view_reports._paginate_queryset, view_common._paginate_queryset)
        self.assertIs(view_reports._positive_int_param, view_common._positive_int_param)

    def test_common_pagination_helper_behavior(self):
        user = User.objects.create_user(username="page_user", password="pw12345")
        client = APIClient()
        client.force_authenticate(user)
        with mock.patch.object(
            view_reports, "_paginate_queryset", wraps=view_common._paginate_queryset
        ) as wrapped:
            response = client.get("/api/my/question-reports/?page=1&page_size=5")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(wrapped.called)
