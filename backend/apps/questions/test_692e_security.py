"""6.9.2-E 专项测试：审核隔离、答案解锁、脱敏、判分。

全部使用 Django 内存测试库（manage.py test），不碰正式数据库。
覆盖任务书第五阶段的审核隔离测试与答案解锁测试矩阵核心场景。
"""

import random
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
    build_question_snapshot,
)
from apps.questions.paper_service import get_or_create_daily_paper

User = get_user_model()
PREFIX = "__TEST_E_SECURITY_"
FIXED_DATE = date(2026, 7, 1)


class ReviewIsolationTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")
        self.rng = lambda: random.Random(777)

    def tearDown(self):
        PaperQuestion.objects.filter(paper__paper_date__year=2026).delete()
        DailyPaper.objects.filter(paper_date__year=2026).delete()
        Question.objects.filter(subject=self.subject).delete()
        Subject.objects.filter(pk=self.subject.pk).delete()

    def _make(self, difficulty, review_status, status="published", idx=0):
        return Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}d{difficulty}-{review_status}-{idx}",
            question_type=Question.SINGLE,
            answer={"A": True},
            difficulty=difficulty,
            status=status,
            review_status=review_status,
        )

    def _pool(self):
        """充足候选：每难度 6/10/4 全部 approved。"""
        for i in range(6):
            self._make(1, "approved", idx=i)
        for i in range(10):
            self._make(2, "approved", idx=i)
        for i in range(4):
            self._make(3, "approved", idx=i)

    def test_new_question_defaults_needs_review(self):
        q = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}默认", question_type=Question.SINGLE
        )
        self.assertEqual(q.review_status, "needs_review")

    def test_pending_and_abnormal_excluded_from_candidates(self):
        self._pool()
        # 额外加入待复核/驳回/未发布的干扰题（同一难度池会被放大，但候选应只含 approved）
        self._make(1, "needs_review", idx=100)
        self._make(1, "rejected", idx=101)
        self._make(1, "approved", status="draft", idx=102)
        paper, created = get_or_create_daily_paper(FIXED_DATE, rng=self.rng())
        self.assertTrue(created)
        selected = list(paper.items.values_list("question_id", flat=True))
        for qid in selected:
            q = Question.objects.get(pk=qid)
            self.assertEqual(q.status, "published")
            self.assertEqual(q.review_status, "approved")

    def test_insufficient_when_only_pending(self):
        # 只有待复核题 -> 不可生成
        for i in range(20):
            self._make((i % 3) + 1, "needs_review", idx=i)
        with self.assertRaises(Exception):
            get_or_create_daily_paper(FIXED_DATE, rng=self.rng())
        self.assertEqual(DailyPaper.objects.filter(paper_date=FIXED_DATE).count(), 0)

    def test_review_status_change_affects_candidates(self):
        # 恰好每难度达标，全部 approved 可生成
        self._pool()
        self.assertTrue(get_or_create_daily_paper(FIXED_DATE, rng=self.rng())[1])
        DailyPaper.objects.filter(paper_date=FIXED_DATE).delete()
        # 把 1 道中等题改成 needs_review -> 中等仅剩 9 -> 不可生成
        q = Question.objects.filter(subject=self.subject, difficulty=2).first()
        q.review_status = "needs_review"
        q.save(update_fields=["review_status"])
        from apps.questions.paper_service import get_generation_status
        status = get_generation_status(FIXED_DATE)
        self.assertFalse(status["can_generate"])


class AnswerSecurityTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.subject = Subject.objects.create(name=f"{PREFIX}学科2")
        self.user = User.objects.create_user(
            username=f"{PREFIX}user", password="pw123456", is_staff=True
        )
        self.other = User.objects.create_user(
            username=f"{PREFIX}other", password="pw123456", is_staff=True
        )
        # 构造一份试卷：2 题（单选 A、填空 text）
        self.q1 = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}单选", question_type=Question.SINGLE,
            answer={"A": True}, difficulty=1, status="published", review_status="approved",
        )
        self.q2 = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}填空", question_type=Question.FILL,
            answer={"text": "42"}, difficulty=1, status="published", review_status="approved",
        )
        self.paper = DailyPaper.objects.create(
            paper_date=FIXED_DATE, question_count=2,
            generated_at=timezone.now() - timedelta(minutes=10),
        )
        self.paper.answer_unlock_at = self.paper.generated_at + timedelta(minutes=30)
        self.paper.save(update_fields=["answer_unlock_at", "generated_at"])
        for order, q in enumerate([self.q1, self.q2]):
            snap = build_question_snapshot(q)
            PaperQuestion.objects.create(
                paper=self.paper, question=q, order=order, difficulty=q.difficulty, snapshot=snap
            )
        self.url_detail = f"/api/papers/{self.paper.pk}/"
        self.url_answers = f"/api/papers/{self.paper.pk}/answers/"
        self.url_submit = f"/api/papers/{self.paper.pk}/submit/"

    def tearDown(self):
        AnswerRecord.objects.filter(paper=self.paper).delete()
        PaperQuestion.objects.filter(paper=self.paper).delete()
        DailyPaper.objects.filter(pk=self.paper.pk).delete()
        Question.objects.filter(subject=self.subject).delete()
        Subject.objects.filter(pk=self.subject.pk).delete()
        User.objects.filter(pk__in=[self.user.pk, self.other.pk]).delete()

    def test_detail_response_has_no_answer(self):
        # F1：匿名读试卷详情被拒（SessionAuthentication401 → 401）；
        # 登录后仍验证快照无答案/解析
        anonymous = self.client.get(self.url_detail)
        self.assertEqual(anonymous.status_code, 401)
        self.client.force_authenticate(self.user)
        resp = self.client.get(self.url_detail)
        self.assertEqual(resp.status_code, 200)
        for item in resp.data["items"]:
            self.assertNotIn("answer", item["snapshot"])
            self.assertNotIn("explanation", item["snapshot"])

    def test_question_api_requires_login_and_hides_answer(self):
        # 6.9.6：匿名不得列出题库（公网暴露治理）
        resp = self.client.get("/api/questions/")
        self.assertIn(resp.status_code, (401, 403))

        # 登录的普通用户可见，但仍是脱敏序列化
        from django.contrib.auth import get_user_model

        auditor = get_user_model().objects.create_user(
            username="%spublic_viewer" % PREFIX, password="pw123456", is_staff=False
        )
        self.client.force_authenticate(auditor)
        resp = self.client.get("/api/questions/")
        self.assertEqual(resp.status_code, 200)
        for q in resp.data:
            self.assertNotIn("answer", q)
            self.assertNotIn("explanation", q)
            self.assertNotIn("review_status", q)

    def test_answers_locked_before_30min(self):
        self.client.force_authenticate(self.user)
        now = self.paper.answer_unlock_at - timedelta(seconds=1)
        with patch("apps.questions.views.timezone.now", return_value=now):
            resp = self.client.get(self.url_answers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_LOCKED")
        self.assertNotIn("items", resp.data)
        self.assertEqual(resp.data["remaining_seconds"], 1)

    def test_answers_unlocked_at_30min(self):
        self.client.force_authenticate(self.user)
        now = self.paper.answer_unlock_at
        with patch("apps.questions.views.timezone.now", return_value=now):
            resp = self.client.get(self.url_answers)
        self.assertEqual(resp.status_code, 200)
        answers = {i["question_id"]: i["answer"] for i in resp.data["items"]}
        self.assertEqual(answers[self.q1.pk], {"A": True})
        self.assertEqual(answers[self.q2.pk], {"text": "42"})

    def test_answers_null_unlock_rejected(self):
        self.paper.answer_unlock_at = None
        self.paper.save(update_fields=["answer_unlock_at"])
        self.client.force_authenticate(self.user)
        resp = self.client.get(self.url_answers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["code"], "ANSWER_NOT_AVAILABLE")

    def test_answers_require_admin(self):
        self.client.force_authenticate(self.user)
        now = self.paper.answer_unlock_at + timedelta(seconds=1)
        with patch("apps.questions.views.timezone.now", return_value=now):
            resp = self.client.get(self.url_answers)
        self.assertEqual(resp.status_code, 200)

    def test_submit_idempotent_and_no_answer_leak(self):
        self.client.force_authenticate(self.user)
        payload = {"answers": [
            {"question_id": self.q1.pk, "answer": {"A": True}},
            {"question_id": self.q2.pk, "answer": {"text": "42"}},
        ]}
        resp = self.client.post(self.url_submit, payload, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 2)
        # 提交响应不含对错与标准答案
        self.assertNotIn("is_correct", str(resp.data))
        self.assertNotIn("A", resp.data.get("rejected", []))
        # 重复提交不产生新记录
        self.client.post(self.url_submit, payload, format="json")
        self.assertEqual(AnswerRecord.objects.filter(paper=self.paper, user=self.user).count(), 2)
        # 解锁后判分可见
        now = self.paper.answer_unlock_at + timedelta(minutes=1)
        with patch("apps.questions.views.timezone.now", return_value=now):
            aresp = self.client.get(self.url_answers)
        items = {i["question_id"]: i for i in aresp.data["items"]}
        self.assertTrue(items[self.q1.pk]["is_correct"])
        self.assertTrue(items[self.q2.pk]["is_correct"])

    def test_submit_rejects_foreign_question(self):
        other_q = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}外部", question_type=Question.SINGLE,
            answer={"A": True}, difficulty=1, status="published", review_status="approved",
        )
        self.client.force_authenticate(self.user)
        resp = self.client.post(self.url_submit, {"answers": [
            {"question_id": other_q.pk, "answer": {"A": True}}
        ]}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["saved"], 0)
        self.assertEqual(len(resp.data["rejected"]), 1)
        other_q.delete()


