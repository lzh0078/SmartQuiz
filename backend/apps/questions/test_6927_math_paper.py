"""数学每日卷抽题测试（6.9.27 初版「6 主题 + 4 附加」；6.9.45 对齐山西真题「8 单选 + 5 填空 + 6 解答」= 19 题）。

测试库为 Django 独立测试库，不碰生产库；所有数据仅存在于测试事务内。
覆盖：19 题结构、三节顺序与题型、各槽位考点匹配、关键词/排除词收窄与回退、
30 天去重与复用标记、缺槽如实上报且不借题、配置校验、幂等、C 语言回归、
Serializer 字段契约与 30 分钟解锁不变。
"""

import copy
import io
import random
from contextlib import redirect_stdout
from datetime import date, timedelta

from django.core.management import call_command
from django.test import TestCase

from apps.questions.math_paper_selection import (
    MathTopicConfigError,
    load_math_topic_config,
    select_math_paper_questions,
    validate_config,
)
from apps.questions.models import (
    DailyPaper,
    KnowledgePoint,
    PaperQuestion,
    Question,
    Subject,
    build_question_snapshot,
)
from apps.questions.paper_service import (
    generate_all_subjects,
    get_or_create_daily_paper,
)
from apps.questions.serializers import DailyPaperSerializer

PREFIX = "__TEST_6927_"
TARGET = date(2026, 8, 1)
SERIALIZER_FIELDS = {
    "id",
    "paper_date",
    "subject_id",
    "subject_name",
    "status",
    "generated_at",
    "answer_unlock_at",
    "question_count",
    "selection_report",
    "items",
}
EXAM_SHORT_TOPICS = [
    "implicit_derivative",
    "derivative_applications",
    "double_integral",
    "infinite_series",
    "probability",
    "linear_algebra",
]


