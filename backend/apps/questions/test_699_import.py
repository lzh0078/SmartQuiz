"""6.9.9 JSONL 题库导入管道测试（9 项）。

全部走 Django 独立测试库，不动 db.sqlite3；临时 JSONL 建在
_work/_test_tmp/ 下（系统 TEMP 在本环境不可写）。
"""

import json
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from apps.questions.management.commands.import_questions import normalize_question_key
from apps.questions.models import ImportBatch, KnowledgePoint, Question, Subject

_MISSING = object()


def make_row(subject="C程序设计", seq=1, question_type="single", content="1. 单选题（ ）",
             answer=None, options=None, content_latex="", explanation=""):
    if answer is _MISSING:
        pass
    elif answer is None:
        answer = {"A": True}
    row = {
        "subject": subject,
        "source_file": "unit_test.pdf",
        "answer_source_file": "unit_test_answer.pdf",
        "page_from": 1,
        "page_to": 1,
        "seq": seq,
        "question_type": question_type,
        "content": content,
        "content_latex": content_latex,
        "options": options if options is not None else [
            {"label": "A", "content": "甲", "content_latex": ""},
            {"label": "B", "content": "乙", "content_latex": ""},
        ],
        "explanation": explanation,
        "ocr_confidence": "high",
        "needs_manual_fix": [],
        "raw_ocr_snippet": content,
        "answer_page": 1,
    }
    if answer is not _MISSING:
        row["answer"] = json.dumps(answer, ensure_ascii=False)
    return row


