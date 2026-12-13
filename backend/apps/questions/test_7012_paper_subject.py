"""6.9.12：每日试卷按学科独立生成回归测试（12 项）。

测试库为 Django 独立测试库，不碰生产库；数据统一 __TEST_7012_ 前缀。
"""

import random
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.questions.models import DailyPaper, Question, Subject
from apps.questions.paper_service import (
    _recent_used_ids,
    generate_all_subjects,
    get_generation_status,
    get_or_create_daily_paper,
)
from apps.questions.paper_selection import RECENT_DAYS, recent_cutoff_date

User = get_user_model()
PREFIX = "__TEST_7012_"
TARGET = date(2026, 7, 1)
LEGACY_KEYS = {
    "id",
    "paper_date",
    "status",
    "generated_at",
    "answer_unlock_at",
    "question_count",
    "selection_report",
    "items",
}
STATUS_KEYS = {
    "paper_date",
    "has_paper",
    "paper_id",
    "by_difficulty",
    "total_available",
    "can_generate",
    "message",
}


class PaperSubjectTests(TestCase):
    def setUp(self):
        self.date = TARGET
        self.rng = lambda: random.Random(20260701)

    def _subject(self, suffix):
        return Subject.objects.create(name=f"{PREFIX}学科{suffix}")

    def _pool(self, subject, counts=None):
        """按 6/10/4 配比造题；counts 可指定 (简单, 中等, 困难)。"""
        counts = counts or (6, 10, 4)
        made = []
        seq = [0]
        for difficulty, count in zip((1, 2, 3), counts):
            for _ in range(count):
                seq[0] += 1
                made.append(
                    Question.objects.create(
                        subject=subject,
                        content=(
                            f"{PREFIX}{subject.name}题{difficulty}-{seq[0]}"
                        ),
                        question_type=Question.SINGLE,
                        answer={"A": True},
                        difficulty=difficulty,
                        status="published",
                        review_status="approved",
                    )
                )
        return made

    # 1. 两学科各 ≥20 approved → 两份卷各 20 题，题目不跨学科
    def test_01_two_subjects_generate_two_papers(self):
        a = self._subject("A")
        b = self._subject("B")
        self._pool(a)
        self._pool(b)
        results = generate_all_subjects(self.date, rng=self.rng())
        self.assertEqual(len(results), 2)
        self.assertEqual([r["status"] for r in results], ["created", "created"])
        papers = DailyPaper.objects.filter(paper_date=self.date)
        self.assertEqual(papers.count(), 2)
        for paper in papers:
            self.assertEqual(paper.question_count, 20)
            qids = list(paper.items.values_list("question_id", flat=True))
            self.assertEqual(len(qids), 20)
            self.assertTrue(
                all(
                    Question.objects.get(pk=qid).subject_id == paper.subject_id
                    for qid in qids
                )
            )

    # 2. 幂等：同日同科重复生成 → existing，不新增卷
    def test_02_idempotent_per_subject(self):
        a = self._subject("A")
        self._pool(a)
        first = generate_all_subjects(self.date, rng=self.rng())
        second = generate_all_subjects(self.date, rng=self.rng())
        self.assertEqual(first[0]["status"], "created")
        self.assertEqual(second[0]["status"], "existing")
        self.assertEqual(DailyPaper.objects.filter(paper_date=self.date).count(), 1)

    # 3. 门槛：15 道 → skipped，另一学科正常出卷
    def test_03_threshold_15_skipped(self):
        a = self._subject("A")
        b = self._subject("B")
        self._pool(a, (5, 7, 3))  # 15 道
        self._pool(b)
        results = generate_all_subjects(self.date, rng=self.rng())
        by_name = {r["subject_name"]: r for r in results}
        self.assertEqual(by_name[a.name]["status"], "skipped")
        self.assertIn("15 < 20", by_name[a.name]["reason"])
        self.assertEqual(by_name[b.name]["status"], "created")
        self.assertEqual(DailyPaper.objects.filter(paper_date=self.date).count(), 1)

    # 4. 0 道 → skipped
    def test_04_zero_approved_skipped(self):
        a = self._subject("A")
        results = generate_all_subjects(self.date, rng=self.rng())
        self.assertEqual(results[0]["status"], "skipped")
        self.assertIn("0 < 20", results[0]["reason"])
        self.assertEqual(DailyPaper.objects.filter(paper_date=self.date).count(), 0)

    # 5. 两卷各自 generated_at + 30 分钟解锁，互不影响
    def test_05_unlock_time_per_subject(self):
        a = self._subject("A")
        b = self._subject("B")
        self._pool(a)
        self._pool(b)
        generate_all_subjects(self.date, rng=self.rng())
        papers = list(DailyPaper.objects.filter(paper_date=self.date))
        for paper in papers:
            self.assertEqual(
                paper.answer_unlock_at - paper.generated_at,
                timedelta(minutes=30),
            )
        self.assertEqual(len({p.answer_unlock_at for p in papers}), 2)

    # 6. 近 30 天不重复按学科隔离
    def test_06_recent_used_is_subject_scoped(self):
        a = self._subject("A")
        b = self._subject("B")
        qa = self._pool(a)
        self._pool(b)
        past = self.date - timedelta(days=1)
        get_or_create_daily_paper(
            past, subject=a, rng=random.Random(42)
        )
        cutoff = recent_cutoff_date(self.date, RECENT_DAYS)
        used_a = _recent_used_ids(self.date, cutoff, a)
        used_b = _recent_used_ids(self.date, cutoff, b)
        self.assertTrue({q.pk for q in qa}.issubset(used_a))
        self.assertFalse({q.pk for q in qa} & used_b)

        paper_b, created = get_or_create_daily_paper(
            self.date, subject=b, rng=self.rng()
        )
        self.assertTrue(created)
        self.assertEqual(paper_b.selection_report.get("total_reused", 0), 0)

    # 7. 唯一约束：同日同科第二份 IntegrityError；不同科允许
    def test_07_partial_unique_constraint(self):
        a = self._subject("A")
        b = self._subject("B")
        DailyPaper.objects.create(paper_date=self.date, subject=a, question_count=0)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                DailyPaper.objects.create(
                    paper_date=self.date, subject=a, question_count=0
                )
        DailyPaper.objects.create(paper_date=self.date, subject=b, question_count=0)
        self.assertEqual(DailyPaper.objects.filter(paper_date=self.date).count(), 2)

    # 8. 历史卷（subject=None）详情与答案接口仍可读
    def test_08_legacy_paper_readable(self):
        legacy = DailyPaper.objects.create(
            paper_date=self.date,
            subject=None,
            question_count=0,
            answer_unlock_at=timezone.now() - timedelta(minutes=1),
        )
        client = APIClient()
        client.force_authenticate(
            User.objects.create_user(
                username=f"{PREFIX}reader", password="testpass123"
            )
        )
        detail = client.get(f"/api/papers/{legacy.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.data["subject_id"])
        answers = client.get(f"/api/papers/{legacy.pk}/answers/")
        self.assertEqual(answers.status_code, 200)
        self.assertEqual(answers.data["code"], "ANSWER_UNLOCKED")

    # 9. today 列表 + ?subject 单卷旧结构
    def test_09_today_list_and_subject_detail(self):
        a = self._subject("A")
        b = self._subject("B")
        self._pool(a)
        self._pool(b)
        generate_all_subjects(self.date, rng=self.rng())
        client = APIClient()
        client.force_authenticate(
            User.objects.create_user(
                username=f"{PREFIX}admin2", password="testpass123", is_staff=True
            )
        )
        from unittest.mock import patch

        with patch("apps.questions.views.timezone.localdate", return_value=self.date):
            today = client.get("/api/papers/today/")
            self.assertEqual(today.status_code, 200)
            self.assertTrue(LEGACY_KEYS.issubset(set(today.data.keys())))
            self.assertEqual(len(today.data["papers"]), 2)
            self.assertEqual(
                {p["subject_name"] for p in today.data["papers"]}, {a.name, b.name}
            )

            paper_a = DailyPaper.objects.get(paper_date=self.date, subject=a)
            one = client.get(f"/api/papers/today/?subject={a.pk}")
            self.assertEqual(one.status_code, 200)
            self.assertEqual(set(one.data.keys()), LEGACY_KEYS)
            self.assertEqual(one.data["id"], paper_a.pk)

    # 10. status 顶层字段不变 + 新增 subjects
    def test_10_status_adds_subjects(self):
        a = self._subject("A")
        self._pool(a)
        status = get_generation_status(self.date)
        self.assertTrue(STATUS_KEYS.issubset(set(status.keys())))
        self.assertEqual(len(status["subjects"]), 1)
        self.assertEqual(status["subjects"][0]["subject_id"], a.pk)
        self.assertTrue(status["subjects"][0]["can_generate"])

    # 11. 全部学科都不足 → 不抛异常，全部 skipped
    def test_11_all_subjects_insufficient(self):
        self._subject("A")
        self._subject("B")
        results = generate_all_subjects(self.date, rng=self.rng())
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["status"] == "skipped" for r in results))
        self.assertEqual(DailyPaper.objects.count(), 0)


class MigrationLegacyTests(TransactionTestCase):
    """迁移往返测试独立成类：DDL 需要退出 TestCase 的原子事务。"""

    # 12. 迁移往返后历史卷 subject 仍为 NULL 且可读
    def test_12_migration_keeps_legacy_papers(self):
        target = date(2026, 7, 1)
        for offset in (0, 1):
            DailyPaper.objects.create(
                paper_date=target + timedelta(days=offset),
                subject=None,
                question_count=20,
            )
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([("questions", "0009_answerrecord")])
            executor.loader.build_graph()
            executor.migrate([("questions", "0010_dailypaper_subject")])
        finally:
            executor.loader.build_graph()
            # 6.9.26：恢复到最新迁移（而非写死 0010），否则数据库停在旧状态、
            # 缺少后续新增列（source/owner），ORM 查询会报 no such column。
            executor.migrate(executor.loader.graph.leaf_nodes("questions"))
        papers = list(DailyPaper.objects.filter(
            paper_date__in=(target, target + timedelta(days=1))
        ).order_by("paper_date"))
        self.assertEqual(len(papers), 2)
        self.assertTrue(all(p.subject_id is None for p in papers))
        self.assertTrue(all(p.question_count == 20 for p in papers))
