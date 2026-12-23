"""C 程序设计每日卷真题结构抽题测试（6.9.57：单选 10 + 填空 10 + 程序阅读 6 + 程序设计 4 = 30 题）。

对齐 2023/2024/2026 年山西省专升本《C 程序设计》真题卷面结构；题库仍用既有题型
（single / fill / short_answer），由 c_paper_selection 按题干特征分区。

覆盖：分区分类规则（排除判断题/程序填空/程序改错/误标概念题）、
10+10+6+4 配额与卷面顺序、分区不互相借题、近 30 天先新后旧与复用标记、
分区不足整卷失败且不落库、状态接口 by_section、幂等、30 分钟锁窗、
非 C 学科保持 20 题、Serializer 字段契约。
"""

import random
from datetime import date, timedelta

from django.test import TestCase

from apps.questions.c_paper_selection import (
    C_SUBJECT_NAME,
    PROFILE_NAME,
    TOTAL_SLOTS,
    classify_c_question,
    select_c_paper_questions,
)
from apps.questions.models import (
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    build_question_snapshot,
)
from apps.questions.paper_service import (
    PaperGenerationError,
    get_generation_status_by_subject,
    get_or_create_daily_paper,
)
from apps.questions.serializers import DailyPaperSerializer

PREFIX = "__TEST_6957_"
TARGET = date(2027, 3, 1)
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


def reading_fill(marker):
    return (
        "以下程序的输出结果是______。\n"
        "#include<stdio.h>\n"
        "int main(){ printf(\"%%d\\n\", %d); return 0; }"
    ) % marker


def reading_short(marker):
    return (
        "程序运行结果：______\n"
        "void main(){ int i=0; for(i=0;i<%d;i++) printf(\"*\"); }"
    ) % marker


def design_short(marker):
    return (
        "编写程序，从键盘输入 %d 个整数，统计其中正数的个数并输出结果。"
        "要求使用循环语句实现，并给出完整的主函数与必要注释。" % marker
    )


