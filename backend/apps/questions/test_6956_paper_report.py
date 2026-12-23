"""6.9.56 试卷反馈报告（GET /api/papers/<pk>/report/）测试。

覆盖：
  - 匿名 401；用户隔离与归属（他人重练卷 404，日常卷共享）；
  - 未解锁/未设置解锁时间：只返回完成情况，result/tutoring 为 null，不泄露答案/解析/对错；
  - 已解锁：已答/未答/正确/错误/正确率、逐题结果与答案解析、未答题号列表；
  - 需要补习知识点：仅统计答错题、按答错数降序、未分类归组、快照知识点优先；
  - 重复提交（修改作答）后报告同步更新。
"""

from datetime import timedelta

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
    build_question_snapshot,
)

User = get_user_model()


class PaperReportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="report_user", password="pw12345")
        self.other = User.objects.create_user(username="report_other", password="pw12345")
        self.subject = Subject.objects.create(name="数学")
        self.kp_limit = self.subject.knowledge_points.create(name="极限与连续")
        self.kp_integral = self.subject.knowledge_points.create(name="定积分")
        self.client = APIClient()

    # ---------- 辅助 ----------

    def _question(self, *, content="题干", kp=None, question_type="single", answer=None):
        question = Question.objects.create(
            subject=self.subject,
            content=content,
            question_type=question_type,
            answer=answer if answer is not None else {"A": True},
            explanation=f"{content}-解析",
            difficulty=2,
            status="published",
            review_status="approved",
        )
        if kp is not None:
            question.knowledge_points.add(kp)
        return question

    def _paper(self, questions, *, unlocked=True, source=DailyPaper.SOURCE_DAILY,
               owner=None, unlock_at=None):
        if source == DailyPaper.SOURCE_DAILY:
            paper, _ = DailyPaper.objects.get_or_create(
                paper_date=timezone.localdate(),
                subject=self.subject,
                source=DailyPaper.SOURCE_DAILY,
                defaults={"question_count": len(questions)},
            )
            paper.question_count = len(questions)
        else:
            paper = DailyPaper.objects.create(
                paper_date=timezone.localdate(),
                subject=self.subject,
                source=source,
                owner=owner or self.user,
                question_count=len(questions),
            )
        if unlock_at is not None:
            paper.answer_unlock_at = unlock_at
        elif unlocked:
            paper.answer_unlock_at = timezone.now() - timedelta(minutes=1)
        else:
            paper.answer_unlock_at = timezone.now() + timedelta(minutes=20)
        paper.save()
        for idx, question in enumerate(questions):
            PaperQuestion.objects.create(
                paper=paper,
                question=question,
                order=idx,
                difficulty=2,
                snapshot=build_question_snapshot(question),
            )
        return paper

    def _record(self, user, paper, question, is_correct, answer=None):
        return AnswerRecord.objects.create(
            paper=paper,
            question=question,
            user=user,
            answer=answer or ({"A": True} if is_correct else {"B": True}),
            is_correct=is_correct,
        )

    def _get(self, paper, user=None):
        self.client.force_authenticate(user or self.user)
        return self.client.get(f"/api/papers/{paper.pk}/report/")

    # ---------- 权限 ----------

    def test_anonymous_401(self):
        paper = self._paper([self._question(content="Q1", kp=self.kp_limit)])
        resp = self.client.get(f"/api/papers/{paper.pk}/report/")
        self.assertEqual(resp.status_code, 401)

    def test_other_users_retest_paper_404(self):
        paper = self._paper(
            [self._question(content="Q1")],
            source=DailyPaper.SOURCE_RETEST,
            owner=self.other,
        )
        resp = self._get(paper)
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["code"], "PAPER_NOT_FOUND")

    def test_daily_paper_shared_between_users(self):
        paper = self._paper([self._question(content="Q1")])
        self._record(self.user, paper, paper.items.first().question, True)
        self._record(self.other, paper, paper.items.first().question, False)
        resp = self._get(paper)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        # 仅统计当前用户的作答
        self.assertEqual(data["completion"]["answered"], 1)
        self.assertEqual(data["result"]["correct"], 1)
        self.assertEqual(data["result"]["wrong"], 0)

    # ---------- 未解锁 ----------

    def test_locked_report_only_completion(self):
        q1 = self._question(content="Q1", kp=self.kp_limit)
        q2 = self._question(content="Q2", kp=self.kp_integral)
        paper = self._paper([q1, q2], unlocked=False)
        rec = self._record(self.user, paper, q1, False, {"B": True})
        self.assertIsNotNone(rec)
        resp = self._get(paper)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["code"], "PAPER_REPORT_OK")
        self.assertFalse(data["is_unlocked"])
        self.assertIsNone(data["result"])
        self.assertIsNone(data["tutoring"])
        self.assertGreater(data["remaining_seconds"], 0)
        completion = data["completion"]
        self.assertEqual(completion["total"], 2)
        self.assertEqual(completion["answered"], 1)
        self.assertEqual(completion["unanswered"], 1)
        self.assertEqual(completion["completion_rate"], 50.0)
        self.assertTrue(completion["submitted"])
        self.assertEqual(
            completion["unanswered_items"],
            [{"order": 1, "number": 2, "question_id": q2.pk}],
        )
        # 不泄露任何答案/解析/对错/知识点字段
        raw = resp.content.decode("utf-8")
        self.assertNotIn("极限与连续", raw)
        self.assertNotIn("Q1-解析", raw)
        self.assertNotIn("is_correct", raw)

    def test_unlock_at_none_is_locked(self):
        paper = self._paper(
            [self._question(content="Q1")],
            unlock_at=None,
        )
        paper.answer_unlock_at = None
        paper.save()
        resp = self._get(paper)
        data = resp.json()
        self.assertFalse(data["is_unlocked"])
        self.assertIsNone(data["result"])
        self.assertIsNone(data["remaining_seconds"])
        self.assertEqual(data["completion"]["answered"], 0)
        self.assertFalse(data["completion"]["submitted"])

    # ---------- 已解锁 ----------

    def test_unlocked_result_and_tutoring(self):
        q1 = self._question(content="Q1-极限", kp=self.kp_limit)
        q2 = self._question(content="Q2-积分", kp=self.kp_integral)
        q3 = self._question(content="Q3-极限2", kp=self.kp_limit)
        q4 = self._question(content="Q4-未答", kp=self.kp_integral)
        paper = self._paper([q1, q2, q3, q4], unlocked=True)
        self._record(self.user, paper, q1, True)
        self._record(self.user, paper, q2, False)
        self._record(self.user, paper, q3, False)
        resp = self._get(paper)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["is_unlocked"])
        self.assertEqual(data["remaining_seconds"], 0)
        self.assertEqual(data["source"], "daily")
        self.assertEqual(data["subject_name"], "数学")

        completion = data["completion"]
        self.assertEqual(completion["total"], 4)
        self.assertEqual(completion["answered"], 3)
        self.assertEqual(completion["unanswered"], 1)
        self.assertEqual(completion["completion_rate"], 75.0)
        self.assertEqual(completion["unanswered_items"][0]["number"], 4)
        self.assertTrue(completion["submitted"])

        result = data["result"]
        self.assertEqual(result["correct"], 1)
        self.assertEqual(result["wrong"], 2)
        self.assertEqual(result["answered"], 3)
        self.assertEqual(result["accuracy"], 33.3)
        self.assertEqual(len(result["items"]), 4)
        by_number = {row["number"]: row for row in result["items"]}
        self.assertEqual(by_number[1]["result"], "correct")
        self.assertTrue(by_number[1]["is_correct"])
        self.assertEqual(by_number[1]["answer"], {"A": True})
        self.assertEqual(by_number[1]["explanation"], "Q1-极限-解析")
        self.assertEqual(by_number[2]["result"], "wrong")
        self.assertEqual(by_number[2]["user_answer"], {"B": True})
        self.assertEqual(by_number[3]["result"], "wrong")
        self.assertEqual(by_number[4]["result"], "unanswered")
        self.assertFalse(by_number[4]["submitted"])
        self.assertIsNone(by_number[4]["is_correct"])
        self.assertIsNone(by_number[4]["user_answer"])
        self.assertEqual(
            by_number[1]["knowledge_points"],
            [{"id": self.kp_limit.pk, "name": "极限与连续"}],
        )

        tutoring = data["tutoring"]
        self.assertEqual(len(tutoring), 2)
        self.assertEqual(tutoring[0]["knowledge_point_name"], "极限与连续")
        self.assertEqual(tutoring[0]["knowledge_point_id"], self.kp_limit.pk)
        self.assertEqual(tutoring[0]["wrong_count"], 1)
        self.assertEqual(tutoring[0]["question_numbers"], [3])
        self.assertEqual(tutoring[0]["question_ids"], [q3.pk])
        self.assertEqual(tutoring[0]["subject_id"], self.subject.pk)
        self.assertEqual(tutoring[0]["subject_name"], "数学")
        self.assertEqual(tutoring[1]["knowledge_point_name"], "定积分")
        self.assertEqual(tutoring[1]["question_numbers"], [2])

    def test_tutoring_sorted_by_wrong_count_and_unclassified(self):
        kp_a = self.subject.knowledge_points.create(name="A知识点")
        kp_b = self.subject.knowledge_points.create(name="B知识点")
        q1 = self._question(content="Q1", kp=kp_a)
        q2 = self._question(content="Q2", kp=kp_b)
        q3 = self._question(content="Q3", kp=kp_b)
        q4 = self._question(content="Q4", kp=None)
        paper = self._paper([q1, q2, q3, q4], unlocked=True)
        self._record(self.user, paper, q1, False)
        self._record(self.user, paper, q2, False)
        self._record(self.user, paper, q3, False)
        self._record(self.user, paper, q4, False)
        data = self._get(paper).json()
        tutoring = data["tutoring"]
        self.assertEqual([g["knowledge_point_name"] for g in tutoring],
                         ["B知识点", "A知识点", "未分类知识点"])
        self.assertEqual(tutoring[0]["wrong_count"], 2)
        self.assertEqual(tutoring[0]["question_numbers"], [2, 3])
        self.assertIsNone(tutoring[2]["knowledge_point_id"])
        self.assertEqual(tutoring[2]["wrong_count"], 1)

    def test_tutoring_ignores_correct_and_unanswered(self):
        q1 = self._question(content="Q1", kp=self.kp_limit)
        q2 = self._question(content="Q2", kp=self.kp_limit)
        paper = self._paper([q1, q2], unlocked=True)
        self._record(self.user, paper, q1, True)
        data = self._get(paper).json()
        self.assertEqual(data["tutoring"], [])

    def test_all_unanswered_unlocked(self):
        paper = self._paper([self._question(content="Q1")], unlocked=True)
        data = self._get(paper).json()
        self.assertEqual(data["completion"]["answered"], 0)
        self.assertEqual(data["completion"]["completion_rate"], 0.0)
        self.assertFalse(data["completion"]["submitted"])
        self.assertEqual(data["result"]["accuracy"], None)
        self.assertEqual(data["result"]["items"][0]["result"], "unanswered")
        self.assertEqual(data["tutoring"], [])

    def test_snapshot_knowledge_point_wins_over_current(self):
        """快照冻结知识点：题库后续改挂知识点，不影响历史试卷报告。"""
        q1 = self._question(content="Q1", kp=self.kp_limit)
        q2 = self._question(content="Q2", kp=self.kp_limit)
        paper = self._paper([q1, q2], unlocked=True)
        # 快照生成后：试题库知识点改挂
        q1.knowledge_points.set([self.kp_integral])
        self._record(self.user, paper, q1, False)
        data = self._get(paper).json()
        tutoring = data["tutoring"]
        self.assertEqual(len(tutoring), 1)
        self.assertEqual(tutoring[0]["knowledge_point_name"], "极限与连续")

    def test_resubmit_updates_report(self):
        q1 = self._question(content="Q1", kp=self.kp_limit)
        paper = self._paper([q1], unlocked=True)
        rec = self._record(self.user, paper, q1, False)
        self.assertEqual(self._get(paper).json()["result"]["wrong"], 1)
        rec.is_correct = True
        rec.save()
        data = self._get(paper).json()
        self.assertEqual(data["result"]["correct"], 1)
        self.assertEqual(data["result"]["wrong"], 0)
        self.assertEqual(data["tutoring"], [])