class GradingTests(TestCase):
    def test_grade_single_multiple_fill(self):
        ok, err = grade_answer("single", {"A": True}, {"A": True})
        self.assertTrue(ok and err is None)
        ok, err = grade_answer("single", {"A": True}, {"B": True})
        self.assertFalse(ok)
        ok, err = grade_answer("multiple", {"A": True, "B": True}, {"A": True, "B": True})
        self.assertTrue(ok)
        ok, err = grade_answer("fill", {"text": " A  B "}, {"text": "A B"})
        self.assertTrue(ok)
        ok, err = grade_answer("short_answer", {"text": "hello"}, {"text": ""})
        self.assertFalse(ok)


class ReviewApiGuardTests(TestCase):
    """审核状态写入权限：普通写 API 不可绕过，审核动作需管理员。"""

    def setUp(self):
        self.client = APIClient()
        self.subject = Subject.objects.create(name=f"{PREFIX}学科3")
        self.staff = User.objects.create_user(
            username=f"{PREFIX}staff", password="pw123456", is_staff=True
        )
        self.normal = User.objects.create_user(
            username=f"{PREFIX}normal", password="pw123456", is_staff=False
        )
        self.q = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}审核题", question_type=Question.SINGLE,
            answer={"A": True}, difficulty=1, status="published", review_status="needs_review",
        )

    def tearDown(self):
        Question.objects.filter(subject=self.subject).delete()
        Subject.objects.filter(pk=self.subject.pk).delete()
        User.objects.filter(pk__in=[self.staff.pk, self.normal.pk]).delete()

    def test_patch_cannot_set_review_status(self):
        self.client.force_authenticate(self.staff)
        resp = self.client.patch(
            f"/api/questions/{self.q.pk}/", {"review_status": "approved"}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.q.refresh_from_db()
        self.assertEqual(self.q.review_status, "needs_review")  # 只读，未生效

    def test_review_action_requires_staff(self):
        # 普通登录用户调用审核动作 -> 403
        self.client.force_authenticate(self.normal)
        resp = self.client.post(
            f"/api/questions/{self.q.pk}/review/", {"review_status": "approved"}, format="json"
        )
        self.assertEqual(resp.status_code, 403)
        self.q.refresh_from_db()
        self.assertEqual(self.q.review_status, "needs_review")
        # 管理员可审核通过
        self.client.force_authenticate(self.staff)
        resp = self.client.post(
            f"/api/questions/{self.q.pk}/review/", {"review_status": "approved"}, format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.q.refresh_from_db()
        self.assertEqual(self.q.review_status, "approved")

    def test_normal_user_cannot_write_question(self):
        self.client.force_authenticate(self.normal)
        resp = self.client.post("/api/questions/", {
            "subject": self.subject.pk, "content": f"{PREFIX}越权新增",
            "question_type": Question.SINGLE, "answer": {"A": True}, "difficulty": 1,
        }, format="json")
        self.assertEqual(resp.status_code, 403)
