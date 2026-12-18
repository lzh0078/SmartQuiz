"""6.9.36 用户隔离与权限边界专项测试。

日常卷全员共享；重练卷（详情/题目/答案/提交/列表）仅归属用户与管理员可见。
全部使用 Django 测试数据库，不碰正式库。
"""

from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AnswerRecord,
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)

User = get_user_model()
PREFIX = "__TEST_6936_"
FIXED_DATE = date(2026, 9, 20)
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"


class Isolation6936Tests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")
        self.question = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}单选题",
            question_type=Question.SINGLE,
            answer={"A": True},
            explanation=f"{PREFIX}解析",
            difficulty=1,
            status="published",
            review_status="approved",
        )
        self.a = User.objects.create_user(
            username=f"{PREFIX}a", password="TestPass123!", is_staff=False
        )
        self.b = User.objects.create_user(
            username=f"{PREFIX}b", password="TestPass123!", is_staff=False
        )
        self.admin = User.objects.create_user(
            username=f"{PREFIX}admin", password="TestPass123!", is_staff=True
        )
        # 解锁时间在初次创建后写入（generated_at 是 auto_now_add）
        self.daily = self._make_paper(
            DailyPaper.SOURCE_DAILY, None, timezone.now() - timedelta(minutes=10)
        )
        self.retest_a = self._make_paper(
            DailyPaper.SOURCE_RETEST, self.a, timezone.now() - timedelta(minutes=10)
        )
        self.retest_locked = self._make_paper(
            DailyPaper.SOURCE_RETEST, self.a, timezone.now() + timedelta(minutes=30)
        )

    def _make_paper(self, source, owner, unlock_at, paper_date=FIXED_DATE):
        paper = DailyPaper.objects.create(
            paper_date=paper_date,
            subject=self.subject,
            question_count=1,
            status=DailyPaper.STATUS_READY,
            source=source,
            owner=owner,
        )
        DailyPaper.objects.filter(pk=paper.pk).update(answer_unlock_at=unlock_at)
        PaperQuestion.objects.create(
            paper=paper,
            question=self.question,
            order=1,
            difficulty=self.question.difficulty,
            snapshot=build_question_snapshot(self.question),
        )
        return paper

    def _login(self, user):
        self.client.force_login(user, backend=AUTH_BACKEND)

    def _detail(self, paper):
        return self.client.get(f"/api/papers/{paper.pk}/")

    def _answers(self, paper):
        return self.client.get(f"/api/papers/{paper.pk}/answers/")

    def _submit(self, paper):
        return self.client.post(
            f"/api/papers/{paper.pk}/submit/",
            {"answers": [{"question_id": self.question.pk, "answer": {"A": True}}]},
            format="json",
        )

    # ---------------- 详情（题目快照） ----------------

    def test_01_daily_detail_shared(self):
        self._login(self.b)
        resp = self._detail(self.daily)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data["items"]), 1)

    def test_02_owner_can_read_own_retest_detail(self):
        self._login(self.a)
        self.assertEqual(self._detail(self.retest_a).status_code, 200)

    def test_03_other_user_retest_detail_is_404(self):
        self._login(self.b)
        resp = self._detail(self.retest_a)
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.data["code"], "PAPER_NOT_FOUND")
        self.assertNotIn("items", resp.data)

    def test_04_admin_can_read_other_retest_detail(self):
        self._login(self.admin)
        self.assertEqual(self._detail(self.retest_a).status_code, 200)

    # ---------------- 答案接口 ----------------

    def test_05_owner_reads_unlocked_retest_answers(self):
        self._login(self.a)
        resp = self._answers(self.retest_a)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["code"], "ANSWER_UNLOCKED")
        self.assertEqual(resp.data["items"][0]["answer"], {"A": True})

    def test_06_other_user_retest_answers_404_after_unlock(self):
        self._login(self.b)
        resp = self._answers(self.retest_a)
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn("items", resp.data)

    def test_07_other_user_retest_answers_404_before_unlock(self):
        # 归属校验在时间锁之前，不能用 409 泄露他人试卷的锁状态
        self._login(self.b)
        resp = self._answers(self.retest_locked)
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn("remaining_seconds", resp.data)

    def test_08_admin_can_read_other_retest_answers(self):
        self._login(self.admin)
        self.assertEqual(self._answers(self.retest_a).status_code, 200)

    def test_09_time_lock_still_enforced_for_owner(self):
        self._login(self.a)
        resp = self._answers(self.retest_locked)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_LOCKED")
        self.assertNotIn("items", resp.data)

    def test_10_daily_answers_shared_but_grading_is_self_only(self):
        self._login(self.a)
        self.assertEqual(self._submit(self.daily).status_code, 200)
        self._login(self.b)
        resp = self._answers(self.daily)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data["items"][0]["submitted"])
        self.assertIsNone(resp.data["items"][0]["is_correct"])

    # ---------------- 提交接口 ----------------

    def test_11_owner_can_submit_retest(self):
        self._login(self.a)
        resp = self._submit(self.retest_a)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 1)
        self.assertEqual(
            AnswerRecord.objects.filter(paper=self.retest_a, user=self.a).count(), 1
        )

    def test_12_other_user_submit_retest_is_404_with_zero_writes(self):
        self._login(self.b)
        resp = self._submit(self.retest_a)
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.data["code"], "PAPER_NOT_FOUND")
        self.assertEqual(AnswerRecord.objects.count(), 0)
        self.assertEqual(WrongQuestion.objects.count(), 0)

    def test_13_daily_submit_still_allowed_for_any_user(self):
        self._login(self.b)
        self.assertEqual(self._submit(self.daily).status_code, 200)
        self.assertTrue(
            AnswerRecord.objects.filter(paper=self.daily, user=self.b).exists()
        )

    # ---------------- 列表与今日卷 ----------------

    def test_14_history_list_hides_other_retest(self):
        self._login(self.b)
        resp = self.client.get("/api/papers/")
        self.assertEqual(resp.status_code, 200)
        ids = [row["id"] for row in resp.data]
        self.assertIn(self.daily.pk, ids)
        self.assertNotIn(self.retest_a.pk, ids)

    def test_15_history_list_keeps_own_retest_and_admin_sees_all(self):
        self._login(self.a)
        ids = [row["id"] for row in self.client.get("/api/papers/").data]
        self.assertIn(self.daily.pk, ids)
        self.assertIn(self.retest_a.pk, ids)
        self._login(self.admin)
        admin_ids = [row["id"] for row in self.client.get("/api/papers/").data]
        self.assertIn(self.retest_a.pk, admin_ids)
        self.assertIn(self.retest_locked.pk, admin_ids)

    def test_16_today_returns_only_daily_paper(self):
        today = timezone.localdate()
        today_daily = self._make_paper(
            DailyPaper.SOURCE_DAILY, None,
            timezone.now() - timedelta(minutes=10), paper_date=today,
        )
        self._make_paper(
            DailyPaper.SOURCE_RETEST, self.a,
            timezone.now() - timedelta(minutes=10), paper_date=today,
        )
        self._login(self.a)
        resp = self.client.get("/api/papers/today/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["id"], today_daily.pk)
        self.assertEqual([p["paper_id"] for p in resp.data["papers"]], [today_daily.pk])
