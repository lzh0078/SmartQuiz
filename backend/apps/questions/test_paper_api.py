"""6.9 阶段 F：API 回归（使用内存测试库，不碰正式库）。

通过 Django test runner 执行，验证 6 个 API 场景：
今日试卷、历史列表、试卷详情、生成状态、重复生成、题库不足。
"""

import random
from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.questions.models import DailyPaper, Question, Subject
from apps.questions.paper_service import get_or_create_daily_paper

User = get_user_model()
PREFIX = "__TEST_69_API_"


class PaperAPIRegression(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")
        self.user = User.objects.create_user(
            username=f"{PREFIX}admin", password="testpass123", is_staff=True
        )
        self.fixed_date = date(2026, 6, 15)

    def tearDown(self):
        # 先删试卷（PaperQuestion.question 为 PROTECT），再删题目
        DailyPaper.objects.all().delete()
        Question.objects.filter(subject=self.subject).delete()
        Subject.objects.filter(pk=self.subject.pk).delete()
        User.objects.filter(pk=self.user.pk).delete()

    def _make_questions(self, easy, medium, hard):
        counter = [0]
        for difficulty, count in ((1, easy), (2, medium), (3, hard)):
            for _ in range(count):
                counter[0] += 1
                Question.objects.create(
                    subject=self.subject,
                    content=f"{PREFIX}题{difficulty}-{counter[0]}",
                    question_type=Question.SINGLE,
                    answer={"A": "A"},
                    difficulty=difficulty,
                    status="published",
                    review_status="approved",
                )

    # F-API-1 生成状态：空题库
    def test_api_01_status_empty(self):
        resp = self.client.get("/api/papers/status/")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data["can_generate"])
        self.assertFalse(resp.data["has_paper"])

    # F-API-2 题库不足：POST 生成返回 409 + 报告
    def test_api_02_generate_insufficient(self):
        self.client.force_authenticate(self.user)
        resp = self.client.post("/api/papers/generate/", {"date": "2026-06-15"})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "INSUFFICIENT_QUESTIONS")
        self.assertIn("题库不足", resp.data["detail"])
        self.assertIn("by_difficulty", resp.data["report"])

    # F-API-3 今日试卷：未生成返回 404
    def test_api_03_today_not_found(self):
        # F1：匿名请求先被权限拦截，SessionAuthentication401 下返回 401（前端据此跳登录）；
        # 登录态仍保留"无试卷 404"语义
        resp = self.client.get("/api/papers/today/")
        self.assertEqual(resp.status_code, 401)
        self.client.force_authenticate(self.user)
        resp = self.client.get("/api/papers/today/")
        self.assertEqual(resp.status_code, 404)

    # F-API-4 生成成功 + 今日试卷 + 详情 + 历史 + 重复生成
    def test_api_04_full_flow(self):
        self._make_questions(8, 12, 6)
        self.client.force_authenticate(self.user)

        # 生成（用今天日期，走 today 接口）
        resp = self.client.post("/api/papers/generate/", {})
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(resp.data["created"])
        paper_id = resp.data["paper"]["id"]

        # 今日试卷
        today = self.client.get("/api/papers/today/")
        self.assertEqual(today.status_code, 200)
        self.assertEqual(today.data["id"], paper_id)
        self.assertEqual(len(today.data["items"]), 20)

        # 试卷详情
        detail = self.client.get(f"/api/papers/{paper_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["question_count"], 20)
        self.assertIn("selection_report", detail.data)

        # 历史列表
        listing = self.client.get("/api/papers/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data), 1)

        # 生成状态：已有试卷
        status = self.client.get("/api/papers/status/")
        self.assertTrue(status.data["has_paper"])

        # 重复生成：幂等，返回 200 created=false
        resp2 = self.client.post("/api/papers/generate/", {})
        self.assertEqual(resp2.status_code, 200)
        self.assertFalse(resp2.data["created"])
        self.assertEqual(resp2.data["paper"]["id"], paper_id)

        # 历史列表仍只有 1 份
        listing2 = self.client.get("/api/papers/")
        self.assertEqual(len(listing2.data), 1)

    # F-API-5 未登录生成返回 403
    def test_api_05_generate_requires_auth(self):
        self._make_questions(8, 12, 6)
        resp = self.client.post("/api/papers/generate/", {})
        self.assertEqual(resp.status_code, 403)

    # F-API-6 非法日期参数返回 400
    def test_api_06_bad_date(self):
        resp = self.client.get("/api/papers/status/?date=not-a-date")
        self.assertEqual(resp.status_code, 400)

    # F-API-7 指定日期生成 + 状态按日期查询
    def test_api_07_specific_date(self):
        self._make_questions(8, 12, 6)
        self.client.force_authenticate(self.user)
        resp = self.client.post(
            "/api/papers/generate/", {"date": self.fixed_date.isoformat()}
        )
        self.assertEqual(resp.status_code, 201)
        status = self.client.get(
            f"/api/papers/status/?date={self.fixed_date.isoformat()}"
        )
        self.assertTrue(status.data["has_paper"])
        self.assertEqual(status.data["paper_date"], self.fixed_date.isoformat())