class CPaperStructureTests(TestCase):
    def setUp(self):
        self.target = TARGET
        self.c_subject = Subject.objects.create(name=C_SUBJECT_NAME)

    def _q(self, qtype, content, difficulty=2):
        if qtype == "single":
            answer = {"A": True}
        elif qtype == "judgment":
            answer = {"T": True}
        else:
            answer = {"text": "参考答案"}
        return Question.objects.create(
            subject=self.c_subject,
            content=f"{PREFIX}{content}",
            question_type=qtype,
            answer=answer,
            difficulty=difficulty,
            status="published",
            review_status="approved",
        )

    def _seed_pools(self, n_single=12, n_fill=12, n_reading=8, n_design=6):
        questions = []
        for i in range(n_single):
            questions.append(
                self._q("single", f"单选 {i}：以下关于 C 语言的叙述正确的是（ ）。")
            )
        for i in range(n_fill):
            questions.append(
                self._q("fill", f"填空 {i}：在 C 语言中，表达式 {i} 的值是______。")
            )
        for i in range(n_reading):
            maker = reading_fill if i % 2 == 0 else reading_short
            questions.append(
                self._q("fill" if i % 2 == 0 else "short_answer", maker(i + 1))
            )
        for i in range(n_design):
            questions.append(self._q("short_answer", design_short(i + 1)))
        return questions

    def _as_candidates(self, questions):
        return [
            {
                "id": q.pk,
                "content": q.content,
                "question_type": q.question_type,
                "difficulty": q.difficulty,
            }
            for q in questions
        ]

    def _paper_items(self, paper):
        return list(paper.items.order_by("order"))

    # 1. 分类规则：四类分区与排除项
    def test_01_classify_rules(self):
        cases = [
            ("single", "以下说法正确的是（ ）。", "single"),
            ("fill", "在 C 语言中，三目运算符是______。", "fill"),
            ("fill", "编程语言中，C 语言属于高级语言______。", "fill"),
            ("fill", reading_fill(3), "program_reading"),
            ("short_answer", reading_short(2), "program_reading"),
            ("short_answer", "阅读下列程序，该程序的功能是______。\n#include<stdio.h>\nint main(){return 0;}", "program_reading"),
            ("short_answer", "编写程序，输入 10 个整数并输出其中的最大值。", "program_design"),
            ("short_answer", "给定一个 5×5 矩阵，求两条对角线元素之和并输出结果，需给出完整程序。", "program_design"),
            ("short_answer", "编程语言是人与计算机交流的工具，请说明其分类与特点。", None),
            # 程序填空（代码 + 请填空）不进入卷面分区
            ("fill", "下面程序的功能是输出 1~10，请在空格处补充程序。\n#include<stdio.h>\nint main(){int i; for(i=1;i<=10;i++) printf(\"%d\",i);}", None),
            ("short_answer", "以下程序的功能是求和，请填空。\n#include<stdio.h>\nint main(){int s=0; return s;}", None),
            # 程序改错不进入卷面分区
            ("short_answer", "程序改错：以下程序有两处错误，请指出并改正。\n#include<stdio.h>\nint main(){ int a; return 0; }", None),
            ("fill", "指出下列程序中的错误并改正。\n#include<stdio.h>\nint main(){ return 0; }", None),
            # 误标为 short_answer 的概念填空（下划线 / 题干过短）
            ("short_answer", "变量 a 所占内存字节数是____。\nunion U { char st[4]; int i; long l; };", None),
            ("short_answer", "指针被用来表示内存单元的，则该变量称为", None),
            # 判断题不进入 C 结构化卷面
            ("judgment", "C 语言源程序的基本单位是函数。（ ）", None),
        ]
        for qtype, content, expected in cases:
            with self.subTest(qtype=qtype, content=content[:25]):
                self.assertEqual(classify_c_question(content, qtype), expected)

    # 2. 30 题配额与卷面顺序：10 单选 → 10 填空 → 6 程序阅读 → 4 程序设计
    def test_02_selection_quotas_and_order(self):
        questions = self._seed_pools()
        result = select_c_paper_questions(
            self._as_candidates(questions), set(), rng=random.Random(6957)
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["total_selected"], TOTAL_SLOTS)
        self.assertEqual(result["total_missing"], 0)
        self.assertEqual(result["total_reused"], 0)
        self.assertEqual(len(result["selected_ids"]), 30)
        self.assertEqual(len(set(result["selected_ids"])), 30)

        report = result["selection_report"]
        self.assertEqual(report["profile"], PROFILE_NAME)
        self.assertFalse(report["degraded"])
        self.assertEqual(report["total_slots"], 30)
        self.assertEqual(report["total_missing"], 0)
        self.assertEqual(
            [(s["key"], s["required"], s["selected"]) for s in report["sections"]],
            [
                ("single", 10, 10),
                ("fill", 10, 10),
                ("program_reading", 6, 6),
                ("program_design", 4, 4),
            ],
        )
        self.assertEqual([slot["slot"] for slot in report["slots"]], list(range(1, 31)))
        slot_types = [slot["question_type"] for slot in report["slots"]]
        self.assertEqual(slot_types[:10], ["single"] * 10)
        self.assertEqual(slot_types[10:20], ["fill"] * 10)
        self.assertEqual(len(slot_types[20:26]), 6)
        self.assertTrue(
            all(t in ("fill", "short_answer") for t in slot_types[20:26])
        )
        self.assertEqual(slot_types[26:], ["short_answer"] * 4)
        # 分区不混：每个分区只从本分区候选池取题
        by_id = {q.pk: q for q in questions}
        for slot in report["slots"]:
            content = by_id[slot["question_id"]].content
            if slot["section"] == "single":
                self.assertIn("单选", content)
            elif slot["section"] == "fill":
                self.assertIn("填空", content)
            elif slot["section"] == "program_reading":
                self.assertTrue("输出结果" in content or "运行结果" in content)
            else:
                self.assertIn("编写程序", content)
        self.assertEqual(result["by_section"]["single"]["target"], 10)
        self.assertEqual(result["by_section"]["program_reading"]["target"], 6)

    # 3. 近 30 天优先未用题；不足时才复用并标记 reused
    def test_03_fresh_first_then_reused(self):
        questions = self._seed_pools(n_single=10, n_fill=12, n_reading=8, n_design=6)
        singles = [q for q in questions if "单选" in q.content]
        used_ids = {singles[0].pk, singles[1].pk, singles[2].pk}
        result = select_c_paper_questions(
            self._as_candidates(questions), used_ids, rng=random.Random(1)
        )
        self.assertTrue(result["ok"])
        section = next(
            s for s in result["selection_report"]["sections"] if s["key"] == "single"
        )
        self.assertEqual(section["fresh_candidates"], 7)
        self.assertEqual(section["history_candidates"], 3)
        self.assertEqual(section["reused"], 3)
        self.assertEqual(section["selected"], 10)
        single_slots = [s for s in section["slots"] if not s["missing"]]
        reused_slots = [s for s in single_slots if s["reused"]]
        self.assertEqual(len(reused_slots), 3)
        self.assertEqual(
            {s["question_id"] for s in single_slots}, {q.pk for q in singles}
        )
        # 其他分区没有已用题，不应出现复用
        for item in result["selection_report"]["sections"]:
            if item["key"] != "single":
                self.assertEqual(item["reused"], 0)
        self.assertEqual(result["total_reused"], 3)

    # 4. 分区不足：整卷 ok=False、如实上报缺题、不用别区题目凑数
    def test_04_missing_section_reports_not_ok_without_borrowing(self):
        questions = self._seed_pools(n_single=9, n_fill=12, n_reading=8, n_design=6)
        result = select_c_paper_questions(
            self._as_candidates(questions), set(), rng=random.Random(2)
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["total_selected"], 29)
        self.assertEqual(result["total_missing"], 1)
        self.assertIn("单选 1 题", result["message"])
        report = result["selection_report"]
        self.assertTrue(report["degraded"])
        section = next(
            s for s in report["sections"] if s["key"] == "single"
        )
        self.assertEqual(section["selected"], 9)
        self.assertEqual(section["missing"], 1)
        missing_slots = [s for s in section["slots"] if s["missing"]]
        self.assertEqual(len(missing_slots), 1)
        self.assertIsNone(missing_slots[0]["question_id"])
        self.assertTrue(missing_slots[0]["missing_reason"])
        # 其余分区仍按各自配额抽满，不跨区借题
        self.assertEqual(
            [(s["key"], s["selected"]) for s in report["sections"]],
            [
                ("single", 9),
                ("fill", 10),
                ("program_reading", 6),
                ("program_design", 4),
            ],
        )

    # 5. 空分区：程序设计 0 题 → 缺 4 题
    def test_05_empty_section_missing_full_quota(self):
        questions = self._seed_pools(n_single=12, n_fill=12, n_reading=8, n_design=0)
        result = select_c_paper_questions(
            self._as_candidates(questions), set(), rng=random.Random(3)
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["total_missing"], 4)
        design = next(
            s
            for s in result["selection_report"]["sections"]
            if s["key"] == "program_design"
        )
        self.assertEqual(design["available"], 0)
        self.assertEqual(design["selected"], 0)
        self.assertEqual(design["missing"], 4)
        self.assertEqual(len(design["slots"]), 4)
        self.assertTrue(all(slot["missing"] for slot in design["slots"]))

    # 6. 端到端：生成 C 日常卷 30 题，快照顺序/题型/锁窗/DailyPaper 字段正确
    def test_06_end_to_end_daily_paper_generation(self):
        questions = self._seed_pools()
        paper, created = get_or_create_daily_paper(
            self.target, subject=self.c_subject, rng=random.Random(6957)
        )
        self.assertTrue(created)
        self.assertEqual(paper.subject, self.c_subject)
        self.assertEqual(paper.source, DailyPaper.SOURCE_DAILY)
        self.assertEqual(paper.question_count, 30)
        self.assertEqual(paper.items.count(), 30)
        self.assertEqual(
            paper.answer_unlock_at, paper.generated_at + timedelta(minutes=30)
        )
        report = paper.selection_report
        self.assertEqual(report["profile"], PROFILE_NAME)
        self.assertTrue(report["ok"])
        self.assertEqual(report["total_slots"], 30)
        self.assertEqual(report["total_selected"], 30)
        self.assertEqual(report["total_missing"], 0)
        self.assertEqual(report["total_reused"], 0)
        self.assertEqual(
            [(s["key"], s["required"], s["selected"]) for s in report["sections"]],
            [
                ("single", 10, 10),
                ("fill", 10, 10),
                ("program_reading", 6, 6),
                ("program_design", 4, 4),
            ],
        )
        self.assertEqual(report["by_section"]["program_design"]["selected"], 4)
        items = self._paper_items(paper)
        self.assertEqual([i.order for i in items], list(range(30)))
        item_types = [i.snapshot["question_type"] for i in items]
        self.assertEqual(item_types[:10], ["single"] * 10)
        self.assertEqual(item_types[10:20], ["fill"] * 10)
        self.assertTrue(
            all(t in ("fill", "short_answer") for t in item_types[20:26])
        )
        self.assertEqual(item_types[26:], ["short_answer"] * 4)
        self.assertTrue(
            "输出结果" in items[20].snapshot["content"]
            or "运行结果" in items[20].snapshot["content"]
        )
        self.assertIn("编写程序", items[26].snapshot["content"])
        for item, slot in zip(items, report["slots"]):
            self.assertEqual(item.question_id, slot["question_id"])
            self.assertEqual(item.snapshot["question_type"], slot["question_type"])
            self.assertEqual(item.difficulty, slot["difficulty"])
        self.assertEqual(len({item.question_id for item in items}), 30)

    # 7. 不足时抛错且不落库（不留半份试卷）
    def test_07_insufficient_raises_and_leaves_no_paper(self):
        questions = self._seed_pools(n_single=12, n_fill=12, n_reading=3, n_design=6)
        with self.assertRaises(PaperGenerationError) as ctx:
            get_or_create_daily_paper(
                self.target, subject=self.c_subject, rng=random.Random(1)
            )
        self.assertEqual(ctx.exception.code, "INSUFFICIENT_QUESTIONS")
        self.assertIn("程序阅读 3 题", ctx.exception.message)
        self.assertFalse(ctx.exception.report.get("ok"))
        self.assertEqual(
            DailyPaper.objects.filter(
                paper_date=self.target, subject=self.c_subject
            ).count(),
            0,
        )
        self.assertEqual(PaperQuestion.objects.count(), 0)

    # 8. 状态接口：可出卷时 by_section 给出配额与可用量
    def test_08_status_reports_by_section(self):
        self._seed_pools()
        statuses = get_generation_status_by_subject(self.target)
        item = next(s for s in statuses if s["subject_id"] == self.c_subject.pk)
        self.assertTrue(item["can_generate"])
        self.assertFalse(item["has_paper"])
        self.assertEqual(item["reason"], "")
        self.assertEqual(item["available"], 38)
        by_section = item["by_section"]
        self.assertEqual(
            {key: value["target"] for key, value in by_section.items()},
            {"single": 10, "fill": 10, "program_reading": 6, "program_design": 4},
        )
        self.assertEqual(by_section["single"]["fresh_candidates"], 12)
        self.assertEqual(by_section["program_design"]["available"], 6)
        self.assertEqual(by_section["program_reading"]["available"], 8)

        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.c_subject, rng=random.Random(6957)
        )
        statuses = get_generation_status_by_subject(self.target)
        item = next(s for s in statuses if s["subject_id"] == self.c_subject.pk)
        self.assertTrue(item["has_paper"])
        self.assertEqual(item["paper_id"], paper.pk)

    # 9. 状态接口：分区不足时 can_generate=False 并给出明确原因
    def test_09_status_reports_insufficient_section(self):
        self._seed_pools(n_single=12, n_fill=12, n_reading=8, n_design=2)
        item = next(
            s
            for s in get_generation_status_by_subject(self.target)
            if s["subject_id"] == self.c_subject.pk
        )
        self.assertFalse(item["can_generate"])
        self.assertIn("程序设计 2 题", item["reason"])
        self.assertEqual(item["by_section"]["program_design"]["selected"], 2)
        self.assertEqual(item["by_section"]["program_design"]["missing"], 2)

    # 10. 幂等：同一天重复生成返回原卷，不重复写题
    def test_10_same_day_idempotent(self):
        self._seed_pools()
        first, created_first = get_or_create_daily_paper(
            self.target, subject=self.c_subject, rng=random.Random(1)
        )
        second, created_second = get_or_create_daily_paper(
            self.target, subject=self.c_subject, rng=random.Random(2)
        )
        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.items.count(), 30)
        self.assertEqual(
            DailyPaper.objects.filter(
                paper_date=self.target, subject=self.c_subject
            ).count(),
            1,
        )

    # 11. Serializer 字段契约不变（含 selection_report）
    def test_11_serializer_fields_unchanged(self):
        self._seed_pools()
        paper, _ = get_or_create_daily_paper(
            self.target, subject=self.c_subject, rng=random.Random(6957)
        )
        data = DailyPaperSerializer(paper).data
        self.assertEqual(set(data.keys()), SERIALIZER_FIELDS)
        self.assertEqual(data["question_count"], 30)
        self.assertEqual(len(data["items"]), 30)
        self.assertEqual(data["selection_report"]["profile"], PROFILE_NAME)
        self.assertEqual(data["subject_name"], C_SUBJECT_NAME)

    # 12. 非 C 学科保持默认 6/10/4=20 题
    def test_12_other_subject_keeps_20_questions(self):
        other = Subject.objects.create(name="其他学科")
        for i in range(20):
            difficulty = 1 if i < 6 else 2 if i < 16 else 3
            Question.objects.create(
                subject=other,
                content=f"{PREFIX}其他 {i}",
                question_type="single",
                answer={"A": True},
                difficulty=difficulty,
                status="published",
                review_status="approved",
            )
        paper, created = get_or_create_daily_paper(
            self.target, subject=other, rng=random.Random(1)
        )
        self.assertTrue(created)
        self.assertEqual(paper.question_count, 20)
        self.assertEqual(paper.items.count(), 20)
        self.assertNotIn("profile", paper.selection_report)
        self.assertNotIn("sections", paper.selection_report)
