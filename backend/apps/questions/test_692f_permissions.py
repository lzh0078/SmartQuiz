"""6.9.2-F 专项测试：普通答题用户权限、30 分钟边界、跨用户隔离、题库权限回归。

全部使用 Django 测试数据库（manage.py test 自动创建/销毁），不碰正式数据库。
"""

from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.questions.models import (
    AnswerRecord,
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    build_question_snapshot,
)

User = get_user_model()
PREFIX = "__TEST_F_PERM_"
FIXED_DATE = date(2026, 8, 20)
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"


def has_exact_key(obj, target):
    """递归检查响应中是否出现指定键（精确匹配，不做子串匹配）。"""
    if isinstance(obj, dict):
        return target in obj or any(has_exact_key(value, target) for value in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(has_exact_key(value, target) for value in obj)
    return False


class AnswerPermissionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")

        self.q1 = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}单选",
            question_type=Question.SINGLE,
            answer={"A": True},
            explanation="单选解析-A",
            difficulty=1,
            status="published",
            review_status="approved",
        )
        self.q2 = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}填空",
            question_type=Question.FILL,
            answer={"text": "42"},
            explanation="填空解析-42",
            difficulty=1,
            status="published",
            review_status="approved",
        )

        self.paper = DailyPaper.objects.create(
            paper_date=FIXED_DATE,
            question_count=2,
            status=DailyPaper.STATUS_READY,
        )
        generated_at = timezone.now() - timedelta(minutes=10)
        self.unlock_at = generated_at + timedelta(minutes=30)
        DailyPaper.objects.filter(pk=self.paper.pk).update(
            generated_at=generated_at,
            answer_unlock_at=self.unlock_at,
        )
        self.paper.refresh_from_db()
        for order, question in enumerate([self.q1, self.q2], start=1):
            PaperQuestion.objects.create(
                paper=self.paper,
                question=question,
                order=order,
                difficulty=question.difficulty,
                snapshot=build_question_snapshot(question),
            )

        self.normal = User.objects.create_user(
            username=f"{PREFIX}normal", password="TestPass123!", is_staff=False
        )
        self.other_normal = User.objects.create_user(
            username=f"{PREFIX}other_normal", password="TestPass123!", is_staff=False
        )
        self.staff = User.objects.create_user(
            username=f"{PREFIX}staff", password="TestPass123!", is_staff=True
        )
        self.other_staff = User.objects.create_user(
            username=f"{PREFIX}other_staff", password="TestPass123!", is_staff=True
        )

        self.url_answers = f"/api/papers/{self.paper.pk}/answers/"
        self.url_submit = f"/api/papers/{self.paper.pk}/submit/"
        self.url_detail = f"/api/papers/{self.paper.pk}/"
        self.correct_payload = {
            "answers": [
                {"question_id": self.q1.pk, "answer": {"A": True}},
                {"question_id": self.q2.pk, "answer": {"text": "42"}},
            ]
        }

    def _login(self, user):
        if user is None:
            self.client.logout()
        else:
            self.client.force_login(user, backend=AUTH_BACKEND)

    def _answers(self, user, at):
        self._login(user)
        with patch("apps.questions.views.timezone.now", return_value=at):
            return self.client.get(self.url_answers)

    def _submit(self, user, payload):
        self._login(user)
        return self.client.post(self.url_submit, payload, format="json")

    # ---------------- A. 匿名用户 ----------------

    def test_a1_anonymous_submit_rejected(self):
        resp = self._submit(None, self.correct_payload)
        self.assertIn(resp.status_code, (401, 403))
        self.assertEqual(AnswerRecord.objects.count(), 0)

    def test_a2_anonymous_locked_answers_rejected(self):
        resp = self._answers(None, self.unlock_at - timedelta(seconds=1))
        self.assertIn(resp.status_code, (401, 403))
        self.assertFalse(has_exact_key(resp.data, "answer"))
        self.assertFalse(has_exact_key(resp.data, "explanation"))

    def test_a3_anonymous_unlocked_answers_rejected(self):
        resp = self._answers(None, self.unlock_at)
        self.assertIn(resp.status_code, (401, 403))
        self.assertFalse(has_exact_key(resp.data, "answer"))
        self.assertFalse(has_exact_key(resp.data, "explanation"))

    # ---------------- B. 普通登录用户 ----------------

    def test_b1_normal_can_submit_before_unlock(self):
        resp = self._submit(self.normal, self.correct_payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 2)
        self.assertEqual(resp.data["rejected"], [])
        self.assertFalse(has_exact_key(resp.data, "answer"))
        self.assertFalse(has_exact_key(resp.data, "explanation"))
        self.assertFalse(has_exact_key(resp.data, "is_correct"))
        records = AnswerRecord.objects.filter(paper=self.paper, user=self.normal)
        self.assertEqual(records.count(), 2)
        self.assertTrue(all(rec.user_id == self.normal.pk for rec in records))

    def test_b2_repeat_submit_is_idempotent(self):
        self._submit(self.normal, self.correct_payload)
        self._submit(self.normal, self.correct_payload)
        self.assertEqual(
            AnswerRecord.objects.filter(paper=self.paper, user=self.normal).count(), 2
        )

    def test_b3_normal_29_59_gets_409(self):
        resp = self._answers(self.normal, self.unlock_at - timedelta(seconds=1))
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_LOCKED")
        self.assertEqual(resp.data["remaining_seconds"], 1)
        self.assertNotIn("items", resp.data)

    def test_b4_normal_30_00_gets_200(self):
        resp = self._answers(self.normal, self.unlock_at)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["code"], "ANSWER_UNLOCKED")
        self.assertEqual(len(resp.data["items"]), 2)

    def test_b5_normal_30_01_gets_200(self):
        resp = self._answers(self.normal, self.unlock_at + timedelta(seconds=1))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["code"], "ANSWER_UNLOCKED")

    def test_b6_locked_response_has_no_answer_fields(self):
        resp = self._answers(self.normal, self.unlock_at - timedelta(seconds=1))
        self.assertEqual(resp.status_code, 409)
        self.assertFalse(has_exact_key(resp.data, "answer"))
        self.assertFalse(has_exact_key(resp.data, "explanation"))
        self.assertFalse(has_exact_key(resp.data, "is_correct"))

    def test_b7_unlocked_response_has_answer_and_explanation(self):
        resp = self._answers(self.normal, self.unlock_at + timedelta(minutes=1))
        self.assertEqual(resp.status_code, 200)
        answers = {item["question_id"]: item["answer"] for item in resp.data["items"]}
        explanations = {
            item["question_id"]: item["explanation"] for item in resp.data["items"]
        }
        self.assertEqual(answers[self.q1.pk], {"A": True})
        self.assertEqual(answers[self.q2.pk], {"text": "42"})
        self.assertEqual(explanations[self.q1.pk], "单选解析-A")
        self.assertEqual(explanations[self.q2.pk], "填空解析-42")

    def test_b8_normal_gets_own_grading_result(self):
        self._submit(self.normal, self.correct_payload)
        resp = self._answers(self.normal, self.unlock_at + timedelta(minutes=1))
        self.assertEqual(resp.status_code, 200)
        items = {item["question_id"]: item for item in resp.data["items"]}
        for qid in (self.q1.pk, self.q2.pk):
            self.assertTrue(items[qid]["submitted"])
            self.assertTrue(items[qid]["is_correct"])

    def test_b9_normal_cannot_read_other_user_grading(self):
        wrong_payload = {
            "answers": [
                {"question_id": self.q1.pk, "answer": {"B": True}},
                {"question_id": self.q2.pk, "answer": {"text": "wrong"}},
            ]
        }
        self._submit(self.other_normal, wrong_payload)
        self._submit(self.normal, self.correct_payload)
        other_records = list(
            AnswerRecord.objects.filter(paper=self.paper, user=self.other_normal)
        )
        self.assertEqual(len(other_records), 2)
        self.assertTrue(all(not rec.is_correct for rec in other_records))

        resp = self._answers(self.normal, self.unlock_at + timedelta(minutes=1))
        self.assertEqual(resp.status_code, 200)
        items = {item["question_id"]: item for item in resp.data["items"]}
        for qid in (self.q1.pk, self.q2.pk):
            self.assertTrue(items[qid]["is_correct"])
        # 响应中只携带当前用户的作答，不出现其他用户的错误答案
        self.assertNotIn(str({"B": True}), str(resp.data["items"]))
        self.assertNotIn("wrong", str(resp.data["items"]))

    def test_b10_user_id_parameter_cannot_read_or_write_as_other(self):
        # GET：带 user_id 参数也不能读取他人判分
        self._submit(self.other_normal, {
            "answers": [{"question_id": self.q1.pk, "answer": {"B": True}}]
        })
        self._login(self.normal)
        with patch("apps.questions.views.timezone.now", return_value=self.unlock_at):
            resp = self.client.get(
                self.url_answers, {"user_id": self.other_normal.pk}
            )
        self.assertEqual(resp.status_code, 200)
        items = {item["question_id"]: item for item in resp.data["items"]}
        for qid in (self.q1.pk, self.q2.pk):
            self.assertFalse(items[qid]["submitted"])
            self.assertIsNone(items[qid]["is_correct"])

        # POST：题目条目里的 user_id 被忽略，记录仍绑定 request.user
        spoof_payload = {
            "user_id": self.other_normal.pk,
            "answers": [
                {
                    "question_id": self.q1.pk,
                    "user_id": self.other_normal.pk,
                    "answer": {"A": True},
                }
            ],
        }
        self._submit(self.normal, spoof_payload)
        rec = AnswerRecord.objects.get(
            paper=self.paper, question=self.q1, user=self.normal
        )
        self.assertTrue(rec.is_correct)
        other_rec = AnswerRecord.objects.get(
            paper=self.paper, question=self.q1, user=self.other_normal
        )
        self.assertEqual(other_rec.answer, {"B": True})
        self.assertFalse(other_rec.is_correct)

    def test_b11_foreign_question_rejected(self):
        outside = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}外部题",
            question_type=Question.SINGLE,
            answer={"A": True},
            difficulty=1,
            status="published",
            review_status="approved",
        )
        resp = self._submit(self.normal, {"answers": [
            {"question_id": outside.pk, "answer": {"A": True}}
        ]})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 0)
        self.assertEqual(len(resp.data["rejected"]), 1)
        self.assertEqual(resp.data["rejected"][0]["detail"], "题目不属于该试卷")
        outside.delete()

    def test_b12_invalid_answer_shape_rejected(self):
        resp = self._submit(self.normal, {"answers": [
            {"question_id": self.q1.pk, "answer": "A"}
        ]})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 0)
        self.assertEqual(len(resp.data["rejected"]), 1)
        self.assertEqual(resp.data["rejected"][0]["detail"], "答案格式错误")

    # ---------------- C. staff 用户 ----------------

    def test_c1_staff_29_59_still_locked(self):
        resp = self._answers(self.staff, self.unlock_at - timedelta(seconds=1))
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_LOCKED")
        self.assertFalse(has_exact_key(resp.data, "answer"))

    def test_c2_staff_30_00_unlocked(self):
        resp = self._answers(self.staff, self.unlock_at)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["code"], "ANSWER_UNLOCKED")

    def test_c3_staff_only_own_grading(self):
        self._submit(self.staff, self.correct_payload)
        self._submit(self.other_staff, {
            "answers": [{"question_id": self.q1.pk, "answer": {"B": True}}]
        })
        resp = self._answers(self.staff, self.unlock_at + timedelta(seconds=1))
        self.assertEqual(resp.status_code, 200)
        items = {item["question_id"]: item for item in resp.data["items"]}
        self.assertTrue(items[self.q1.pk]["is_correct"])
        self.assertEqual(items[self.q1.pk]["user_answer"], {"A": True})
        self.assertNotIn("B", str(resp.data["items"]))

    def test_c4_staff_cannot_bypass_time_lock(self):
        early = self.unlock_at - timedelta(minutes=5)
        resp = self._answers(self.staff, early)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_LOCKED")
        self.assertEqual(resp.data["remaining_seconds"], 300)

    # ---------------- D. 题库权限回归 ----------------

    def test_d1_normal_question_api_no_answer(self):
        self._login(self.normal)
        resp = self.client.get("/api/questions/")
        self.assertEqual(resp.status_code, 200)
        for item in resp.data:
            self.assertNotIn("answer", item)
            self.assertNotIn("explanation", item)
            self.assertNotIn("review_status", item)

    def test_d2_normal_cannot_create_question(self):
        self._login(self.normal)
        resp = self.client.post("/api/questions/", {
            "subject": self.subject.pk,
            "content": f"{PREFIX}越权新增",
            "question_type": Question.SINGLE,
            "answer": {"A": True},
            "difficulty": 1,
        }, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Question.objects.filter(content=f"{PREFIX}越权新增").exists())

    def test_d3_normal_cannot_patch_question(self):
        self._login(self.normal)
        resp = self.client.patch(
            f"/api/questions/{self.q1.pk}/", {"difficulty": 3}, format="json"
        )
        self.assertEqual(resp.status_code, 403)
        self.q1.refresh_from_db()
        self.assertEqual(self.q1.difficulty, 1)

    def test_d4_normal_cannot_delete_question(self):
        self._login(self.normal)
        resp = self.client.delete(f"/api/questions/{self.q1.pk}/")
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(Question.objects.filter(pk=self.q1.pk).exists())

    def test_d5_normal_cannot_review_question(self):
        self._login(self.normal)
        resp = self.client.post(
            f"/api/questions/{self.q1.pk}/review/",
            {"review_status": "rejected"},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)
        self.q1.refresh_from_db()
        self.assertEqual(self.q1.review_status, "approved")

    def test_d6_staff_can_manage_questions(self):
        self._login(self.staff)
        patch_resp = self.client.patch(
            f"/api/questions/{self.q1.pk}/", {"difficulty": 3}, format="json"
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.q1.refresh_from_db()
        self.assertEqual(self.q1.difficulty, 3)

        review_resp = self.client.post(
            f"/api/questions/{self.q1.pk}/review/",
            {"review_status": "needs_review"},
            format="json",
        )
        self.assertEqual(review_resp.status_code, 200)
        self.q1.refresh_from_db()
        self.assertEqual(self.q1.review_status, "needs_review")
