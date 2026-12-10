"""6.9.26 错题本 + 重练：API 层与提交钩子测试。"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AnswerRecord,
    DailyPaper,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)
from .paper_service import get_or_create_retest_paper
from .wrong_book_service import record_answer

User = get_user_model()


class WrongBookApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="api_user", password="pw12345")
        self.other = User.objects.create_user(username="api_other", password="pw12345")
        self.subject = Subject.objects.create(name="数学")
        self.kp = self.subject.knowledge_points.create(name="导数")
        self.question = Question.objects.create(
            subject=self.subject, content="f(x)=x² 的导数", question_type="fill",
            answer={"text": "2x"}, explanation="幂函数求导",
            status="published", review_status="approved",
        )
        self.question.knowledge_points.add(self.kp)
        self.client = APIClient()

    def _paper(self, source=DailyPaper.SOURCE_DAILY, owner=None, day_offset=0):
        return DailyPaper.objects.create(
            paper_date=timezone.localdate() + timedelta(days=day_offset),
            subject=self.subject if source == DailyPaper.SOURCE_DAILY else None,
            source=source, owner=owner,
        )

    def _add_question_to_paper(self, paper, question=None):
        from .models import PaperQuestion
        q = question or self.question
        return PaperQuestion.objects.create(
            paper=paper, question=q, order=1,
            snapshot=build_question_snapshot(q),
        )

    # --- 提交钩子沉淀错题 ---
    def test_01_submit_wrong_enters_wrong_book(self):
        self.client.force_authenticate(self.user)
        paper = self._paper()
        self._add_question_to_paper(paper)
        resp = self.client.post(
            f"/api/papers/{paper.pk}/submit/",
            {"answers": [{"question_id": self.question.pk, "answer": {"text": "x"}}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        entry = WrongQuestion.objects.get(user=self.user, question=self.question)
        self.assertEqual(entry.wrong_count, 1)
        self.assertEqual(entry.snapshot["content"], "f(x)=x² 的导数")
        self.assertEqual(entry.last_wrong_answer, {"text": "x"})

    def test_02_submit_correct_after_wrong_sets_streak(self):
        self.client.force_authenticate(self.user)
        wrong_paper = self._paper(day_offset=-1)
        self._add_question_to_paper(wrong_paper)
        self.client.post(
            f"/api/papers/{wrong_paper.pk}/submit/",
            {"answers": [{"question_id": self.question.pk, "answer": {"text": "错"}}]},
            format="json",
        )
        ok_paper = self._paper()
        self._add_question_to_paper(ok_paper)
        self.client.post(
            f"/api/papers/{ok_paper.pk}/submit/",
            {"answers": [{"question_id": self.question.pk, "answer": {"text": "2x"}}]},
            format="json",
        )
        entry = WrongQuestion.objects.get(user=self.user, question=self.question)
        self.assertEqual(entry.correct_streak, 1)
        self.assertIsNone(entry.mastered_at)

    # --- 权限 ---
    def test_03_summary_requires_auth(self):
        resp = self.client.get("/api/wrong-book/summary/")
        self.assertEqual(resp.status_code, 401)

    def test_04_items_requires_auth(self):
        resp = self.client.get("/api/wrong-book/items/")
        self.assertEqual(resp.status_code, 401)

    def test_05_retest_requires_auth(self):
        resp = self.client.post("/api/wrong-book/retest/", {}, format="json")
        self.assertEqual(resp.status_code, 401)

    def test_06_summary_isolated_per_user(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.other)
        resp = self.client.get("/api/wrong-book/summary/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["total"], 0)
        self.assertEqual(resp.data["groups"], [])

    # --- summary 聚合 ---
    def test_07_summary_shape(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=2,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.user)
        resp = self.client.get("/api/wrong-book/summary/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["total"], 1)
        self.assertEqual(resp.data["unmastered_total"], 1)
        group = resp.data["groups"][0]
        self.assertEqual(group["knowledge_point_id"], self.kp.pk)
        self.assertEqual(group["total"], 1)
        self.assertEqual(group["unmastered"], 1)
        self.assertEqual(group["mastered"], 0)
        self.assertIsNotNone(group["last_wrong_at"])

    # --- items 详情 ---
    def test_08_items_shape_and_pagination(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=3,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
            last_wrong_answer={"text": "错答案"},
        )
        self.client.force_authenticate(self.user)
        resp = self.client.get("/api/wrong-book/items/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["count"], 1)
        item = resp.data["results"][0]
        self.assertEqual(item["content"], "f(x)=x² 的导数")
        self.assertEqual(item["answer"], {"text": "2x"})
        self.assertEqual(item["explanation"], "幂函数求导")
        self.assertEqual(item["user_answer"], {"text": "错答案"})
        self.assertEqual(item["wrong_count"], 3)
        self.assertFalse(item["is_mastered"])

    def test_09_items_hides_mastered_by_default(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), mastered_at=timezone.now(),
            snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/wrong-book/items/").data["count"], 0)
        resp = self.client.get("/api/wrong-book/items/?include_mastered=1")
        self.assertEqual(resp.data["count"], 1)
        self.assertTrue(resp.data["results"][0]["is_mastered"])

    def test_10_items_filter_by_knowledge_point(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.user)
        resp = self.client.get(f"/api/wrong-book/items/?knowledge_point_id={self.kp.pk}")
        self.assertEqual(resp.data["count"], 1)
        other_kp = self.subject.knowledge_points.create(name="积分")
        resp = self.client.get(f"/api/wrong-book/items/?knowledge_point_id={other_kp.pk}")
        self.assertEqual(resp.data["count"], 0)

    def test_11_items_invalid_kp_id_returns_400(self):
        self.client.force_authenticate(self.user)
        resp = self.client.get("/api/wrong-book/items/?knowledge_point_id=abc")
        self.assertEqual(resp.status_code, 400)

    # --- retest API ---
    def test_12_retest_creates_paper_with_source(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.user)
        resp = self.client.post("/api/wrong-book/retest/", {}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["code"], "RETEST_CREATED")
        self.assertEqual(resp.data["paper"]["source"], "retest")
        self.assertEqual(resp.data["paper"]["question_count"], 1)

    def test_13_retest_idempotent_via_api(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.user)
        r1 = self.client.post("/api/wrong-book/retest/", {}, format="json")
        r2 = self.client.post("/api/wrong-book/retest/", {}, format="json")
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.data["code"], "RETEST_REUSED")
        self.assertEqual(r1.data["paper"]["id"], r2.data["paper"]["id"])

    def test_14_retest_empty_pool_returns_409(self):
        self.client.force_authenticate(self.user)
        resp = self.client.post("/api/wrong-book/retest/", {}, format="json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "NO_WRONG_QUESTIONS")

    def test_15_retest_isolated_per_user(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.other)
        resp = self.client.post("/api/wrong-book/retest/", {}, format="json")
        self.assertEqual(resp.status_code, 409)

    def test_16_retest_invalid_limit_returns_400(self):
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        self.client.force_authenticate(self.user)
        resp = self.client.post("/api/wrong-book/retest/", {"limit": 999}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_17_retest_lock_window_enforced_by_answer_api(self):
        """重练卷锁窗：生成后立即读答案应 409 ANSWER_LOCKED。"""
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        paper, _ = get_or_create_retest_paper(self.user)
        self.client.force_authenticate(self.user)
        resp = self.client.get(f"/api/papers/{paper.pk}/answers/")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_LOCKED")

    def test_18_retest_answer_unlocks_after_window(self):
        """锁窗过后与日常卷一致可解锁（直接改库模拟时间流逝，不改业务代码）。"""
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        paper, _ = get_or_create_retest_paper(self.user)
        DailyPaper.objects.filter(pk=paper.pk).update(
            answer_unlock_at=timezone.now() - timedelta(minutes=1)
        )
        self.client.force_authenticate(self.user)
        resp = self.client.get(f"/api/papers/{paper.pk}/answers/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["code"], "ANSWER_UNLOCKED")

    def test_19_retest_submit_uses_same_endpoint(self):
        """重练卷走与日常卷完全相同的提交接口，且沉淀错题。"""
        WrongQuestion.objects.create(
            user=self.user, question=self.question, wrong_count=1,
            last_wrong_at=timezone.now(), snapshot=build_question_snapshot(self.question),
        )
        paper, _ = get_or_create_retest_paper(self.user)
        self.client.force_authenticate(self.user)
        resp = self.client.post(
            f"/api/papers/{paper.pk}/submit/",
            {"answers": [{"question_id": self.question.pk, "answer": {"text": "2x"}}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        entry = WrongQuestion.objects.get(user=self.user, question=self.question)
        self.assertEqual(entry.correct_streak, 1)
        # 提交后再次生成应新建（原卷已提交，不满足幂等复用）
        p2, created = get_or_create_retest_paper(self.user)
        self.assertTrue(created)
        self.assertNotEqual(p2.pk, paper.pk)