class ImportQuestionsTests(TestCase):
    def setUp(self):
        # 固定文件名覆盖写入：本环境 unlink 会被安全钩子拦截，测试不删文件。
        base = Path(settings.BASE_DIR).parent / "_work" / "_test_tmp"
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / "import_questions_699.jsonl"

    def write_rows(self, rows, name="input.jsonl"):
        self.path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )
        return self.path

    def run_import(self, path, **kwargs):
        out = StringIO()
        call_command("import_questions", file=str(path), batch_name="6.9.9 单测",
                     stdout=out, stderr=StringIO(), **kwargs)
        return out.getvalue()

    # 1. 三种题型导入：题目/选项/答案结构/审核状态
    def test_01_three_types_imported(self):
        rows = [
            make_row(seq=1, question_type="single", content="1. 算法特点（ ）",
                     answer={"B": True}),
            make_row(seq=2, question_type="fill", content="2. 填空______",
                     answer={"text": "main 函数"}, options=[]),
            make_row(seq=3, question_type="judgment", content="3. 判断（ ）",
                     answer={"F": True}, options=[
                         {"label": "T", "content": "正确", "content_latex": ""},
                         {"label": "F", "content": "错误", "content_latex": ""},
                     ]),
        ]
        self.run_import(self.write_rows(rows))
        self.assertEqual(Question.objects.count(), 3)
        self.assertEqual(list(Question.objects.values_list("question_type", flat=True)),
                         ["single", "fill", "judgment"])
        questions = list(Question.objects.all())
        self.assertEqual(questions[0].answer, {"B": True})
        self.assertEqual(questions[1].answer, {"text": "main 函数"})
        self.assertEqual(questions[2].answer, {"F": True})
        self.assertEqual([q.options.count() for q in questions], [2, 0, 2])
        self.assertEqual(list(questions[0].options.values_list("label", flat=True)), ["A", "B"])
        self.assertTrue(all(q.review_status == "needs_review" for q in questions))
        batch = ImportBatch.objects.get()
        self.assertEqual(batch.status, "success")
        self.assertEqual((batch.total_rows, batch.success_count, batch.duplicate_count,
                          batch.failed_count), (3, 3, 0, 0))
        self.assertEqual(batch.report["summary"]["status"], "success")

    # 2. 幂等：同文件第二次全部判重
    def test_02_idempotent_rerun(self):
        path = self.write_rows([
            make_row(seq=1, content="1. 题目甲（ ）"),
            make_row(seq=2, content="2. 题目乙（ ）"),
            make_row(seq=3, content="3. 题目丙（ ）"),
        ])
        self.run_import(path)
        output = self.run_import(path)
        self.assertEqual(Question.objects.count(), 3)
        self.assertEqual(ImportBatch.objects.count(), 2)
        batch = ImportBatch.objects.order_by("-id").first()
        self.assertEqual((batch.success_count, batch.duplicate_count), (0, 3))
        self.assertIn("duplicate=3", output)

    # 3. dry-run 不写任何数据
    def test_03_dry_run_writes_nothing(self):
        path = self.write_rows([
            make_row(seq=1, content="1. 反函数定义域（ ）", explanation="反函数的定义域"),
            make_row(seq=2, content="2. 题目乙（ ）", question_type="fill",
                     answer={"text": "x"}, options=[]),
        ])
        output = self.run_import(path, dry_run=True)
        self.assertEqual(Question.objects.count(), 0)
        self.assertEqual(Subject.objects.count(), 0)
        self.assertEqual(KnowledgePoint.objects.count(), 0)
        self.assertEqual(ImportBatch.objects.count(), 0)
        self.assertIn("[DRY-RUN] 未写入任何数据", output)
        self.assertIn("规则命中", output)

    # 4. LaTeX 题干优先，原题入溯源
    def test_04_latex_content_stored(self):
        row = make_row(subject="数学", seq=1, question_type="fill",
                       content="1. 求函数定义域", content_latex=r"1. 求 $y=\sqrt{x}$ 的定义域",
                       answer={"text": "x≥0"}, options=[], explanation="由根式得定义域")
        self.run_import(self.write_rows([row]))
        question = Question.objects.get()
        self.assertEqual(question.content, row["content_latex"])
        report = ImportBatch.objects.get().report["items"][0]
        self.assertEqual(report["original_content"], row["content"])
        self.assertEqual(report["source_file"], "unit_test.pdf")
        self.assertEqual(report["seq"], 1)
        self.assertEqual(report["ocr_confidence"], "high")

    # 5. 单题缺答案：partial，其余成功
    def test_05_missing_answer_is_partial(self):
        rows = [
            make_row(seq=1, content="1. 题目甲（ ）"),
            make_row(seq=2, content="2. 缺答案（ ）", answer=_MISSING),
            make_row(seq=3, content="3. 题目丙（ ）"),
        ]
        self.run_import(self.write_rows(rows))
        batch = ImportBatch.objects.get()
        self.assertEqual(Question.objects.count(), 2)
        self.assertEqual((batch.success_count, batch.failed_count), (2, 1))
        self.assertEqual(batch.status, "partial")
        failed = [i for i in batch.report["items"] if i.get("status") == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("answer", failed[0]["reason"])

    # 6. 归一化去重单测
    def test_06_normalize_key(self):
        self.assertEqual(normalize_question_key(" 1. 以下 不属于 "),
                         normalize_question_key("1.以下不属于"))
        path = self.write_rows([
            make_row(seq=1, content=" 1. 以下 不属于 （ ）"),
            make_row(seq=2, content="1.以下不属于（ ）"),
        ])
        self.run_import(path)
        batch = ImportBatch.objects.get()
        self.assertEqual((batch.success_count, batch.duplicate_count), (1, 1))
        self.assertEqual(Question.objects.count(), 1)

    # 7. 知识点自动创建 + 复用不重复
    def test_07_kp_auto_create_and_reuse(self):
        row = make_row(subject="数学", seq=1, question_type="fill",
                       content="1. 求反函数", answer={"text": "y"}, options=[],
                       explanation="反函数的求法：先解出 x")
        path = self.write_rows([row])
        self.run_import(path)
        self.assertEqual(KnowledgePoint.objects.count(), 1)
        kp = KnowledgePoint.objects.get()
        self.assertEqual(kp.name, "反函数")
        question = Question.objects.get()
        self.assertEqual(list(question.knowledge_points.values_list("name", flat=True)), ["反函数"])
        batch = ImportBatch.objects.get()
        self.assertEqual(batch.report["summary"]["kp_created"], 1)
        self.assertEqual(batch.report["items"][0]["kp_rule_hits"]["反函数"], 1)
        self.run_import(path)
        self.assertEqual(KnowledgePoint.objects.count(), 1)
        self.assertEqual(Question.objects.count(), 1)

    # 8. 知识点上限 3 条，按命中数→priority 排序
    def test_08_kp_limit_and_order(self):
        row = make_row(
            subject="数学", seq=1, question_type="fill",
            content="1. 反函数 定义域 值域 指数 对数 三角 周期 极限 连续 导数 积分",
            answer={"text": "x"}, options=[], explanation="",
        )
        self.run_import(self.write_rows([row]))
        names = list(Question.objects.get().knowledge_points.values_list("name", flat=True))
        self.assertEqual(len(names), 3)
        self.assertEqual(names, ["函数定义域与值域", "指数函数与对数函数", "三角函数"])

    # 9. 未命中规则留空并计入 no_kp
    def test_09_no_kp_left_blank(self):
        row = make_row(seq=1, content="1. 完全无关的一段文字（ ）", explanation="")
        output = self.run_import(self.write_rows([row]))
        question = Question.objects.get()
        self.assertEqual(question.knowledge_points.count(), 0)
        batch = ImportBatch.objects.get()
        self.assertEqual(batch.report["summary"]["no_kp"], 1)
        self.assertEqual(batch.report["items"][0]["knowledge_points"], [])
        self.assertIn("未挂知识点的题", output)

    # 10. 6.9.11-A：100 题在 --chunk-size 10 下完整导入（大事务缺陷回归）
    def test_10_chunked_100_rows_all_imported(self):
        rows = [
            make_row(seq=i, content=f"{i:03d}. 按批导入第{i}题（ ）")
            for i in range(1, 101)
        ]
        output = self.run_import(self.write_rows(rows), chunk_size=10)
        self.assertEqual(Question.objects.count(), 100)
        batch = ImportBatch.objects.get()
        self.assertEqual((batch.total_rows, batch.success_count, batch.failed_count),
                         (100, 100, 0))
        self.assertEqual(batch.status, "success")
        self.assertIn("success=100", output)

    # 11. 6.9.11-A：某批中格式错误题只记失败，其余批次成功，status=partial
    def test_11_chunked_format_error_partial(self):
        rows = [
            make_row(seq=i, content=f"{i:03d}. 格式错误回归第{i}题（ ）")
            for i in range(1, 41)
        ]
        rows[15] = make_row(seq=16, content="016. 缺答案（ ）", answer=_MISSING)
        self.run_import(self.write_rows(rows), chunk_size=10)
        self.assertEqual(Question.objects.count(), 39)
        batch = ImportBatch.objects.get()
        self.assertEqual((batch.total_rows, batch.success_count, batch.failed_count),
                         (40, 39, 1))
        self.assertEqual(batch.status, "partial")
        failed = [i for i in batch.report["items"] if i.get("status") == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["line_no"], 16)
        self.assertIn("answer", failed[0]["reason"])

    # 12. 6.9.11-A：按批导入后重复导入仍全部判重
    def test_12_chunked_rerun_duplicate_all(self):
        rows = [
            make_row(seq=i, content=f"{i:03d}. 幂等回归第{i}题（ ）")
            for i in range(1, 101)
        ]
        path = self.write_rows(rows)
        self.run_import(path, chunk_size=10)
        output = self.run_import(path, chunk_size=10)
        self.assertEqual(Question.objects.count(), 100)
        batch = ImportBatch.objects.order_by("-id").first()
        self.assertEqual((batch.success_count, batch.duplicate_count), (0, 100))
        self.assertIn("duplicate=100", output)

    # 13. 6.9.11-A：某批写库抛错整体回滚该批，已成功批次保留（status=partial）
    def test_13_chunk_write_failure_keeps_prior_chunks(self):
        from unittest import mock

        rows = [
            make_row(seq=i, content=f"{i:03d}. 批次失败回归第{i}题（ ）")
            for i in range(1, 41)
        ]
        rows[15] = make_row(seq=16, content="016. 触及模拟写入失败（ ）")
        path = self.write_rows(rows)
        original_save = Question.save

        def flaky_save(self, *args, **kwargs):
            if "模拟写入失败" in (self.content or ""):
                raise RuntimeError("模拟批次写入失败")
            return original_save(self, *args, **kwargs)

        with mock.patch.object(Question, "save", flaky_save):
            output = self.run_import(path, chunk_size=10)

        # 第 2 批（行 11-20）整体回滚，其余 3 批 30 题保留
        self.assertEqual(Question.objects.count(), 30)
        batch = ImportBatch.objects.get()
        self.assertEqual((batch.total_rows, batch.success_count, batch.failed_count),
                         (40, 30, 10))
        self.assertEqual(batch.status, "partial")
        failed = [i for i in batch.report["items"] if i.get("status") == "failed"]
        self.assertEqual(len(failed), 10)
        self.assertTrue(all("批次写入失败" in i["reason"] for i in failed))
        self.assertIn("批次写入失败", output)
