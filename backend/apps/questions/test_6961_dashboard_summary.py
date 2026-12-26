"""6.9.61 首页汇总（GET /api/dashboard/summary/）测试。

覆盖：
  - 匿名 401；
  - counts 与题库/学科总数一致；空数据基线（mine 全 0、today 无卷不可出卷）；
  - mine：最近 30 份窗口边界、仅已解锁卷、未解锁/无解锁时间不计、练习卷排除、
    仅本人记录、可见性（他人重练卷不进入普通用户窗口，管理员可见）；
  - today：有卷学科数、默认卷取 Subject.id 最小、question_count 与 unlock_at、
    仅他人重练卷时普通用户视为未出卷、只有历史无学科综合卷的兜底、
    无卷时 can_generate 随题库是否满足判定；
  - 刷新语义：新增作答后再次请求立即反映；
  - 返回 code 与字段结构。
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import AnswerRecord, DailyPaper, Question, Subject

User = get_user_model()


class DashboardSummaryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="dash_user", password="pw12345")
        self.other = User.objects.create_user(username="dash_other", password="pw12345")
        self.admin = User.objects.create_user(
            username="dash_admin", password="pw12345", is_staff=True
        )
        self.subject_a = Subject.objects.create(name="学科A")
        self.subject_b = Subject.objects.create(name="学科B")
        self.client = APIClient()
        self.today = timezone.localdate()

    # ---------- 构造辅助 ----------

    def _questions(self, subject, spec):
        """按 (difficulty, 数量) 批量建 approved+published 题（content 唯一）。"""
        created = []
        for difficulty, count in spec:
            for index in range(count):
                created.append(
                    Question.objects.create(
                        subject=subject,
                        content="题-%s-%s-%s-%s"
                        % (subject.pk, difficulty, index, len(created)),
                        question_type="fill",
                        answer={"text": "1"},
                        explanation="解析",
                        difficulty=difficulty,
                        status="published",
                        review_status="approved",
                    )
                )
        return created

    def _question(self, subject=None, content="题干"):
        return Question.objects.create(
            subject=subject or self.subject_a,
            content=content,
            question_type="fill",
            answer={"text": "1"},
            explanation="解析",
            status="published",
            review_status="approved",
        )

    def _daily(self, day_offset, subject=None, **kwargs):
        return DailyPaper.objects.create(
            paper_date=self.today + timedelta(days=day_offset),
            subject=subject,
            source=DailyPaper.SOURCE_DAILY,
            **kwargs,
        )

    def _retest(self, owner, day_offset=0, subject=None, **kwargs):
        return DailyPaper.objects.create(
            paper_date=self.today + timedelta(days=day_offset),
            subject=subject,
            source=DailyPaper.SOURCE_RETEST,
            owner=owner,
            **kwargs,
        )

    def _practice(self, owner, day_offset=0, subject=None, **kwargs):
        return DailyPaper.objects.create(
            paper_date=self.today + timedelta(days=day_offset),
            subject=subject,
            source=DailyPaper.SOURCE_PRACTICE,
            owner=owner,
            **kwargs,
        )

    def _record(self, user, paper, is_correct, question=None, suffix=""):
        question = question or self._question(content="记录题-%s-%s" % (paper.pk, suffix))
        return AnswerRecord.objects.create(
            user=user,
            question=question,
            paper=paper,
            answer={"text": "x"},
            is_correct=is_correct,
        )

    def _get(self, user=None):
        if user is not None:
            self.client.force_authenticate(user=user)
        else:
            self.client.force_authenticate(user=None)
        return self.client.get("/api/dashboard/summary/")

    # ---------- 权限与基线 ----------

    def test_anonymous_401(self):
        resp = self._get(None)
        self.assertEqual(resp.status_code, 401)

    def test_empty_baseline_and_counts(self):
        self._question(self.subject_a, "基线题 1")
        self._question(self.subject_b, "基线题 2")
        resp = self._get(self.user)
        self.assertEqual(resp.status_code, 200)
        data = resp.data
        self.assertEqual(data["code"], "DASHBOARD_SUMMARY_OK")
        self.assertIn("generated_at", data)
        self.assertEqual(data["counts"], {"questions": 2, "subjects": 2})
        self.assertEqual(
            data["mine"],
            {"papers_considered": 0, "readable": 0, "answered": 0, "correct": 0},
        )
        today = data["today"]
        self.assertFalse(today["has_paper"])
        self.assertFalse(today["can_generate"])
        self.assertEqual(today["subject_count"], 0)
        self.assertIsNone(today["paper_id"])
        self.assertIsNone(today["question_count"])
        self.assertIsNone(today["answer_unlock_at"])

    # ---------- mine：窗口 / 解锁 / 用户隔离 ----------

    def test_mine_window_and_unlock_gate(self):
        now = timezone.now()
        past = now - timedelta(hours=1)
        future = now + timedelta(hours=1)
        # 31 份历史日常卷（-1 .. -31 天），窗口取最近 30 份（-1 .. -30 天）
        papers = {}
        for offset in range(1, 32):
            papers[offset] = self._daily(
                -offset,
                subject=self.subject_a,
                answer_unlock_at=past if offset != 2 else future,
            )
        papers[3].answer_unlock_at = None  # 无解锁时间：视为不可读
        papers[3].save(update_fields=["answer_unlock_at"])

        # -1 天（窗口内，已解锁）：本人 2 条（1 对 1 错），他人 1 条不计
        self._record(self.user, papers[1], True, suffix="a")
        self._record(self.user, papers[1], False, suffix="b")
        self._record(self.other, papers[1], False, suffix="c")
        # -2 天（窗口内，未解锁）：本人 1 条不计
        self._record(self.user, papers[2], True, suffix="a")
        # -3 天（窗口内，无解锁时间）：本人 1 条不计
        self._record(self.user, papers[3], True, suffix="a")
        # -30 天（窗口边界，已解锁）：本人 1 条正确，计入
        self._record(self.user, papers[30], True, suffix="a")
        # -31 天（窗口外，已解锁）：本人 5 条，不计
        for i in range(5):
            self._record(self.user, papers[31], True, suffix=str(i))

        data = self._get(self.user).data
        # readable：窗口内 30 份中除 -2（未解锁）与 -3（无解锁时间）外均已解锁
        self.assertEqual(
            data["mine"],
            {"papers_considered": 30, "readable": 28, "answered": 3, "correct": 2},
        )

    def test_mine_excludes_practice_and_respects_visibility(self):
        now = timezone.now()
        past = now - timedelta(hours=1)
        daily = self._daily(-1, subject=self.subject_a, answer_unlock_at=past)
        own_retest = self._retest(
            self.user, day_offset=0, subject=self.subject_a, answer_unlock_at=past
        )
        other_retest = self._retest(
            self.other, day_offset=0, subject=self.subject_b, answer_unlock_at=past
        )
        practice = self._practice(
            self.user, day_offset=0, subject=self.subject_b, answer_unlock_at=past
        )
        self._record(self.user, daily, True, suffix="1")
        self._record(self.user, own_retest, True, suffix="2")
        self._record(self.user, practice, False, suffix="3")
        self._record(self.other, other_retest, True, suffix="4")

        mine = self._get(self.user).data["mine"]
        # 普通用户：日常卷 + 本人重练卷；练习卷排除；他人重练卷不可见
        self.assertEqual(
            mine, {"papers_considered": 2, "readable": 2, "answered": 2, "correct": 2}
        )

        # 管理员可见全部 3 份非练习卷（日常 + 本人重练 + 他人重练），但只统计自己的作答
        admin_mine = self._get(self.admin).data["mine"]
        self.assertEqual(
            admin_mine,
            {"papers_considered": 3, "readable": 3, "answered": 0, "correct": 0},
        )

    def test_refresh_reflects_new_answers(self):
        past = timezone.now() - timedelta(hours=1)
        paper = self._daily(0, subject=self.subject_a, answer_unlock_at=past)
        self.assertEqual(self._get(self.user).data["mine"]["answered"], 0)
        self._record(self.user, paper, True, suffix="1")
        self._record(self.user, paper, False, suffix="2")
        mine = self._get(self.user).data["mine"]
        self.assertEqual(mine["answered"], 2)
        self.assertEqual(mine["correct"], 1)

    # ---------- today：有卷 / 无卷 / 可见性 / 兜底 ----------

    def test_today_with_subject_papers(self):
        unlock = timezone.now() + timedelta(minutes=30)
        paper_a = self._daily(
            0, subject=self.subject_a, answer_unlock_at=unlock, question_count=30
        )
        paper_b = self._daily(
            0, subject=self.subject_b, answer_unlock_at=unlock, question_count=19
        )
        today = self._get(self.user).data["today"]
        self.assertTrue(today["has_paper"])
        self.assertEqual(today["subject_count"], 2)
        # 默认卷 = Subject.id 最小的学科卷
        self.assertEqual(today["paper_id"], paper_a.pk)
        self.assertNotEqual(today["paper_id"], paper_b.pk)
        self.assertEqual(today["question_count"], 30)
        self.assertIsNotNone(today["answer_unlock_at"])

    def test_today_without_paper_can_generate_follows_pool(self):
        self._questions(self.subject_a, [(1, 8), (2, 12), (3, 6)])
        data = self._get(self.user).data["today"]
        self.assertFalse(data["has_paper"])
        self.assertTrue(data["can_generate"])
        self.assertEqual(data["subject_count"], 0)
        self.assertIsNone(data["paper_id"])

        # 清空题库后不可出卷
        Question.objects.all().delete()
        data = self._get(self.user).data["today"]
        self.assertFalse(data["has_paper"])
        self.assertFalse(data["can_generate"])

    def test_today_only_other_retest_invisible_for_normal_user(self):
        past = timezone.now() - timedelta(hours=1)
        retest = self._retest(
            self.other, day_offset=0, subject=self.subject_a,
            answer_unlock_at=past, question_count=5,
        )
        normal = self._get(self.user).data["today"]
        self.assertFalse(normal["has_paper"])
        self.assertEqual(normal["subject_count"], 0)
        self.assertIsNone(normal["paper_id"])

        admin = self._get(self.admin).data["today"]
        self.assertTrue(admin["has_paper"])
        self.assertEqual(admin["subject_count"], 1)
        self.assertEqual(admin["paper_id"], retest.pk)
        self.assertEqual(admin["question_count"], 5)

    def test_today_legacy_subjectless_paper_fallback(self):
        unlock = timezone.now() + timedelta(minutes=10)
        legacy = self._daily(
            0, subject=None, answer_unlock_at=unlock, question_count=20
        )
        today = self._get(self.user).data["today"]
        self.assertTrue(today["has_paper"])
        self.assertEqual(today["subject_count"], 0)
        self.assertEqual(today["paper_id"], legacy.pk)
        self.assertEqual(today["question_count"], 20)
        self.assertIsNotNone(today["answer_unlock_at"])

    def test_question_count_and_unlock_serialization(self):
        unlock = timezone.now() + timedelta(minutes=30)
        self._daily(
            0, subject=self.subject_a, answer_unlock_at=unlock, question_count=30
        )
        resp = self._get(self.user)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsInstance(body["today"]["answer_unlock_at"], str)
        self.assertEqual(body["today"]["question_count"], 30)
        self.assertIsInstance(body["generated_at"], str)
