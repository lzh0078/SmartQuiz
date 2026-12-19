"""6.9.46 专项测试：填空题 / 解答题（fill、short_answer）自评对错提交。

覆盖：
  - grade_answer 对 self_correct 布尔自评的判分（真/假/非布尔）；
  - 旧文本提交格式仍兼容；
  - 提交接口保存自评结果、正确写入错题池、重复提交幂等、解锁后可见；
  - 自评错误不会写入答案文本，也不需要标准答案参与比较。
"""

from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.questions.answer_service import grade_answer
from apps.questions.models import (
    AnswerRecord,
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)

User = get_user_model()
PREFIX = "__TEST_6946_SELF_JUDGE_"
FIXED_DATE = date(2026, 7, 2)


class SelfJudgeGradingTests(TestCase):
    def test_fill_self_correct_true_and_false(self):
        ok, err = grade_answer("fill", {"text": "42"}, {"self_correct": True})
        self.assertTrue(ok)
        self.assertIsNone(err)
        ok, err = grade_answer("fill", {"text": "42"}, {"self_correct": False})
        self.assertFalse(ok)
        self.assertIsNone(err)

    def test_short_answer_self_correct(self):
        ok, err = grade_answer("short_answer", {"text": "x=1"}, {"self_correct": True})
        self.assertTrue(ok)
        self.assertIsNone(err)
        ok, err = grade_answer("short_answer", {"text": "x=1"}, {"self_correct": False})
        self.assertFalse(ok)
        self.assertIsNone(err)

    def test_self_correct_must_be_bool(self):
        for bad in ("true", 1, 0, None, [], {}):
            ok, err = grade_answer("fill", {"text": "42"}, {"self_correct": bad})
            self.assertFalse(ok)
            self.assertIn("自评结果", err)
            ok, err = grade_answer("short_answer", {"text": "x=1"}, {"self_correct": bad})
            self.assertFalse(ok)
            self.assertIn("自评结果", err)

    def test_legacy_text_format_still_supported(self):
        ok, err = grade_answer("fill", {"text": " A  B "}, {"text": "A B"})
        self.assertTrue(ok)
        self.assertIsNone(err)
        ok, err = grade_answer("short_answer", {"text": "hello"}, {"text": ""})
        self.assertFalse(ok)
        self.assertIn("答案为空", err)


class SelfJudgeSubmitApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.subject = Subject.objects.create(name=f"{PREFIX}数学")
        self.user = User.objects.create_user(
            username=f"{PREFIX}user", password="pw123456", is_staff=False
        )
        self.q_single = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}单选", question_type=Question.SINGLE,
            answer={"A": True}, difficulty=1, status="published", review_status="approved",
        )
        self.q_fill = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}填空", question_type=Question.FILL,
            answer={"text": "42"}, difficulty=1, status="published", review_status="approved",
        )
        self.q_short = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}解答", question_type=Question.SHORT,
            answer={"text": "详细解答"}, difficulty=1, status="published",
            review_status="approved",
        )
        self.paper = DailyPaper.objects.create(
            paper_date=FIXED_DATE, question_count=3,
            generated_at=timezone.now() - timedelta(minutes=10),
        )
        self.paper.answer_unlock_at = self.paper.generated_at + timedelta(minutes=30)
        self.paper.save(update_fields=["answer_unlock_at", "generated_at"])
        for order, q in enumerate([self.q_single, self.q_fill, self.q_short]):
            PaperQuestion.objects.create(
                paper=self.paper, question=q, order=order,
                difficulty=q.difficulty, snapshot=build_question_snapshot(q),
            )
        self.url_answers = f"/api/papers/{self.paper.pk}/answers/"
        self.url_submit = f"/api/papers/{self.paper.pk}/submit/"

    def tearDown(self):
        AnswerRecord.objects.filter(paper=self.paper).delete()
        WrongQuestion.objects.filter(user=self.user).delete()
        PaperQuestion.objects.filter(paper=self.paper).delete()
        DailyPaper.objects.filter(pk=self.paper.pk).delete()
        Question.objects.filter(subject=self.subject).delete()
        Subject.objects.filter(pk=self.subject.pk).delete()
        User.objects.filter(pk=self.user.pk).delete()

    def test_submit_self_judged_without_text_and_wrong_book(self):
        self.client.force_authenticate(self.user)
        payload = {"answers": [
            {"question_id": self.q_single.pk, "answer": {"A": True}},
            {"question_id": self.q_fill.pk, "answer": {"self_correct": False}},
            {"question_id": self.q_short.pk, "answer": {"self_correct": True}},
        ]}
        resp = self.client.post(self.url_submit, payload, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 3)
        self.assertEqual(resp.data["rejected"], [])
        self.assertNotIn("is_correct", str(resp.data))

        rec_fill = AnswerRecord.objects.get(paper=self.paper, user=self.user, question=self.q_fill)
        self.assertEqual(rec_fill.answer, {"self_correct": False})
        self.assertFalse(rec_fill.is_correct)
        rec_short = AnswerRecord.objects.get(paper=self.paper, user=self.user, question=self.q_short)
        self.assertEqual(rec_short.answer, {"self_correct": True})
        self.assertTrue(rec_short.is_correct)

        self.assertTrue(WrongQuestion.objects.filter(user=self.user, question=self.q_fill).exists())
        self.assertFalse(WrongQuestion.objects.filter(user=self.user, question=self.q_short).exists())
        self.assertFalse(WrongQuestion.objects.filter(user=self.user, question=self.q_single).exists())

        now = self.paper.answer_unlock_at + timedelta(minutes=1)
        with patch("apps.questions.views.timezone.now", return_value=now):
            aresp = self.client.get(self.url_answers)
        self.assertEqual(aresp.status_code, 200)
        items = {i["question_id"]: i for i in aresp.data["items"]}
        self.assertFalse(items[self.q_fill.pk]["is_correct"])
        self.assertEqual(items[self.q_fill.pk]["user_answer"], {"self_correct": False})
        self.assertTrue(items[self.q_short.pk]["is_correct"])
        self.assertEqual(items[self.q_short.pk]["user_answer"], {"self_correct": True})

    def test_resubmit_self_judge_updates_existing_record_and_streak(self):
        self.client.force_authenticate(self.user)
        self.client.post(self.url_submit, {"answers": [
            {"question_id": self.q_fill.pk, "answer": {"self_correct": False}},
        ]}, format="json")
        self.assertFalse(
            AnswerRecord.objects.get(paper=self.paper, user=self.user, question=self.q_fill).is_correct
        )
        resp = self.client.post(self.url_submit, {"answers": [
            {"question_id": self.q_fill.pk, "answer": {"self_correct": True}},
        ]}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 1)
        self.assertEqual(
            AnswerRecord.objects.filter(
                paper=self.paper, user=self.user, question=self.q_fill
            ).count(),
            1,
        )
        rec = AnswerRecord.objects.get(paper=self.paper, user=self.user, question=self.q_fill)
        self.assertTrue(rec.is_correct)
        self.assertEqual(rec.answer, {"self_correct": True})
        entry = WrongQuestion.objects.get(user=self.user, question=self.q_fill)
        self.assertEqual(entry.correct_streak, 1)

    def test_invalid_self_correct_rejected_without_record(self):
        self.client.force_authenticate(self.user)
        resp = self.client.post(self.url_submit, {"answers": [
            {"question_id": self.q_fill.pk, "answer": {"self_correct": "yes"}},
            {"question_id": self.q_short.pk, "answer": {"self_correct": 1}},
            {"question_id": self.q_single.pk, "answer": {"A": True}},
        ]}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 1)
        self.assertEqual(len(resp.data["rejected"]), 2)
        for item in resp.data["rejected"]:
            self.assertIn("自评结果必须为 true/false", item["detail"])
        self.assertFalse(
            AnswerRecord.objects.filter(
                paper=self.paper, user=self.user,
                question_id__in=[self.q_fill.pk, self.q_short.pk],
            ).exists()
        )

    def test_legacy_text_submission_still_accepted(self):
        self.client.force_authenticate(self.user)
        resp = self.client.post(self.url_submit, {"answers": [
            {"question_id": self.q_fill.pk, "answer": {"text": "42"}},
            {"question_id": self.q_short.pk, "answer": {"text": "详细解答"}},
        ]}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 2)
        rec_fill = AnswerRecord.objects.get(paper=self.paper, user=self.user, question=self.q_fill)
        self.assertTrue(rec_fill.is_correct)
        self.assertEqual(rec_fill.answer, {"text": "42"})
