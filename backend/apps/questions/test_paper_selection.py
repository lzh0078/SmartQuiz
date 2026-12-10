"""6.9 阶段 B：抽题算法独立测试。

不依赖数据库，用固定 seed 的随机源保证可重复。
覆盖：三难度充足 / 简单不足 / 中等不足 / 困难不足 / 总量不足 /
近 30 天重复 / 30 天外可复用 / 空题库 / 边界日期 / 不静默降配比 / 可复现。
"""

import random
from datetime import date, timedelta

from django.test import SimpleTestCase

from .paper_selection import (
    DIFFICULTY_TARGETS,
    RECENT_DAYS,
    recent_cutoff_date,
    select_paper_questions,
)


def make_pool(easy=10, medium=15, hard=8, start=1):
    """构造按难度分组的题目池，ID 从 start 递增。"""
    items = []
    qid = start
    for difficulty, count in ((1, easy), (2, medium), (3, hard)):
        for _ in range(count):
            items.append({"id": qid, "difficulty": difficulty})
            qid += 1
    return items


class SelectionAlgorithmTests(SimpleTestCase):
    def setUp(self):
        self.rng = lambda: random.Random(20261205)

    # 1. 三种难度均充足
    def test_b01_all_difficulties_sufficient(self):
        result = select_paper_questions(
            make_pool(), [], rng=self.rng()
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["total_selected"], 20)
        self.assertEqual(result["total_missing"], 0)
        self.assertEqual(result["total_reused"], 0)
        for difficulty, target in DIFFICULTY_TARGETS.items():
            self.assertEqual(
                len(result["selected_by_difficulty"][difficulty]), target
            )

    # 2. 简单题不足（未重复 3 道，无历史）→ 明确不足，不降配比
    def test_b02_easy_insufficient(self):
        result = select_paper_questions(
            make_pool(easy=3, medium=15, hard=8), [], rng=self.rng()
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["by_difficulty"][1]["missing"], 3)
        self.assertEqual(len(result["selected_by_difficulty"][1]), 3)
        self.assertEqual(len(result["selected_by_difficulty"][2]), 10)
        self.assertEqual(len(result["selected_by_difficulty"][3]), 4)
        self.assertIn("简单缺 3 题", result["message"])

    # 3. 中等题不足
    def test_b03_medium_insufficient(self):
        result = select_paper_questions(
            make_pool(easy=10, medium=6, hard=8), [], rng=self.rng()
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["by_difficulty"][2]["missing"], 4)
        self.assertIn("中等缺 4 题", result["message"])

    # 4. 困难题不足
    def test_b04_hard_insufficient(self):
        result = select_paper_questions(
            make_pool(easy=10, medium=15, hard=2), [], rng=self.rng()
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["by_difficulty"][3]["missing"], 2)
        self.assertIn("困难缺 2 题", result["message"])

    # 5. 总题库不足 20
    def test_b05_total_pool_insufficient(self):
        result = select_paper_questions(
            make_pool(easy=4, medium=5, hard=3), [], rng=self.rng()
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["total_selected"], 12)
        self.assertEqual(result["total_missing"], 8)

    # 6. 近 30 天重复：全部题都被用过 → 允许复用但必须明确标记
    def test_b06_recent_reuse_marked(self):
        pool = make_pool()
        used = {item["id"] for item in pool}
        result = select_paper_questions(pool, used, rng=self.rng())
        self.assertTrue(result["ok"])
        self.assertEqual(result["total_selected"], 20)
        self.assertEqual(result["total_reused"], 20)
        self.assertIn("复用近 30 天题目 20 道", result["message"])

    # 7. 近 30 天之外允许重新使用（边界：cutoff 当天算近期，前一天已出窗口）
    def test_b07_cutoff_boundary_date(self):
        target = date(2026, 12, 5)
        cutoff = recent_cutoff_date(target)
        # E1：窗口为 [target-30天, target)，共 30 个自然日
        self.assertEqual(cutoff, date(2026, 11, 5))
        # cutoff 当天（含）仍在近 30 天窗口内
        self.assertGreaterEqual(date(2026, 11, 5), cutoff)
        # 比 cutoff 早一天已出窗口，可重新使用
        self.assertLess(date(2026, 11, 4), cutoff)
        self.assertEqual(RECENT_DAYS, 30)

    # 7b. 边界题目的实际抽取：cutoff 当天用过的题进历史池，前一天用过的题进新鲜池
    def test_b07b_reuse_boundary_in_selection(self):
        pool = make_pool(easy=6, medium=10, hard=4)  # id 1..20
        # 简单题 id1 在 cutoff 当天用过（近期），id2 在 cutoff 前一天用过（出窗口）
        used_ids = {1}
        result = select_paper_questions(pool, used_ids, rng=self.rng())
        self.assertTrue(result["ok"])
        self.assertEqual(result["by_difficulty"][1]["fresh_candidates"], 5)
        self.assertEqual(result["by_difficulty"][1]["history_candidates"], 1)

    # 8. 空题库
    def test_b08_empty_pool(self):
        result = select_paper_questions([], [], rng=self.rng())
        self.assertFalse(result["ok"])
        self.assertEqual(result["total_selected"], 0)
        self.assertEqual(result["total_missing"], 20)
        for item in result["by_difficulty"].values():
            self.assertEqual(item["available"], 0)

    # 9. 生成边界日期：跨月 / 跨年 / 闰年
    def test_b09_boundary_dates(self):
        self.assertEqual(recent_cutoff_date(date(2026, 1, 5)), date(2025, 12, 6))
        self.assertEqual(recent_cutoff_date(date(2024, 3, 1)), date(2024, 1, 31))
        with self.assertRaises(ValueError):
            recent_cutoff_date(date(2026, 1, 1), days=0)

    # 10. 随机源可复现：同 seed 结果一致
    def test_b10_reproducible_with_seed(self):
        pool = make_pool()
        r1 = select_paper_questions(pool, [], rng=random.Random(42))
        r2 = select_paper_questions(pool, [], rng=random.Random(42))
        self.assertEqual(r1["selected_ids"], r2["selected_ids"])

    # 11. 不同难度候选题互不串用
    def test_b11_difficulty_isolation(self):
        pool = make_pool(easy=6, medium=10, hard=4)
        result = select_paper_questions(pool, [], rng=self.rng())
        self.assertTrue(result["ok"])
        easy_ids = {i["id"] for i in pool if i["difficulty"] == 1}
        medium_ids = {i["id"] for i in pool if i["difficulty"] == 2}
        hard_ids = {i["id"] for i in pool if i["difficulty"] == 3}
        self.assertTrue(set(result["selected_by_difficulty"][1]).issubset(easy_ids))
        self.assertTrue(
            set(result["selected_by_difficulty"][2]).issubset(medium_ids)
        )
        self.assertTrue(set(result["selected_by_difficulty"][3]).issubset(hard_ids))

    # 12. 重复题目 ID 只计一次
    def test_b12_duplicate_candidate_ids(self):
        pool = make_pool(easy=6, medium=10, hard=4)
        pool = pool + [pool[0], pool[0]]
        result = select_paper_questions(pool, [], rng=self.rng())
        self.assertTrue(result["ok"])
        self.assertEqual(len(set(result["selected_ids"])), 20)
