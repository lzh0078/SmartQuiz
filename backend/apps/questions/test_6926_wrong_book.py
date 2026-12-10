"""6.9.26 错题本 + 重练：数据层与沉淀服务测试。"""

from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .models import (
    AnswerRecord,
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)
from .paper_service import get_or_create_retest_paper
from .wrong_book_service import (
    aggregate_by_knowledge_point,
    list_wrong_questions,
    record_answer,
    recompute_correct_streak,
)

User = get_user_model()


class WrongBookDataTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="wb_user", password="pw12345")
        self.subject = Subject.objects.create(name="数学")
        self.question = Question.objects.create(
            subject=self.subject,
            content="求 f(x)=x² 的导数",
            question_type="fill",
            answer={"text": "2x"},
            explanation="幂函数求导",
            status="published",
            review_status="approved",
        )
        self.snapshot = build_question_snapshot(self.question)
        self.paper_seq = 0

    def _new_paper(self):
        self.paper_seq += 1
        return DailyPaper.objects.create(
            paper_date=date(2026, 12, 1) + timedelta(days=self.paper_seq),
            subject=self.subject,
            source=DailyPaper.SOURCE_DAILY,
        )

    def _submit(self, is_correct, answer=None):
        """模拟一次提交：先写 AnswerRecord，再走沉淀服务。"""
        paper = self._new_paper()
        user_answer = answer if answer is not None else {"text": "2x" if is_correct else "x"}
        AnswerRecord.objects.create(
            paper=paper,
            question=self.question,
            user=self.user,
            answer=user_answer,
            is_correct=is_correct,
        )
        return record_answer(
            self.user, self.question, is_correct, user_answer, self.snapshot
        )

    # --- 进入条件与重复计数 ---
    def test_01_wrong_answer_creates_entry(self):
        entry = self._submit(False, {"text": "x"})
        self.assertIsNotNone(entry)
        self.assertEqual(entry.wrong_count, 1)
        self.assertEqual(entry.correct_streak, 0)
        self.assertIsNone(entry.mastered_at)
        self.assertEqual(entry.snapshot["content"], "求 f(x)=x² 的导数")
        self.assertEqual(entry.last_wrong_answer, {"text": "x"})
        self.assertIsNotNone(entry.last_wrong_at)

    def test_02_repeated_wrong_increments_count_not_rows(self):
        self._submit(False)
        self._submit(False, {"text": "3x"})
        self.assertEqual(WrongQuestion.objects.filter(user=self.user).count(), 1)
        entry = WrongQuestion.objects.get(user=self.user)
        self.assertEqual(entry.wrong_count, 2)
        self.assertEqual(entry.last_wrong_answer, {"text": "3x"})

    def test_03_correct_answer_without_prior_wrong_does_not_create_entry(self):
        entry = self._submit(True)
        self.assertIsNone(entry)
        self.assertFalse(WrongQuestion.objects.filter(user=self.user).exists())

    # --- 约束 A：跨 paper 数连续答对 ---
    def test_04_streak_counts_across_papers_not_only_latest(self):
        self._submit(False)
        first = self._submit(True)
        self.assertEqual(first.correct_streak, 1)
        self.assertIsNone(first.mastered_at)
        second = self._submit(True)
        # 从最新往前数：True(True) -> True -> False(停) = 2
        self.assertEqual(second.correct_streak, 2)
        self.assertIsNotNone(second.mastered_at)

    def test_05_streak_stops_at_a_prior_wrong(self):
        self._submit(False)
        self._submit(True)
        self._submit(True)
        self._submit(False)  # 已掌握后再错
        again = self._submit(True)
        self.assertEqual(again.correct_streak, 1)
        self.assertIsNone(again.mastered_at)  # 未达阈值

    def test_06_mastered_threshold_constant(self):
        self.assertEqual(WrongQuestion.MASTERED_STREAK, 2)
        self._submit(False)
        first = self._submit(True)
        self.assertIsNone(first.mastered_at)
        second = self._submit(True)
        self.assertIsNotNone(second.mastered_at)

    def test_07_mastered_then_wrong_resets(self):
        self._submit(False)
        self._submit(True)
        mastered = self._submit(True)
        self.assertIsNotNone(mastered.mastered_at)
        reset = self._submit(False, {"text": "错"})
        self.assertIsNone(reset.mastered_at)
        self.assertEqual(reset.correct_streak, 0)
        self.assertEqual(reset.wrong_count, 2)
        self.assertTrue(
            list_wrong_questions(self.user).filter(pk=reset.pk).exists()
        )

    def test_08_recompute_streak_reads_all_answer_records(self):
        p1, p2, p3 = self._new_paper(), self._new_paper(), self._new_paper()
        AnswerRecord.objects.create(paper=p1, question=self.question, user=self.user,
                                    answer={}, is_correct=False)
        AnswerRecord.objects.create(paper=p2, question=self.question, user=self.user,
                                    answer={}, is_correct=True)
        AnswerRecord.objects.create(paper=p3, question=self.question, user=self.user,
                                    answer={}, is_correct=True)
        self.assertEqual(recompute_correct_streak(self.user, self.question), 2)

    def test_09_wrong_after_master_clears_via_fresh_wrong_record(self):
        """跨 4 卷：错、对、对、错 -> streak=0，mastered_at 清空。"""
        self._submit(False)
        self._submit(True)
        self._submit(True)
        last = self._submit(False)
        self.assertEqual(recompute_correct_streak(self.user, self.question), 0)
        self.assertIsNone(last.mastered_at)


class WrongBookAggregationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="agg_user", password="pw12345")
        self.subject = Subject.objects.create(name="数学")
        self.kp1 = self.subject.knowledge_points.create(name="导数")
        self.kp2 = self.subject.knowledge_points.create(name="积分")
        self.q1 = Question.objects.create(
            subject=self.subject, content="导数题", question_type="fill",
            answer={"text": "a"}, status="published", review_status="approved",
        )
        self.q1.knowledge_points.add(self.kp1)
        self.q2 = Question.objects.create(
            subject=self.subject, content="积分题", question_type="fill",
            answer={"text": "b"}, status="published", review_status="approved",
        )
        self.q2.knowledge_points.add(self.kp1, self.kp2)
        self.q3 = Question.objects.create(
            subject=self.subject, content="无知识点题", question_type="fill",
            answer={"text": "c"}, status="published", review_status="approved",
        )

    def _add_wrong(self, question, mastered=False):
        entry = WrongQuestion.objects.create(
            user=self.user, question=question, wrong_count=1,
            last_wrong_at=timezone.now(),
            mastered_at=timezone.now() if mastered else None,
            snapshot=build_question_snapshot(question),
        )
        return entry

    def test_10_aggregate_counts_per_knowledge_point(self):
        self._add_wrong(self.q1)
        self._add_wrong(self.q2, mastered=True)
        self._add_wrong(self.q3)
        groups = {g["knowledge_point_id"]: g for g in aggregate_by_knowledge_point(self.user)}
        self.assertEqual(groups[self.kp1.pk]["total"], 2)
        self.assertEqual(groups[self.kp1.pk]["unmastered"], 1)
        self.assertEqual(groups[self.kp1.pk]["mastered"], 1)
        self.assertEqual(groups[self.kp2.pk]["total"], 1)
        self.assertIn(None, groups)  # 未分类分组
        self.assertEqual(groups[None]["total"], 1)

    def test_11_list_filters_mastered_and_knowledge_point(self):
        self._add_wrong(self.q1)
        self._add_wrong(self.q2, mastered=True)
        active = list_wrong_questions(self.user)
        self.assertEqual(active.count(), 1)
        self.assertEqual(active.first().question_id, self.q1.pk)
        by_kp = list_wrong_questions(self.user, knowledge_point_id=self.kp2.pk)
        self.assertEqual(by_kp.count(), 0)  # kp2 的题已掌握
        all_entries = list_wrong_questions(self.user, include_mastered=True)
        self.assertEqual(all_entries.count(), 2)


class RetestPaperTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="retest_user", password="pw12345")
        self.subject = Subject.objects.create(name="数学")
        self.kp1 = self.subject.knowledge_points.create(name="导数")
        self.kp2 = self.subject.knowledge_points.create(name="积分")
        self.questions = []
        for i in range(12):
            q = Question.objects.create(
                subject=self.subject,
                content=f"题{i}",
                question_type="single",
                answer={"A": True},
                status="published",
                review_status="approved",
            )
            q.knowledge_points.add(self.kp1 if i % 2 == 0 else self.kp2)
            self.questions.append(q)
        self.today = timezone.localdate()

    def _mark_wrong(self, questions):
        for q in questions:
            WrongQuestion.objects.create(
                user=self.user, question=q, wrong_count=1,
                last_wrong_at=timezone.now(),
                snapshot=build_question_snapshot(q),
            )

    def test_12_retest_draws_from_wrong_pool_only(self):
        self._mark_wrong(self.questions[:5])
        paper, created = get_or_create_retest_paper(self.user)
        self.assertTrue(created)
        self.assertEqual(paper.source, DailyPaper.SOURCE_RETEST)
        self.assertEqual(paper.owner_id, self.user.pk)
        self.assertEqual(paper.question_count, 5)
        pool_ids = {q.pk for q in self.questions[:5]}
        self.assertTrue(
            {i.question_id for i in paper.items.all()}.issubset(pool_ids)
        )

    def test_13_retest_ignores_30_day_dedup(self):
        # 把这 5 道错题近 30 天在历史卷里用掉：日常卷会去重，重练卷不去重
        hist = DailyPaper.objects.create(
            paper_date=self.today - timedelta(days=3),
            subject=self.subject, source=DailyPaper.SOURCE_DAILY,
        )
        for idx, q in enumerate(self.questions[:5]):
            PaperQuestion.objects.create(
                paper=hist, question=q, order=idx,
                snapshot=build_question_snapshot(q),
            )
        self._mark_wrong(self.questions[:5])
        paper, created = get_or_create_retest_paper(self.user)
        self.assertTrue(created)
        self.assertEqual(paper.question_count, 5)
        self.assertEqual(set(i.question_id for i in paper.items.all()),
                         {q.pk for q in self.questions[:5]})

    def test_14_retest_idempotent_reuses_unsubmitted_same_day(self):
        self._mark_wrong(self.questions[:6])
        p1, c1 = get_or_create_retest_paper(self.user)
        p2, c2 = get_or_create_retest_paper(self.user)
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(p1.pk, p2.pk)
        self.assertEqual(
            DailyPaper.objects.filter(source=DailyPaper.SOURCE_RETEST, owner=self.user).count(), 1
        )

    def test_15_retest_new_paper_after_submitted(self):
        self._mark_wrong(self.questions[:6])
        p1, _ = get_or_create_retest_paper(self.user)
        AnswerRecord.objects.create(
            paper=p1, question=self.questions[0], user=self.user,
            answer={"A": True}, is_correct=True,
        )
        p2, c2 = get_or_create_retest_paper(self.user)
        self.assertTrue(c2)
        self.assertNotEqual(p1.pk, p2.pk)

    def test_16_retest_lock_window_matches_daily(self):
        self._mark_wrong(self.questions[:3])
        paper, _ = get_or_create_retest_paper(self.user)
        self.assertIsNotNone(paper.answer_unlock_at)
        self.assertEqual(
            paper.answer_unlock_at,
            paper.generated_at + timedelta(minutes=30),
        )

    def test_17_retest_knowledge_point_filter(self):
        self._mark_wrong(self.questions[:8])
        paper, created = get_or_create_retest_paper(
            self.user, knowledge_point_id=self.kp2.pk
        )
        self.assertTrue(created)
        ids = {i.question_id for i in paper.items.all()}
        kp2_ids = {q.pk for q in self.questions if q.pk in ids
                   and q.knowledge_points.filter(pk=self.kp2.pk).exists()}
        self.assertEqual(ids, kp2_ids)
        self.assertEqual(paper.selection_report["knowledge_point_id"], self.kp2.pk)

    def test_18_retest_default_limit_ten(self):
        self._mark_wrong(self.questions)
        paper, _ = get_or_create_retest_paper(self.user)
        self.assertEqual(paper.question_count, 10)

    def test_19_retest_no_mastered_questions(self):
        q = self.questions[0]
        WrongQuestion.objects.create(
            user=self.user, question=q, wrong_count=1,
            last_wrong_at=timezone.now(),
            mastered_at=timezone.now(),
            snapshot=build_question_snapshot(q),
        )
        with self.assertRaises(Exception) as ctx:
            get_or_create_retest_paper(self.user)
        self.assertEqual(getattr(ctx.exception, "code", None), "NO_WRONG_QUESTIONS")
