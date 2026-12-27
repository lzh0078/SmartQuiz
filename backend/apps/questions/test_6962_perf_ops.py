"""6.9.62 性能与观测配套测试。

覆盖：
  - 状态接口 brief 模式：顶层字段与完整模式同口径；subjects 只含出卷概况；
    已有卷 / 非今日 不触发逐学科预演；今日无卷学科才补跑预演；
  - 日常卷来源隔离：练习卷/重练卷不会让状态接口误报「今日已出卷」；
  - 题库列表：分页结构 / 裸数组兼容 / 服务端筛选 / 非法参数 400 / 非管理员脱敏；
  - 慢请求中间件：超阈值写 WARNING（含方法/路径/状态码/耗时/用户），低于阈值不写，
    静态资源跳过；
  - 迁移 0016 复合索引已建立。
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from . import paper_service
from .models import (
    AnswerRecord,
    DailyPaper,
    KnowledgePoint,
    Question,
    Subject,
)

User = get_user_model()

TOP_LEVEL_KEYS = (
    "paper_date",
    "has_paper",
    "paper_id",
    "by_difficulty",
    "total_available",
    "can_generate",
    "message",
)


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="p62_user", password="pw12345")
        self.other = User.objects.create_user(username="p62_other", password="pw12345")
        self.admin = User.objects.create_user(
            username="p62_admin", password="pw12345", is_staff=True
        )
        self.subject_a = Subject.objects.create(name="学科A")
        self.subject_b = Subject.objects.create(name="学科B")
        self.client = APIClient()
        self.today = timezone.localdate()

    def make_question(self, subject=None, content="题干", **kwargs):
        data = dict(
            subject=subject or self.subject_a,
            content=content,
            question_type="fill",
            answer={"text": "1"},
            explanation="解析",
            difficulty=2,
            status="published",
            review_status="approved",
        )
        data.update(kwargs)
        return Question.objects.create(**data)


class StatusBriefTests(_Base):
    def _status(self, user, date_value, brief=True):
        if user is not None:
            self.client.force_authenticate(user=user)
        else:
            self.client.force_authenticate(user=None)
        query = f"?date={date_value.isoformat()}"
        if brief:
            query += "&brief=1"
        return self.client.get(f"/api/papers/status/{query}")

    def test_brief_top_level_matches_full_and_skips_existing_paper_preview(self):
        daily = DailyPaper.objects.create(
            paper_date=self.today,
            subject=self.subject_a,
            source=DailyPaper.SOURCE_DAILY,
        )
        for index in range(6):
            self.make_question(self.subject_b, f"B题{index}", difficulty=1)

        real = paper_service._subject_result
        with patch(
            "apps.questions.paper_service.selection._subject_result", wraps=real
        ) as mocked:
            resp = self._status(self.user, self.today, brief=True)
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        full = paper_service.get_generation_status(self.today)
        for key in TOP_LEVEL_KEYS:
            self.assertEqual(data[key], full[key], key)

        by_id = {item["subject_id"]: item for item in data["subjects"]}
        entry_a = by_id[self.subject_a.pk]
        entry_b = by_id[self.subject_b.pk]
        self.assertTrue(entry_a["has_paper"])
        self.assertEqual(entry_a["paper_id"], daily.pk)
        self.assertIsNone(entry_a["can_generate"])
        self.assertNotIn("rule", entry_a)
        self.assertNotIn("by_difficulty", entry_a)
        # 今日无卷的学科才补跑预演（学科B题目不足 -> can_generate False + reason）
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(mocked.call_args[0][0], self.subject_b)
        self.assertFalse(entry_b["has_paper"])
        self.assertIsNone(entry_b["paper_id"])
        self.assertFalse(entry_b["can_generate"])
        self.assertIn("approved", entry_b["reason"])

    def test_brief_non_today_skips_all_previews(self):
        tomorrow = self.today + timedelta(days=1)
        with patch(
            "apps.questions.paper_service.selection._subject_result"
        ) as mocked:
            resp = self._status(self.user, tomorrow, brief=True)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(mocked.called)
        for item in resp.data["subjects"]:
            self.assertFalse(item["has_paper"])
            self.assertIsNone(item["paper_id"])
            self.assertIsNone(item["can_generate"])

    def test_brief_history_date_with_paper(self):
        yesterday = self.today - timedelta(days=1)
        daily = DailyPaper.objects.create(
            paper_date=yesterday,
            subject=self.subject_a,
            source=DailyPaper.SOURCE_DAILY,
        )
        with patch(
            "apps.questions.paper_service.selection._subject_result"
        ) as mocked:
            resp = self._status(self.user, yesterday, brief=True)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(mocked.called)
        by_id = {item["subject_id"]: item for item in resp.data["subjects"]}
        self.assertEqual(by_id[self.subject_a.pk]["paper_id"], daily.pk)
        self.assertEqual(resp.data["paper_id"], daily.pk)
        self.assertTrue(resp.data["has_paper"])

    def test_brief_flag_variants_and_invalid_date(self):
        for value in ("1", "true", "YES", "on"):
            resp = self.client.get(
                f"/api/papers/status/?date={self.today.isoformat()}&brief={value}"
            )
            self.assertEqual(resp.status_code, 200, value)
        bad = self.client.get("/api/papers/status/?brief=1&date=not-a-date")
        self.assertEqual(bad.status_code, 400)

    def test_status_ignores_practice_and_retest_papers(self):
        DailyPaper.objects.create(
            paper_date=self.today,
            subject=self.subject_a,
            source=DailyPaper.SOURCE_PRACTICE,
            owner=self.user,
        )
        DailyPaper.objects.create(
            paper_date=self.today,
            subject=None,
            source=DailyPaper.SOURCE_RETEST,
            owner=self.user,
        )
        full = self.client.get(f"/api/papers/status/?date={self.today.isoformat()}")
        self.assertEqual(full.status_code, 200)
        self.assertFalse(full.data["has_paper"])
        self.assertIsNone(full.data["paper_id"])
        for item in full.data["subjects"]:
            self.assertFalse(item["has_paper"])
            self.assertIsNone(item["paper_id"])

        brief = self.client.get(
            f"/api/papers/status/?date={self.today.isoformat()}&brief=1"
        )
        self.assertEqual(brief.status_code, 200)
        self.assertFalse(brief.data["has_paper"])
        for item in brief.data["subjects"]:
            self.assertFalse(item["has_paper"])

        # 日常卷存在时仍取日常卷，不被练习卷/重练卷干扰
        daily = DailyPaper.objects.create(
            paper_date=self.today,
            subject=self.subject_a,
            source=DailyPaper.SOURCE_DAILY,
        )
        full2 = self.client.get(f"/api/papers/status/?date={self.today.isoformat()}")
        self.assertEqual(full2.data["paper_id"], daily.pk)
        by_id = {item["subject_id"]: item for item in full2.data["subjects"]}
        self.assertEqual(by_id[self.subject_a.pk]["paper_id"], daily.pk)


class QuestionListPaginationTests(_Base):
    def setUp(self):
        super().setUp()
        self.q1 = self.make_question(
            self.subject_a, "分数运算 一", question_type="single", difficulty=1
        )
        self.q2 = self.make_question(
            self.subject_a, "分数运算 二", question_type="fill", difficulty=2
        )
        self.q3 = self.make_question(
            self.subject_b, "积分计算 三", question_type="single", difficulty=3
        )
        self.kp = KnowledgePoint.objects.create(
            subject=self.subject_a, name="分式"
        )
        self.q1.knowledge_points.add(self.kp)
        self.client.force_authenticate(user=self.admin)

    def test_legacy_bare_array_kept_without_page_params(self):
        resp = self.client.get("/api/questions/")
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.data, list)
        self.assertEqual(len(resp.data), 3)
        # 排序 -created_at,-id：越晚创建越靠前
        self.assertEqual([item["id"] for item in resp.data], [self.q3.pk, self.q2.pk, self.q1.pk])

    def test_paginated_envelope(self):
        resp = self.client.get("/api/questions/?page=1&page_size=2")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 3)
        self.assertEqual(resp.data["page"], 1)
        self.assertEqual(resp.data["page_size"], 2)
        self.assertEqual(resp.data["total_pages"], 2)
        self.assertEqual(
            [item["id"] for item in resp.data["results"]],
            [self.q3.pk, self.q2.pk],
        )
        self.assertIn("answer", resp.data["results"][0])

        second = self.client.get("/api/questions/?page=2&page_size=2")
        self.assertEqual(
            [item["id"] for item in second.data["results"]], [self.q1.pk]
        )
        empty = self.client.get("/api/questions/?page=5&page_size=2")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.data["results"], [])
        self.assertEqual(empty.data["count"], 3)

    def test_non_admin_paginated_is_sanitized(self):
        self.client.force_authenticate(user=self.user)
        resp = self.client.get("/api/questions/?page=1&page_size=10")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["results"])
        for item in resp.data["results"]:
            self.assertNotIn("answer", item)
            self.assertNotIn("explanation", item)

    def test_server_side_filters(self):
        cases = [
            (f"subject={self.subject_a.pk}", {self.q1.pk, self.q2.pk}),
            (f"knowledge_point={self.kp.pk}", {self.q1.pk}),
            ("question_type=single", {self.q1.pk, self.q3.pk}),
            ("difficulty=2", {self.q2.pk}),
            ("search=积分", {self.q3.pk}),
            ("review_status=approved", {self.q1.pk, self.q2.pk, self.q3.pk}),
            (
                f"subject={self.subject_a.pk}&question_type=single&difficulty=1",
                {self.q1.pk},
            ),
        ]
        for query, expected in cases:
            resp = self.client.get(f"/api/questions/?page=1&page_size=10&{query}")
            self.assertEqual(resp.status_code, 200, query)
            got = {item["id"] for item in resp.data["results"]}
            self.assertEqual(got, expected, query)
            self.assertEqual(resp.data["count"], len(expected), query)

        # 旧行为：非法 review_status 忽略（仍返回全部）
        resp = self.client.get("/api/questions/?review_status=bogus")
        self.assertEqual(len(resp.data), 3)

    def test_invalid_filter_params_return_400(self):
        for query in (
            "page=0",
            "page=abc",
            "page_size=101",
            "subject=abc",
            "subject=0",
            "knowledge_point=-1",
            "question_type=bogus",
            "difficulty=5",
        ):
            resp = self.client.get(f"/api/questions/?{query}")
            self.assertEqual(resp.status_code, 400, query)

    def test_filters_also_apply_to_legacy_array(self):
        resp = self.client.get(f"/api/questions/?subject={self.subject_b.pk}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([item["id"] for item in resp.data], [self.q3.pk])


class SlowRequestMiddlewareTests(_Base):
    def test_slow_request_logged(self):
        @override_settings(SLOW_REQUEST_LOG_MS=0)
        def run():
            with self.assertLogs("smartquiz.slow", level="WARNING") as cm:
                resp = self.client.get("/api/subjects/")
            return resp, cm

        resp, cm = run()
        self.assertEqual(resp.status_code, 200)
        joined = "\n".join(cm.output)
        self.assertIn("slow request GET /api/subjects/", joined)
        self.assertIn("status=200", joined)
        self.assertIn("duration_ms=", joined)
        self.assertIn("user_id=None", joined)

    def test_logged_in_user_id_included(self):
        self.client.force_login(self.user)

        @override_settings(SLOW_REQUEST_LOG_MS=0)
        def run():
            with self.assertLogs("smartquiz.slow", level="WARNING") as cm:
                self.client.get("/api/subjects/")
            return cm

        cm = run()
        self.assertIn(f"user_id={self.user.pk}", "\n".join(cm.output))

    def test_fast_request_not_logged(self):
        with override_settings(SLOW_REQUEST_LOG_MS=600000):
            with self.assertNoLogs("smartquiz.slow", level="WARNING"):
                resp = self.client.get("/api/subjects/")
        self.assertEqual(resp.status_code, 200)

    def test_static_path_skipped(self):
        @override_settings(SLOW_REQUEST_LOG_MS=0)
        def run():
            with self.assertNoLogs("smartquiz.slow", level="WARNING"):
                self.client.get("/static/app.js")

        run()


class MigrationIndexTests(TestCase):
    def test_composite_indexes_created(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND tbl_name='questions_question'"
            )
            question_indexes = {row[0] for row in cursor.fetchall()}
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND tbl_name='questions_answerrecord'"
            )
            answer_indexes = {row[0] for row in cursor.fetchall()}
        self.assertIn("q_subject_review_diff_idx", question_indexes)
        self.assertIn("answerrecord_user_paper_idx", answer_indexes)