class MathPaperTests(TestCase):
    def setUp(self):
        self.target = TARGET
        self.config = load_math_topic_config()
        self.math = Subject.objects.create(name="数学")
        names = set()
        for section, slot in self._slot_list():
            names.update(slot["knowledge_points"])
        names.add("其他知识点")
        self.kps = {
            name: KnowledgePoint.objects.create(subject=self.math, name=name)
            for name in sorted(names)
        }

    def _slot_list(self):
        return [
            (section, slot)
            for section in self.config["sections"]
            for slot in section["slots"]
        ]

    def _rng(self):
        return random.Random(6927)

    def _question(self, kp_names, qtype, marker, difficulty=2):
        question = Question.objects.create(
            subject=self.math,
            content=f"{PREFIX}{marker}",
            question_type=qtype,
            answer={"A": True},
            difficulty=difficulty,
            status="published",
            review_status="approved",
        )
        for name in kp_names:
            question.knowledge_points.add(self.kps[name])
        return question

    def _seed_full_pool(self):
        """每个槽位按自己的 type_preference 阶梯各种 1 题，题干带上槽位首个关键词（若有）。"""
        made = {}
        for section, slot in self._slot_list():
            keyword = slot["keywords"][0] if slot["keywords"] else ""
            for qtype in slot["type_preference"]:
                made[(slot["key"], qtype)] = self._question(
                    slot["knowledge_points"],
                    qtype,
                    f"{slot['key']}-{qtype}-{keyword}",
                )
        return made

    def _paper_slot(self, paper, topic):
        for slot in paper.selection_report["slots"]:
            if slot["topic"] == topic:
                return slot
        raise AssertionError(f"slot not found: {topic}")

    def _used_paper(self, questions):
        """构造一张历史卷，令这些题进入近 30 天已用集合。"""
        paper = DailyPaper.objects.create(
            paper_date=self.target - timedelta(days=1),
            subject=self.math,
            question_count=len(questions),
        )
        for order, question in enumerate(questions):
            PaperQuestion.objects.create(
                paper=paper,
                question=question,
                order=order,
                difficulty=question.difficulty,
                snapshot=build_question_snapshot(question),
            )
        return paper

    # 1. 数学卷 19 题：8 单选 + 5 填空 + 6 解答，题号 1..19 连续
    def test_01_math_paper_matches_exam_structure_19(self):
        self._seed_full_pool()
        paper, created = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        self.assertTrue(created)
        self.assertEqual(paper.question_count, 19)
        self.assertEqual(paper.items.count(), 19)
        report = paper.selection_report
        self.assertEqual(report["profile"], "math_shanxi_exam_19")
        self.assertFalse(report["degraded"])
        self.assertEqual(report["total_slots"], 19)
        self.assertEqual(report["total_selected"], 19)
        self.assertEqual(report["total_missing"], 0)
        self.assertEqual(report["missing_slots"], [])
        self.assertEqual(
            [(s["key"], s["required"], s["selected"]) for s in report["sections"]],
            [("single", 8, 8), ("fill", 5, 5), ("short_answer", 6, 6)],
        )
        self.assertEqual([slot["slot"] for slot in report["slots"]], list(range(1, 20)))
        expected_types = ["single"] * 8 + ["fill"] * 5 + ["short_answer"] * 6
        self.assertEqual(
            [slot["question_type"] for slot in report["slots"]], expected_types
        )
        self.assertEqual(
            [i.snapshot["question_type"] for i in paper.items.order_by("order")], expected_types
        )

    # 2. 每个槽位命中的题确实挂在该槽位的知识点上
    def test_02_slots_match_their_knowledge_points(self):
        self._seed_full_pool()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        slots_by_key = {slot["key"]: slot for _, slot in self._slot_list()}
        for report_slot in paper.selection_report["slots"]:
            question = Question.objects.get(pk=report_slot["question_id"])
            expected = {
                self.kps[name].pk
                for name in slots_by_key[report_slot["topic"]]["knowledge_points"]
            }
            actual = set(question.knowledge_points.values_list("id", flat=True))
            self.assertTrue(expected & actual, report_slot["topic"])

    # 3. 关键词命中优先于整知识点
    def test_03_keyword_preferred_over_whole_kp(self):
        self._seed_full_pool()
        topic = self.config["sections"][2]["slots"][0]  # implicit_derivative
        plain = self._question(
            topic["knowledge_points"], "short_answer", "无关键词普通题"
        )
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        first_slot = self._paper_slot(paper, "implicit_derivative")
        self.assertEqual(first_slot["matched_by"], "keyword")
        self.assertNotEqual(first_slot["question_id"], plain.pk)
        self.assertIn("隐函数", Question.objects.get(pk=first_slot["question_id"]).content)

    # 4. short_answer 不足时降级到 fill，fallback_level=1
    def test_04_fallback_short_answer_to_fill(self):
        self._seed_full_pool()
        Question.objects.filter(
            subject=self.math, content__contains="infinite_series-short_answer"
        ).delete()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        slot = self._paper_slot(paper, "infinite_series")
        self.assertEqual(slot["question_type"], "fill")
        self.assertEqual(slot["fallback_level"], 1)

    # 5. 某槽位无候选 -> missing_slots，卷照常生成且 degraded=true，不借题
    def test_05_missing_topic_reports_degraded_without_borrowing(self):
        self._seed_full_pool()
        Question.objects.filter(
            subject=self.math, knowledge_points__name="行列式与矩阵"
        ).delete()
        paper, created = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        self.assertTrue(created)
        report = paper.selection_report
        self.assertIn("linear_algebra", report["missing_slots"])
        self.assertTrue(report["degraded"])
        self.assertEqual(paper.question_count, 18)
        slot = self._paper_slot(paper, "linear_algebra")
        self.assertEqual(slot["slot"], 19)
        self.assertTrue(slot["missing"])
        self.assertIsNone(slot["question_id"])
        self.assertTrue(slot["missing_reason"])
        self.assertEqual(report["total_missing"], 1)

    # 6. 19 题互不重复，且客观题槽位题型固定
    def test_06_slots_distinct_and_objective_types_fixed(self):
        self._seed_full_pool()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        report = paper.selection_report
        ids = [slot["question_id"] for slot in report["slots"]]
        self.assertEqual(len(ids), 19)
        self.assertEqual(len(set(ids)), 19)
        for slot in report["slots"]:
            if slot["section"] == "single":
                self.assertEqual(slot["question_type"], "single")
            elif slot["section"] == "fill":
                self.assertEqual(slot["question_type"], "fill")
            else:
                self.assertIn(slot["question_type"], ("short_answer", "fill", "single"))

    # 7. 近 30 天已用题优先排除；有新鲜的就不复用
    def test_07_recently_used_excluded_when_fresh_available(self):
        made = self._seed_full_pool()
        topic = self.config["sections"][2]["slots"][0]
        used_question = made[("implicit_derivative", "short_answer")]
        self._used_paper([used_question])
        fresh_question = self._question(
            topic["knowledge_points"], "short_answer", "新鲜隐函数题"
        )
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        slot = self._paper_slot(paper, "implicit_derivative")
        self.assertEqual(slot["question_id"], fresh_question.pk)
        self.assertFalse(slot["reused"])

    # 8. 全部用过时复用并标 reused=true
    def test_08_all_used_reused_and_flagged(self):
        made = self._seed_full_pool()
        short_keys = [slot["key"] for slot in self.config["sections"][2]["slots"]]
        used = [made[(key, "short_answer")] for key in short_keys]
        self._used_paper(used)
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        report = paper.selection_report
        short_slots = [s for s in report["slots"] if s["section"] == "short_answer"]
        self.assertTrue(all(slot["reused"] for slot in short_slots))
        self.assertTrue(all(slot["reuse_reason"] for slot in short_slots))
        self.assertEqual(report["reused_total"], 6)
        self.assertEqual(report["total_selected"], 19)
        self.assertIn("复用", report["message"])

    # 9. C 语言卷维持 6/10/4 = 20 题（回归）
    def test_09_c_language_keeps_20_questions(self):
        c_subject = Subject.objects.create(name="C语言")
        seq = [0]
        for difficulty, count in ((1, 6), (2, 10), (3, 4)):
            for _ in range(count):
                seq[0] += 1
                Question.objects.create(
                    subject=c_subject,
                    content=f"{PREFIX}C-{difficulty}-{seq[0]}",
                    question_type=Question.SINGLE,
                    answer={"A": True},
                    difficulty=difficulty,
                    status="published",
                    review_status="approved",
                )
        results = generate_all_subjects(self.target, rng=self._rng())
        c_result = next(item for item in results if item["subject_name"] == "C语言")
        self.assertEqual(c_result["status"], "created")
        paper = DailyPaper.objects.get(pk=c_result["paper_id"])
        self.assertEqual(paper.question_count, 20)
        self.assertEqual(
            paper.selection_report["by_difficulty"]["1"]["selected"], 6
        )
        self.assertEqual(
            paper.selection_report["by_difficulty"]["2"]["selected"], 10
        )
        self.assertEqual(
            paper.selection_report["by_difficulty"]["3"]["selected"], 4
        )
        self.assertNotIn("profile", paper.selection_report)

    # 10. selection_report 字段完整（每题可追溯 topic/type/fallback/reused）
    def test_10_selection_report_traceable_fields(self):
        self._seed_full_pool()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        report = paper.selection_report
        required = {
            "profile",
            "degraded",
            "missing_slots",
            "keyword_miss_slots",
            "total_slots",
            "total_selected",
            "total_missing",
            "reused_total",
            "sections",
            "slots",
        }
        self.assertTrue(required.issubset(set(report)))
        for section in report["sections"]:
            self.assertTrue(
                {"key", "label", "required", "selected", "slots"}.issubset(set(section))
            )
        slot_fields = {
            "slot",
            "section",
            "topic",
            "label",
            "question_id",
            "question_type",
            "matched_by",
            "fallback_level",
            "reused",
            "reuse_reason",
            "difficulty",
            "missing",
            "missing_reason",
            "keywords_used",
            "exclude_keywords_used",
        }
        self.assertTrue(all(slot_fields.issubset(set(s)) for s in report["slots"]))

    # 11. 配置缺失或非法 -> 明确异常，不静默回退
    def test_11_config_errors_are_explicit(self):
        with self.assertRaises(MathTopicConfigError) as missing:
            load_math_topic_config("/no/such/math_topics.json")
        self.assertIn("不存在", str(missing.exception))
        with self.assertRaises(MathTopicConfigError) as bad_version:
            validate_config({"version": 1})
        self.assertIn("version", str(bad_version.exception))
        bad_types = copy.deepcopy(self.config)
        bad_types["sections"][2]["slots"][0]["type_preference"] = ["unknown_type"]
        with self.assertRaises(MathTopicConfigError):
            validate_config(bad_types)
        bad_total = copy.deepcopy(self.config)
        bad_total["total_slots"] = 99
        with self.assertRaises(MathTopicConfigError):
            validate_config(bad_total)
        dup_key = copy.deepcopy(self.config)
        dup_key["sections"][1]["slots"][0]["key"] = dup_key["sections"][0]["slots"][0]["key"]
        with self.assertRaises(MathTopicConfigError):
            validate_config(dup_key)
        bad_section = copy.deepcopy(self.config)
        bad_section["sections"][0]["key"] = "unknown"
        with self.assertRaises(MathTopicConfigError):
            validate_config(bad_section)
        bad_objective = copy.deepcopy(self.config)
        bad_objective["sections"][0]["slots"][0]["type_preference"] = ["fill"]
        with self.assertRaises(MathTopicConfigError):
            validate_config(bad_objective)

    # 12. 同一天重复调用仍幂等
    def test_12_same_day_idempotent(self):
        self._seed_full_pool()
        first, created = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        second, created_again = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(DailyPaper.objects.filter(paper_date=self.target).count(), 1)
        self.assertEqual(second.items.count(), 19)

    # 13. 本改造不需要迁移
    def test_13_no_migration_required(self):
        output = io.StringIO()
        with redirect_stdout(output):
            call_command(
                "makemigrations", "questions", check=True, dry_run=True, verbosity=0
            )

    # 14. 关键词为空 -> 退化为整知识点
    def test_14_empty_keywords_degrades_to_whole_kp(self):
        config = copy.deepcopy(self.config)
        config["sections"][2]["slots"][0]["keywords"] = []
        candidates = [
            {
                "id": 1,
                "content": f"{PREFIX}没有关键词",
                "question_type": "short_answer",
                "difficulty": 2,
                "knowledge_points": ["导数与微分"],
            }
        ]
        result = select_math_paper_questions(
            candidates, set(), config=config, rng=self._rng()
        )
        slot = next(
            s
            for s in result["selection_report"]["slots"]
            if s["topic"] == "implicit_derivative"
        )
        self.assertEqual(slot["matched_by"], "knowledge_point")
        self.assertEqual(slot["keywords_used"], [])
        self.assertEqual(slot["question_id"], 1)

    # 15. 关键词未命中 -> 退回整 KP 并记录 keyword_miss_slots
    def test_15_keyword_miss_falls_back_to_whole_kp(self):
        config = copy.deepcopy(self.config)
        config["sections"][2]["slots"][0]["keywords"] = ["绝不可能出现的关键词XYZ"]
        candidates = [
            {
                "id": 1,
                "content": f"{PREFIX}普通导数题",
                "question_type": "short_answer",
                "difficulty": 2,
                "knowledge_points": ["导数与微分"],
            }
        ]
        result = select_math_paper_questions(
            candidates, set(), config=config, rng=self._rng()
        )
        slot = next(
            s
            for s in result["selection_report"]["slots"]
            if s["topic"] == "implicit_derivative"
        )
        self.assertEqual(slot["matched_by"], "knowledge_point")
        self.assertIn(
            "implicit_derivative", result["selection_report"]["keyword_miss_slots"]
        )

    # 16. 绝不为缺槽跨槽位借题
    def test_16_no_cross_topic_borrowing(self):
        candidates = [
            {
                "id": 1,
                "content": f"{PREFIX}隐函数题",
                "question_type": "short_answer",
                "difficulty": 2,
                "knowledge_points": ["导数与微分"],
            }
        ]
        result = select_math_paper_questions(candidates, set(), rng=self._rng())
        report = result["selection_report"]
        self.assertEqual(result["selected_ids"], [1])
        self.assertEqual(len(report["missing_slots"]), 18)
        self.assertIn("linear_algebra", report["missing_slots"])
        self.assertTrue(report["degraded"])

    # 17. DailyPaperSerializer 字段契约未变（6.9.12 严格测试）
    def test_17_serializer_fields_unchanged(self):
        self.assertEqual(set(DailyPaperSerializer().fields.keys()), SERIALIZER_FIELDS)

    # 18. 30 分钟解锁与来源字段不受改造影响
    def test_18_unlock_window_and_source_unchanged(self):
        self._seed_full_pool()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        self.assertEqual(
            paper.answer_unlock_at - paper.generated_at, timedelta(minutes=30)
        )
        self.assertEqual(paper.source, DailyPaper.SOURCE_DAILY)
        self.assertIsNone(paper.owner)

    # 19. 排除词生效：定积分填空槽不会被面积题占用，面积题归面积槽
    def test_19_exclude_keywords_keep_area_out_of_definite_slot(self):
        self._seed_full_pool()
        area_question = self._question(
            ["定积分及其应用"], "fill", "定积分应用：求围成图形面积"
        )
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        definite_slot = self._paper_slot(paper, "f_definite")
        area_slot = self._paper_slot(paper, "f_area")
        definite_question = Question.objects.get(pk=definite_slot["question_id"])
        area_picked = Question.objects.get(pk=area_slot["question_id"])
        self.assertNotEqual(definite_question.pk, area_question.pk)
        for word in ("面积", "围成", "所围"):
            self.assertNotIn(word, definite_question.content)
        self.assertTrue(
            any(word in area_picked.content for word in ("面积", "围成", "所围"))
        )

    # 20. 排除词把候选全部剔除时回退整池并记录 keyword_miss_slots
    def test_20_exclude_all_falls_back_and_records_keyword_miss(self):
        candidates = [
            {
                "id": 1,
                "content": f"{PREFIX}求围成图形面积",
                "question_type": "fill",
                "difficulty": 2,
                "knowledge_points": ["定积分及其应用"],
            }
        ]
        result = select_math_paper_questions(candidates, set(), rng=self._rng())
        report = result["selection_report"]
        slot = next(s for s in report["slots"] if s["topic"] == "f_definite")
        self.assertEqual(slot["question_id"], 1)
        self.assertFalse(slot["missing"])
        self.assertIn("f_definite", report["keyword_miss_slots"])

    # 21. 内置配置：版本/结构/解答题主题顺序与近三年真题一致
    def test_21_builtin_config_matches_exam_profile(self):
        config = load_math_topic_config()
        self.assertEqual(config["version"], 2)
        self.assertEqual(config["profile"], "math_shanxi_exam_19")
        self.assertEqual(config["total_slots"], 19)
        self.assertEqual(
            [(s["key"], s["question_type"], len(s["slots"])) for s in config["sections"]],
            [("single", "single", 8), ("fill", "fill", 5), ("short_answer", "short_answer", 6)],
        )
        self.assertEqual(
            [slot["key"] for slot in config["sections"][2]["slots"]],
            EXAM_SHORT_TOPICS,
        )
        for section in config["sections"]:
            for slot in section["slots"]:
                self.assertEqual(slot["type_preference"][0], section["question_type"])
