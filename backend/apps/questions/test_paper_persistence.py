"""6.9 阶段 C：试卷持久化与幂等测试。

使用 Django 测试数据库（不碰正式库），测试数据统一 __TEST_69_ 前缀。
覆盖：幂等同日唯一、题目顺序稳定、难度可追踪、生成时间、answer_unlock_at、
快照冻结、近 30 天防重复、题库不足不留半份、时区、重复执行。
"""

import random
from datetime import date, timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .models import DailyPaper, KnowledgePoint, PaperQuestion, Question, Subject
from .paper_service import (
    PaperGenerationError,
    get_generation_status,
    get_or_create_daily_paper,
)

PREFIX = "__TEST_69_"


class PaperPersistenceTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")
        self.rng = lambda: random.Random(20261205)
        self.fixed_date = date(2026, 6, 15)

    def tearDown(self):
        # 精确清理：只删本测试创建的数据，避免影响正式库/其他测试。
        # C09 不传日期会按本地时区生成「今天」的试卷，年份需同时覆盖固定日期与当前年份，
        # 否则跨年后残留 PaperQuestion 会因 PROTECT 外键导致清理失败。
        years = {self.fixed_date.year, timezone.localdate().year}
        PaperQuestion.objects.filter(paper__paper_date__year__in=years).delete()
        DailyPaper.objects.filter(paper_date__year__in=years).delete()
        Question.objects.filter(subject=self.subject).delete()
        Subject.objects.filter(pk=self.subject.pk).delete()

    def _make_questions(self, easy, medium, hard, status="published"):
        created = []
        counter = [0]
        for difficulty, count in ((1, easy), (2, medium), (3, hard)):
            for _ in range(count):
                counter[0] += 1
                q = Question.objects.create(
                    subject=self.subject,
                    content=f"{PREFIX}题干{difficulty}-{counter[0]}",
                    question_type=Question.SINGLE,
                    answer={"A": "A"},
                    difficulty=difficulty,
                    status=status,
                    review_status="approved",
                )
                created.append(q)
        return created

    # C1. 正常生成：20 题、6/10/4、顺序稳定、快照、生成时间、解锁时间
    def test_c01_generate_full_paper(self):
        self._make_questions(8, 12, 6)
        paper, created = get_or_create_daily_paper(
            target_date=self.fixed_date, rng=self.rng()
        )
        self.assertTrue(created)
        self.assertEqual(paper.paper_date, self.fixed_date)
        self.assertEqual(paper.question_count, 20)
        self.assertEqual(paper.status, DailyPaper.STATUS_READY)
        self.assertIsNotNone(paper.generated_at)
        self.assertIsNotNone(paper.answer_unlock_at)
        self.assertEqual(
            paper.answer_unlock_at - paper.generated_at, timedelta(minutes=30)
        )

        items = list(paper.items.order_by("order"))
        self.assertEqual(len(items), 20)
        self.assertEqual([i.order for i in items], list(range(20)))
        difficulty_counts = {1: 0, 2: 0, 3: 0}
        for item in items:
            difficulty_counts[item.difficulty] += 1
            self.assertTrue(item.snapshot["content"].startswith(PREFIX))
            self.assertIn("options", item.snapshot)
            self.assertIn("knowledge_points", item.snapshot)
        self.assertEqual(difficulty_counts, {1: 6, 2: 10, 3: 4})

    # C2. 幂等：同日重复执行不创建第二份、不重复插入题目
    def test_c02_idempotent_same_day(self):
        self._make_questions(8, 12, 6)
        paper1, c1 = get_or_create_daily_paper(self.fixed_date, rng=self.rng())
        paper2, c2 = get_or_create_daily_paper(self.fixed_date, rng=self.rng())
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(paper1.pk, paper2.pk)
        self.assertEqual(DailyPaper.objects.filter(
            paper_date=self.fixed_date).count(), 1)
        self.assertEqual(PaperQuestion.objects.filter(paper=paper1).count(), 20)

    # C3. 题库不足：明确失败，不留半份试卷
    def test_c03_insufficient_no_partial_paper(self):
        self._make_questions(2, 3, 1)  # 共 6 题，远不足 20
        with self.assertRaises(PaperGenerationError) as ctx:
            get_or_create_daily_paper(self.fixed_date, rng=self.rng())
        self.assertIn("题库不足", ctx.exception.message)
        self.assertEqual(DailyPaper.objects.filter(
            paper_date=self.fixed_date).count(), 0)
        self.assertEqual(PaperQuestion.objects.count(), 0)

    # C4. 题目被禁用后不参与抽题
    def test_c04_disabled_questions_excluded(self):
        self._make_questions(8, 12, 6, status="published")
        self._make_questions(20, 20, 20, status="disabled")
        status = get_generation_status(self.fixed_date)
        # 只有 published 的 8/12/6 进入候选
        self.assertEqual(status["by_difficulty"]["1"]["available"], 8)
        self.assertEqual(status["by_difficulty"]["2"]["available"], 12)
        self.assertEqual(status["by_difficulty"]["3"]["available"], 6)

    # C5. 近 30 天防重复：前一天生成过，下一天优先用未重复的题，
    #     不足部分从历史补足且被明确报告（不静默重复）。
    def test_c05_recent_reuse_avoidance(self):
        qs = self._make_questions(8, 12, 8)
        d1 = date(2026, 6, 15)
        d2 = date(2026, 6, 16)
        p1, _ = get_or_create_daily_paper(d1, rng=self.rng())
        used_ids = set(p1.items.values_list("question_id", flat=True))
        p2, _ = get_or_create_daily_paper(d2, rng=self.rng())
        p2.refresh_from_db()  # JSON 键在入库后为字符串，与 API 返回一致

        # 各难度的未重复候选数：简单 8-6=2、中等 12-10=2、困难 8-4=4
        report = p2.selection_report["by_difficulty"]
        self.assertEqual(report["1"]["fresh_candidates"], 2)
        self.assertEqual(report["2"]["fresh_candidates"], 2)
        self.assertEqual(report["3"]["fresh_candidates"], 4)
        # 所有未重复候选（2+2+4=8 道）必须优先被选中
        fresh_pool = {
            q.pk for q in qs if q.pk not in used_ids
        }
        next_ids = set(p2.items.values_list("question_id", flat=True))
        self.assertTrue(fresh_pool.issubset(next_ids))
        # 不足的 12 道从历史补足，且被明确标记（不静默）
        self.assertEqual(p2.selection_report["total_reused"], 12)
        self.assertIn("复用近 30 天题目 12 道", p2.selection_report["message"])

    # C6. 近 30 天之外允许重新使用
    def test_c06_reuse_after_30_days(self):
        qs = self._make_questions(6, 10, 4)
        old_date = date(2026, 1, 1)
        new_date = old_date + timedelta(days=31)
        get_or_create_daily_paper(old_date, rng=self.rng())
        p2, _ = get_or_create_daily_paper(new_date, rng=self.rng())
        # 题库恰好 20 道，30 天后可全部重新使用
        self.assertEqual(p2.question_count, 20)

    # C7. 快照冻结：生成后修改题目，历史试卷快照不变
    def test_c07_snapshot_frozen(self):
        qs = self._make_questions(6, 10, 4)
        paper, _ = get_or_create_daily_paper(self.fixed_date, rng=self.rng())
        first_item = paper.items.order_by("order").first()
        original_content = first_item.snapshot["content"]
        q = Question.objects.get(pk=first_item.question_id)
        q.content = f"{PREFIX}被篡改的题干"
        q.save()
        first_item.refresh_from_db()
        self.assertEqual(first_item.snapshot["content"], original_content)

    # C8. 不同日期生成不同试卷
    def test_c08_different_dates(self):
        self._make_questions(10, 15, 8)
        p1, _ = get_or_create_daily_paper(date(2026, 6, 15), rng=self.rng())
        p2, _ = get_or_create_daily_paper(date(2026, 6, 16), rng=self.rng())
        self.assertNotEqual(p1.pk, p2.pk)
        self.assertEqual(DailyPaper.objects.count(), 2)

    # C9. 时区：不传日期时使用 Asia/Shanghai 当日
    def test_c09_default_date_uses_local_timezone(self):
        self._make_questions(6, 10, 4)
        paper, _ = get_or_create_daily_paper(rng=self.rng())
        self.assertEqual(paper.paper_date, timezone.localdate())

    # C10. 状态接口：可生成 / 已有试卷
    def test_c10_status_endpoint(self):
        self._make_questions(6, 10, 4)
        before = get_generation_status(self.fixed_date)
        self.assertTrue(before["can_generate"])
        self.assertFalse(before["has_paper"])
        get_or_create_daily_paper(self.fixed_date, rng=self.rng())
        after = get_generation_status(self.fixed_date)
        self.assertTrue(after["has_paper"])
        self.assertIsNotNone(after["paper_id"])

    # E1. 管理命令：生成 + 重复执行幂等（模拟任务计划重复触发）
    def test_e01_management_command_idempotent(self):
        from io import StringIO

        self._make_questions(6, 10, 4)
        out1 = StringIO()
        call_command(
            "generate_daily_paper",
            "--date", self.fixed_date.isoformat(),
            stdout=out1,
        )
        self.assertIn("生成成功", out1.getvalue())
        self.assertEqual(DailyPaper.objects.filter(
            paper_date=self.fixed_date).count(), 1)

        # 第二次执行：跳过，不重复插入
        out2 = StringIO()
        call_command(
            "generate_daily_paper",
            "--date", self.fixed_date.isoformat(),
            stdout=out2,
        )
        self.assertIn("未重复生成", out2.getvalue())
        self.assertEqual(DailyPaper.objects.filter(
            paper_date=self.fixed_date).count(), 1)
        self.assertEqual(
            PaperQuestion.objects.filter(
                paper__paper_date=self.fixed_date).count(), 20
        )

    # E2. 管理命令：题库不足抛出 CommandError（退出码 2）
    def test_e02_management_command_insufficient(self):
        from io import StringIO
        from django.core.management.base import CommandError

        self._make_questions(1, 1, 1)
        with self.assertRaises(CommandError):
            call_command(
                "generate_daily_paper",
                "--date", self.fixed_date.isoformat(),
                stdout=StringIO(),
            )
        self.assertEqual(DailyPaper.objects.filter(
            paper_date=self.fixed_date).count(), 0)
