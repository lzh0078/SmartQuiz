"""6.9.27：数学每日卷「6 主题槽 + 4 附加题」改造测试。

测试库为 Django 独立测试库，不碰生产库；所有数据仅存在于测试事务内。
覆盖任务书 §7 的 12 项要求，并额外验证字段契约、配置边界与解锁逻辑不变。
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


class MathPaperTests(TestCase):
    def setUp(self):
        self.target = TARGET
        self.config = load_math_topic_config()
        self.math = Subject.objects.create(name="数学")
        names = set()
        for topic in self.config["topic_slots"]:
            names.update(topic["knowledge_points"])
        names.add("其他知识点")
        self.kps = {
            name: KnowledgePoint.objects.create(subject=self.math, name=name)
            for name in sorted(names)
        }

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
        """每个主题 3 种题型各 1 题（题干含关键词），另加 4 道附加题。"""
        made = {}
        for topic in self.config["topic_slots"]:
            keyword = topic["keywords"][0] if topic["keywords"] else ""
            for qtype in ("short_answer", "fill", "single"):
                made[(topic["key"], qtype)] = self._question(
                    topic["knowledge_points"],
                    qtype,
                    f"{topic['key']}-{qtype}-{keyword}",
                )
        extras = [
            self._question(["其他知识点"], "single", f"extra-single-{i}")
            for i in range(4)
        ]
        return made, extras

    def _topic_questions(self, paper):
        """按 selection_report.slots 顺序取已落槽的题目对象。"""
        result = []
        for slot in paper.selection_report["slots"]:
            if slot["question_id"] is None:
                result.append(None)
            else:
                result.append(Question.objects.get(pk=slot["question_id"]))
        return result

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

    # 1. 数学卷 10 题，前 6 题主题顺序固定
    def test_01_math_paper_has_6_topics_plus_4_extras(self):
        self._seed_full_pool()
        paper, created = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        self.assertTrue(created)
        self.assertEqual(paper.question_count, 10)
        self.assertEqual(paper.items.count(), 10)
        report = paper.selection_report
        self.assertEqual(report["profile"], "math_6_topics")
        self.assertEqual(
            [slot["topic"] for slot in report["slots"]],
            [topic["key"] for topic in self.config["topic_slots"]],
        )
        self.assertEqual([slot["slot"] for slot in report["slots"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual([slot["slot"] for slot in report["extras"]], [7, 8, 9, 10])

    # 2. 抽 3 个槽验证：命中的题确实挂在该主题知识点上
    def test_02_slots_match_their_knowledge_points(self):
        self._seed_full_pool()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        for slot, question in zip(paper.selection_report["slots"], self._topic_questions(paper)):
            if slot["slot"] not in (1, 2, 6):
                continue
            topic = self.config["topic_slots"][slot["slot"] - 1]
            expected = {self.kps[name].pk for name in topic["knowledge_points"]}
            actual = set(question.knowledge_points.values_list("id", flat=True))
            self.assertTrue(expected & actual, slot["topic"])

    # 3. 关键词命中优先于整知识点
    def test_03_keyword_preferred_over_whole_kp(self):
        self._seed_full_pool()
        topic = self.config["topic_slots"][0]
        plain = self._question(
            topic["knowledge_points"], "short_answer", "无关键词普通题"
        )
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        first_slot = paper.selection_report["slots"][0]
        self.assertEqual(first_slot["matched_by"], "keyword")
        self.assertNotEqual(first_slot["question_id"], plain.pk)
        self.assertIn("隐函数", Question.objects.get(pk=first_slot["question_id"]).content)

    # 4. short_answer 不足时降级到 fill，fallback_level=1
    def test_04_fallback_short_answer_to_fill(self):
        self._seed_full_pool()
        topic = self.config["topic_slots"][3]  # infinite_series
        Question.objects.filter(
            subject=self.math, content__contains=f"{topic['key']}-short_answer"
        ).delete()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        slot = paper.selection_report["slots"][3]
        self.assertEqual(slot["topic"], "infinite_series")
        self.assertEqual(slot["question_type"], "fill")
        self.assertEqual(slot["fallback_level"], 1)

    # 5. 某主题无候选 -> missing_slots，卷照常生成且 degraded=true，不借题
    def test_05_missing_topic_reports_degraded_without_borrowing(self):
        self._seed_full_pool()
        topic = self.config["topic_slots"][4]  # linear_algebra
        linear_algebra_ids = list(
            Question.objects.filter(
                subject=self.math,
                knowledge_points__name__in=topic["knowledge_points"],
            ).values_list("id", flat=True)
        )
        Question.objects.filter(pk__in=linear_algebra_ids).delete()
        paper, created = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        self.assertTrue(created)
        report = paper.selection_report
        self.assertIn("linear_algebra", report["missing_slots"])
        self.assertTrue(report["degraded"])
        self.assertEqual(paper.question_count, 9)
        slot = report["slots"][4]
        self.assertTrue(slot["missing"])
        self.assertIsNone(slot["question_id"])
        self.assertTrue(slot["missing_reason"])
        self.assertEqual(
            [s["topic"] for s in report["slots"] if s["question_id"] is not None],
            [s["topic"] for s in report["slots"] if s["topic"] != "linear_algebra"],
        )

    # 6. 4 道附加题不与 1~6 重复，且题型为单选/填空
    def test_06_extras_are_distinct_and_single_or_fill(self):
        self._seed_full_pool()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        report = paper.selection_report
        topic_ids = [
            slot["question_id"] for slot in report["slots"] if slot["question_id"]
        ]
        extra_ids = [item["question_id"] for item in report["extras"]]
        self.assertEqual(len(extra_ids), 4)
        self.assertFalse(set(topic_ids) & set(extra_ids))
        self.assertEqual(len(set(topic_ids + extra_ids)), 10)
        self.assertTrue(
            all(
                item["question_type"] in ("single", "fill")
                for item in report["extras"]
            )
        )

    # 7. 近 30 天已用题优先排除；有新鲜的就不复用
    def test_07_recently_used_excluded_when_fresh_available(self):
        made, _ = self._seed_full_pool()
        topic = self.config["topic_slots"][0]
        used_question = made[(topic["key"], "short_answer")]
        self._used_paper([used_question])
        fresh_question = self._question(
            topic["knowledge_points"], "short_answer", "新鲜隐函数题"
        )
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        slot = paper.selection_report["slots"][0]
        self.assertEqual(slot["question_id"], fresh_question.pk)
        self.assertFalse(slot["reused"])

    # 8. 全部用过时复用并标 reused=true
    def test_08_all_used_reused_and_flagged(self):
        made, extras = self._seed_full_pool()
        used = [value for key, value in made.items() if key[1] == "short_answer"]
        self._used_paper(used)
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.math, rng=self._rng()
        )
        report = paper.selection_report
        self.assertTrue(all(slot["reused"] for slot in report["slots"]))
        self.assertTrue(all(slot["reuse_reason"] for slot in report["slots"]))
        self.assertEqual(report["reused_total"], 6)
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
            "slots",
            "extras",
            "reused_total",
            "keyword_miss_slots",
            "extras_missing",
            "total_slots",
            "total_selected",
            "message",
        }
        self.assertTrue(required.issubset(set(report)))
        slot_fields = {
            "slot",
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
        }
        self.assertTrue(all(slot_fields.issubset(set(s)) for s in report["slots"]))
        self.assertTrue(all("difficulty" in item for item in report["extras"]))

    # 11. 配置缺失或非法 -> 明确异常，不静默回退
    def test_11_config_errors_are_explicit(self):
        with self.assertRaises(MathTopicConfigError) as missing:
            load_math_topic_config("/no/such/math_topics.json")
        self.assertIn("不存在", str(missing.exception))
        with self.assertRaises(MathTopicConfigError) as bad_version:
            validate_config({"version": 2})
        self.assertIn("version", str(bad_version.exception))
        bad_types = copy.deepcopy(self.config)
        bad_types["topic_slots"][0]["type_preference"] = ["unknown_type"]
        with self.assertRaises(MathTopicConfigError):
            validate_config(bad_types)
        bad_total = copy.deepcopy(self.config)
        bad_total["total_slots"] = 99
        with self.assertRaises(MathTopicConfigError):
            validate_config(bad_total)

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
        self.assertEqual(second.items.count(), 10)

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
        config["topic_slots"][0]["keywords"] = []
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
        slot = result["selection_report"]["slots"][0]
        self.assertEqual(slot["matched_by"], "knowledge_point")
        self.assertEqual(slot["keywords_used"], [])
        self.assertEqual(slot["question_id"], 1)

    # 15. 关键词未命中 -> 退回整 KP 并记录 keyword_miss_slots
    def test_15_keyword_miss_falls_back_to_whole_kp(self):
        config = copy.deepcopy(self.config)
        config["topic_slots"][0]["keywords"] = ["绝不可能出现的关键词XYZ"]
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
        self.assertEqual(result["selection_report"]["slots"][0]["matched_by"], "knowledge_point")
        self.assertIn(
            "implicit_derivative", result["selection_report"]["keyword_miss_slots"]
        )

    # 16. 绝不为缺槽跨主题借题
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
        result = select_math_paper_questions(
            candidates, set(), rng=self._rng()
        )
        report = result["selection_report"]
        self.assertEqual(result["selected_ids"], [1])
        self.assertEqual(len(report["missing_slots"]), 5)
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
