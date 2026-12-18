"""6.9.37 错题本唯一数口径专项测试（Django 测试库，不碰正式库）。"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import KnowledgePoint, Question, Subject, WrongQuestion, build_question_snapshot

User = get_user_model()
PREFIX = "__TEST_6937_"
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"


class WrongBookStats6937Tests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username=f"{PREFIX}a", password="TestPass123!"
        )
        self.other = User.objects.create_user(
            username=f"{PREFIX}b", password="TestPass123!"
        )
        self.subject = Subject.objects.create(name=f"{PREFIX}数学")
        self.kp1 = KnowledgePoint.objects.create(
            name=f"{PREFIX}知识点1", subject=self.subject
        )
        self.kp2 = KnowledgePoint.objects.create(
            name=f"{PREFIX}知识点2", subject=self.subject
        )
        self.q_multi = self._question("挂两个知识点的题", self.kp1, self.kp2)
        self.q_single = self._question("挂一个知识点的题", self.kp1)
        self.q_none = self._question("无知识点题")
        now = timezone.now()
        # 3 条唯一错题；按知识点计数会变成 2+1+1=4
        self._wrong(self.user, self.q_multi, now, mastered=False)
        self._wrong(self.user, self.q_single, now, mastered=True)
        self._wrong(self.user, self.q_none, now, mastered=False)

    def _question(self, suffix, *points):
        q = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}{suffix}",
            question_type=Question.FILL,
            answer={"text": "x"},
            status="published",
            review_status="approved",
        )
        if points:
            q.knowledge_points.add(*points)
        return q

    def _wrong(self, user, question, at, mastered=False):
        return WrongQuestion.objects.create(
            user=user,
            question=question,
            wrong_count=1,
            last_wrong_at=at,
            mastered_at=at if mastered else None,
            snapshot=build_question_snapshot(question),
        )

    def _summary(self, user=None):
        if user:
            self.client.force_login(user, backend=AUTH_BACKEND)
        return self.client.get("/api/wrong-book/summary/")

    def test_01_summary_uses_unique_question_counts(self):
        resp = self._summary(self.user)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["total"], 3)
        self.assertEqual(resp.data["unmastered_total"], 2)
        self.assertEqual(resp.data["mastered_total"], 1)
        self.assertEqual(
            resp.data["unmastered_total"] + resp.data["mastered_total"],
            resp.data["total"],
        )

    def test_02_group_counts_stay_per_knowledge_point(self):
        groups = {g["knowledge_point_id"]: g for g in self._summary(self.user).data["groups"]}
        self.assertEqual(groups[self.kp1.pk]["total"], 2)
        self.assertEqual(groups[self.kp1.pk]["unmastered"], 1)
        self.assertEqual(groups[self.kp1.pk]["mastered"], 1)
        self.assertEqual(groups[self.kp2.pk]["total"], 1)
        self.assertEqual(groups[None]["total"], 1)
        self.assertIsNotNone(groups[self.kp1.pk]["last_wrong_at"])

    def test_03_summary_total_matches_items_count(self):
        summary = self._summary(self.user).data
        items = self.client.get("/api/wrong-book/items/", {"include_mastered": "1"})
        self.assertEqual(items.status_code, 200)
        self.assertEqual(items.data["count"], 3)
        self.assertEqual(items.data["count"], summary["total"])

    def test_04_summary_isolated_per_user(self):
        resp = self._summary(self.other)
        self.assertEqual(resp.data["total"], 0)
        self.assertEqual(resp.data["unmastered_total"], 0)
        self.assertEqual(resp.data["mastered_total"], 0)
        self.assertEqual(resp.data["groups"], [])

    def test_05_mastered_split_is_unique_even_when_multiple_points(self):
        # 再沉淀一条「已掌握 + 挂两个知识点」的题：旧实现的分组求和会重复计数
        q_mastered_multi = self._question("已掌握双知识点题", self.kp1, self.kp2)
        self._wrong(self.user, q_mastered_multi, timezone.now(), mastered=True)
        resp = self._summary(self.user)
        self.assertEqual(resp.data["total"], 4)
        self.assertEqual(resp.data["mastered_total"], 2)
        self.assertEqual(resp.data["unmastered_total"], 2)
