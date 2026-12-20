"""6.9.54 近似题查重（指纹骨架 + 倒排索引）测试。

覆盖：
  - 归一化/骨架：LaTeX 与纯文本等价、题号与标点无关、数学符号保留；
  - 答案比较：same / near / diff，空答案视为一致；
  - 相似度预筛与直接 ratio 结果一致；
  - 倒排索引 query：相似度降序、top 截断、同批来源 origin=batch + line_no；
  - 题库只读扫描 scan_near_duplicates：完全重复/高度相似/答案冲突、只读、参数校验、筛选；
  - 管理命令 find_near_duplicates：汇总输出、JSON 导出、空库、非法参数；
  - 导入集成：校验提示已有题/同批题、精确重复不重复提示、正式导入批次 report 留痕、
    near_check=False 可关闭、API/CLI 输出字段与文案。
"""

import io
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient
from django.core.files.uploadedfile import SimpleUploadedFile

from .duplication_service import (
    ANSWER_STATUS_DIFF,
    ANSWER_STATUS_NEAR,
    ANSWER_STATUS_SAME,
    NearDuplicateIndex,
    _compare_answer,
    _skeleton_similarity,
    answer_skeleton,
    answer_text,
    content_skeleton,
    normalize_for_similarity,
    question_skeleton,
    scan_near_duplicates,
)
from .import_service import _prepare_rows, apply_import, execute_import, preview_import
from .models import Question, QuestionOption, Subject

User = get_user_model()
PASSWORD = "NearDup_6954_Zx!"
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"


class NearDuplicateUtilTests(SimpleTestCase):
    def test_latex_and_plain_text_give_same_skeleton(self):
        plain = "计算定积分 ∫_0^1 x^2 dx"
        latex = r"计算定积分 $\int_{0}^{1} x^{2}\,dx$"
        self.assertEqual(content_skeleton(plain), content_skeleton(latex))
        self.assertEqual(content_skeleton(plain), "计算定积分∫01x2dx")

    def test_normalize_ignores_numbering_punctuation_and_whitespace(self):
        self.assertEqual(
            normalize_for_similarity("12. 下列说法，正确的是（ ）"),
            normalize_for_similarity("下列说法,正确的是()"),
        )
        self.assertEqual(content_skeleton("1、已知 a = 3，求 a + 1"), "已知a=3求a+1")

    def test_skeleton_keeps_math_symbols_that_change_meaning(self):
        # ∩ / ∪ / % / ! 不能被当标点丢掉，否则会误判为同一道题
        self.assertNotEqual(content_skeleton("则 A∩B 等于"), content_skeleton("则 A∪B 等于"))
        self.assertNotEqual(content_skeleton("浓度为 50%"), content_skeleton("浓度为 5%"))
        self.assertNotEqual(content_skeleton("5! 的值"), content_skeleton("5 的值"))

    def test_question_skeleton_includes_options(self):
        a = question_skeleton("下列正确的是", [{"label": "A", "content": "甲"}])
        b = question_skeleton("下列正确的是", [{"label": "A", "content": "乙"}])
        self.assertNotEqual(a, b)
        self.assertEqual(
            a,
            question_skeleton("下列正确的是", [("A", "甲")]),
        )

    def test_answer_text_and_skeleton_variants(self):
        self.assertEqual(answer_text({"text": "1/3"}), "1/3")
        self.assertEqual(answer_text({"A": True, "B": False}), "A")
        self.assertIn("自评", answer_text({"self_correct": True}))
        self.assertEqual(answer_skeleton({"text": "1 / 3"}), "1/3")
        self.assertEqual(answer_skeleton({"text": "1/3"}), "1/3")
        self.assertEqual(answer_skeleton(None), "")

    def test_compare_answer_status(self):
        self.assertEqual(_compare_answer("13", "13"), (1.0, ANSWER_STATUS_SAME))
        self.assertEqual(_compare_answer("", ""), (1.0, ANSWER_STATUS_SAME))
        self.assertEqual(_compare_answer("13", ""), (0.0, ANSWER_STATUS_DIFF))
        ratio, status = _compare_answer("1234", "1235")
        self.assertEqual(status, ANSWER_STATUS_NEAR)
        self.assertTrue(0.6 <= ratio < 1.0)
        self.assertEqual(_compare_answer("abc", "xyz"), (0.0, ANSWER_STATUS_DIFF))

    def test_similarity_prefilter_matches_direct_ratio(self):
        import difflib

        pairs = [
            ("计算定积分∫01x2dx", "计算定积分∫01x3dx"),
            ("已知函数fxx2+2x", "已知函数fxx2+3x"),
            ("已知函数fxx2+2x", "下列哪个选项正确"),
            ("", "abc"),
        ]
        for a, b in pairs:
            direct = difflib.SequenceMatcher(None, a, b).ratio()
            for threshold in (0.6, 0.8, 0.9, 0.95):
                got = _skeleton_similarity(a, b, threshold)
                if direct >= threshold:
                    self.assertIsNotNone(got, (a, b, threshold))
                    self.assertAlmostEqual(got, direct, places=6)
                else:
                    self.assertIsNone(got, (a, b, threshold))

    def test_index_query_ranks_and_marks_batch_origin(self):
        index = NearDuplicateIndex(threshold=0.9)
        base = content_skeleton("计算定积分 ∫_0^1 x^2 dx")
        index.add(
            101, base, answer_skeleton({"text": "1/3"}),
            meta={"content": "计算定积分 ∫_0^1 x^2 dx", "origin": "bank", "subject_name": "数学"},
        )
        index.add(
            "line:1", content_skeleton("计算定积分 ∫_0^1 x^3 dx"),
            answer_skeleton({"text": "1/4"}),
            meta={"content": "x^3", "origin": "batch", "line_no": 1, "subject_name": "数学"},
        )
        matches = index.query(
            content_skeleton("计算定积分 ∫_0^1 x^3 dx"),
            answer_skeleton=answer_skeleton({"text": "1/4"}),
            top=5,
        )
        # 完全一致（本批第 1 行）排最前，且答案一致
        self.assertEqual(matches[0]["question_id"], "line:1")
        self.assertTrue(matches[0]["content_identical"])
        self.assertEqual(matches[0]["origin"], "batch")
        self.assertEqual(matches[0]["line_no"], 1)
        self.assertEqual(matches[0]["answer_status"], ANSWER_STATUS_SAME)
        # 题库存量题：相似但非完全一致，答案不同
        self.assertEqual(matches[1]["question_id"], 101)
        self.assertFalse(matches[1]["content_identical"])
        self.assertEqual(matches[1]["answer_status"], ANSWER_STATUS_NEAR)
        self.assertEqual(len(index.query(base, top=1)), 1)
        self.assertEqual(index.query("", top=3), [])
        self.assertEqual(index.query(content_skeleton("完全无关的题目"), top=3), [])


class NearDuplicateScanTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name="数学")
        self.other_subject = Subject.objects.create(name="C程序设计")

    def _q(self, content, answer=None, *, question_type="fill", options=None,
           subject=None, status="published", review_status="approved"):
        question = Question.objects.create(
            subject=subject or self.subject,
            content=content,
            question_type=question_type,
            answer=answer if answer is not None else {"text": "1"},
            explanation="解析",
            status=status,
            review_status=review_status,
        )
        for index, option in enumerate(options or []):
            QuestionOption.objects.create(
                question=question, label=option[0], content=option[1], sort_order=index,
            )
        return question

    def test_scan_detects_identical_similar_and_answer_conflict(self):
        q1 = self._q("计算定积分 ∫_0^1 x^2 dx", {"text": "1/3"})
        q2 = self._q(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", {"text": "1/4"})
        q3 = self._q("计算定积分 ∫_0^1 x^3 dx", {"text": "7"})
        self._q("下列哪个不是编程语言", {"text": "Python"})

        result = scan_near_duplicates(0.9)
        self.assertEqual(result["threshold"], 0.9)
        self.assertEqual(result["total_questions"], 4)
        self.assertEqual(result["identical_count"], 1)
        self.assertEqual(result["similar_count"], 2)
        self.assertEqual(result["answer_conflict_count"], 1)

        identical = result["identical_pairs"][0]
        self.assertEqual({identical["a"]["id"], identical["b"]["id"]}, {q1.pk, q2.pk})
        self.assertTrue(identical["content_identical"])
        self.assertEqual(identical["answer_status"], ANSWER_STATUS_NEAR)

        similar_pairs = {
            frozenset((p["a"]["id"], p["b"]["id"])): p for p in result["similar_pairs"]
        }
        self.assertEqual(set(similar_pairs), {frozenset((q1.pk, q3.pk)), frozenset((q2.pk, q3.pk))})
        for pair in similar_pairs.values():
            self.assertFalse(pair["content_identical"])
            self.assertTrue(0.9 <= pair["similarity"] < 1.0)
            self.assertEqual(pair["answer_status"], ANSWER_STATUS_DIFF)

    def test_scan_is_read_only(self):
        self._q("计算定积分 ∫_0^1 x^2 dx", {"text": "1/3"})
        self._q(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", {"text": "1/3"})
        before = list(
            Question.objects.order_by("id").values_list(
                "id", "content", "answer", "status", "review_status",
            )
        )
        options_before = list(
            QuestionOption.objects.order_by("id").values_list("id", "content")
        )
        scan_near_duplicates(0.9)
        after = list(
            Question.objects.order_by("id").values_list(
                "id", "content", "answer", "status", "review_status",
            )
        )
        self.assertEqual(before, after)
        self.assertEqual(
            options_before,
            list(QuestionOption.objects.order_by("id").values_list("id", "content")),
        )

    def test_scan_threshold_validation(self):
        for bad in (0.49, 1.01, -1, 2):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    scan_near_duplicates(bad)
        self.assertEqual(scan_near_duplicates(0.5)["identical_count"], 0)
        self.assertEqual(scan_near_duplicates(1.0)["similar_count"], 0)

    def test_scan_filters_subject_and_published(self):
        self._q("计算定积分 ∫_0^1 x^2 dx", status="draft")
        self._q(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", status="draft")
        self.assertEqual(scan_near_duplicates(0.9)["identical_count"], 1)
        self.assertEqual(
            scan_near_duplicates(0.9, published_only=True)["identical_count"], 0
        )
        self.assertEqual(
            scan_near_duplicates(0.9, subject_id=self.subject.pk)["identical_count"], 1
        )
        self.assertEqual(
            scan_near_duplicates(0.9, subject_id=self.other_subject.pk)["total_questions"], 0
        )

    def test_options_are_part_of_skeleton(self):
        stem = "下列关于进程的说法正确的是"
        options_a = [("A", "进程是资源分配的基本单位"), ("B", "线程不能共享内存")]
        options_b = [("A", "进程是资源分配的基本单位"), ("B", "线程可以共享内存")]
        q1 = self._q(stem, {"A": True}, question_type="single", options=options_a)
        q2 = self._q(stem, {"A": True}, question_type="single", options=options_b)
        result = scan_near_duplicates(0.99)
        # 选项不同（“不能” vs “可以”）不应被判为完全重复或高度相似
        pairs = {
            frozenset((p["a"]["id"], p["b"]["id"]))
            for p in result["identical_pairs"] + result["similar_pairs"]
        }
        self.assertNotIn(frozenset((q1.pk, q2.pk)), pairs)


class NearDuplicateCommandTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name="数学")
        self.tmp = Path(__file__).resolve().parents[3] / "_work" / "_test_tmp"
        self.tmp.mkdir(parents=True, exist_ok=True)

    def _q(self, content, answer):
        return Question.objects.create(
            subject=self.subject, content=content, question_type="fill",
            answer={"text": answer}, explanation="解析",
            status="published", review_status="approved",
        )

    def test_command_prints_summary_and_writes_json(self):
        self._q("计算定积分 ∫_0^1 x^2 dx", "1/3")
        self._q(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", "1/4")
        out = io.StringIO()
        json_path = self.tmp / "near_cmd_6954.json"
        call_command("find_near_duplicates", "--limit", "5", "--json-out", str(json_path), stdout=out)
        text = out.getvalue()
        self.assertIn("=== 近似题查重（只读）===", text)
        self.assertIn("阈值=0.9", text)
        self.assertIn("扫描题目=2", text)
        self.assertIn("完全重复=1 对", text)
        self.assertIn("其中答案不一致=1 对", text)
        self.assertIn("完全重复（题面骨架一致）", text)
        self.assertIn("答案", text)
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["identical_count"], 1)
        self.assertEqual(len(payload["identical_pairs"]), 1)

    def test_command_empty_bank_and_invalid_args(self):
        out = io.StringIO()
        call_command("find_near_duplicates", stdout=out)
        self.assertIn("未发现近似题", out.getvalue())
        with self.assertRaises(CommandError):
            call_command("find_near_duplicates", "--threshold", "0.2", stdout=io.StringIO())
        with self.assertRaises(CommandError):
            call_command("find_near_duplicates", "--limit", "0", stdout=io.StringIO())


class ImportNearCheckTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="near_admin", password=PASSWORD, is_staff=True, is_superuser=True
        )
        self.subject = Subject.objects.create(name="数学")
        self.tmp = Path(__file__).resolve().parents[3] / "_work" / "_test_tmp"
        self.tmp.mkdir(parents=True, exist_ok=True)

    def _bank(self, content="计算定积分 ∫_0^1 x^2 dx", answer="1/3"):
        return Question.objects.create(
            subject=self.subject, content=content, question_type="fill",
            answer={"text": answer}, explanation="解析",
            status="published", review_status="approved",
        )

    def _row(self, content, answer="1/3", seq=1):
        return {
            "subject": "数学",
            "seq": seq,
            "question_type": "fill",
            "content": content,
            "answer": {"text": answer},
            "explanation": "解析",
        }

    def test_preview_flags_near_duplicate_of_existing_bank_without_writes(self):
        bank = self._bank()
        rows = [self._row(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", "1/4", seq=1)]
        stats = preview_import(rows, self.subject, self.admin)
        self.assertEqual(stats["ok"], 1)
        self.assertEqual(stats["duplicate"], 0)
        self.assertEqual(stats["near_duplicate"], 1)
        self.assertEqual(len(stats["near_duplicates"]), 1)
        row = stats["near_duplicates"][0]
        self.assertEqual(row["line"], 1)
        self.assertEqual(row["question_id"], bank.pk)
        self.assertEqual(row["origin"], "bank")
        self.assertIsNone(row["match_line"])
        self.assertTrue(row["content_identical"])
        self.assertEqual(row["similarity"], 1.0)
        self.assertEqual(row["answer_status"], ANSWER_STATUS_NEAR)
        self.assertIn("计算定积分", row["match_content"])
        self.assertEqual(Question.objects.count(), 1)

    def test_preview_flags_similar_but_not_identical(self):
        bank = self._bank()
        rows = [self._row("计算定积分 ∫_0^1 x^3 dx", "1/4", seq=1)]
        stats = preview_import(rows, self.subject, self.admin)
        self.assertEqual(stats["near_duplicate"], 1)
        row = stats["near_duplicates"][0]
        self.assertEqual(row["question_id"], bank.pk)
        self.assertFalse(row["content_identical"])
        self.assertTrue(0.9 <= row["similarity"] < 1.0)

    def test_preview_flags_within_batch_pair(self):
        rows = [
            self._row("计算定积分 ∫_0^1 x^2 dx", "1/3", seq=1),
            self._row("计算定积分 ∫_0^1 x^3 dx", "1/4", seq=2),
            self._row("下列哪个不是编程语言", "Python", seq=3),
        ]
        stats = preview_import(rows, self.subject, self.admin)
        self.assertEqual(stats["ok"], 3)
        self.assertEqual(stats["near_duplicate"], 1)
        self.assertEqual(len(stats["near_duplicates"]), 1)
        row = stats["near_duplicates"][0]
        self.assertEqual(row["line"], 2)
        self.assertEqual(row["origin"], "batch")
        self.assertEqual(row["match_line"], 1)
        self.assertEqual(row["question_id"], "line:1")
        self.assertEqual(Question.objects.count(), 0)

    def test_exact_duplicate_is_not_counted_as_near(self):
        self._bank()
        rows = [self._row("计算定积分 ∫_0^1 x^2 dx", "1/3", seq=1)]
        stats = preview_import(rows, self.subject, self.admin)
        self.assertEqual(stats["ok"], 0)
        self.assertEqual(stats["duplicate"], 1)
        self.assertEqual(stats["near_duplicate"], 0)
        self.assertEqual(stats["near_duplicates"], [])

    def test_apply_records_near_duplicates_in_batch_report(self):
        bank = self._bank()
        rows = [self._row(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", "1/4", seq=1)]
        result = apply_import(rows, self.subject, self.admin, source_filename="near.jsonl")
        self.assertEqual(result["success"], 1)
        self.assertEqual(result["near_duplicate"], 1)
        self.assertEqual(Question.objects.count(), 2)
        from .models import ImportBatch
        batch = ImportBatch.objects.get(pk=result["batch_id"])
        self.assertEqual(batch.report["summary"]["near_duplicate"], 1)
        item = next(i for i in batch.report["items"] if i.get("status") == "success")
        self.assertEqual(item["near_duplicates"][0]["question_id"], bank.pk)
        self.assertEqual(item["near_duplicates"][0]["answer_status"], ANSWER_STATUS_NEAR)

    def test_near_check_can_be_disabled(self):
        self._bank()
        rows = [self._row(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", "1/4", seq=1)]
        valid, invalid = _prepare_rows(rows)
        result = execute_import(
            valid, invalid, batch_name="t", dry_run=True, subject_name="数学",
            near_check=False,
        )
        self.assertEqual(result["counters"]["success"], 1)
        self.assertEqual(result["counters"]["near_duplicate"], 0)
        self.assertNotIn("near_duplicates", result["items"][0])

    def test_api_preview_returns_near_fields(self):
        bank = self._bank()
        row = self._row(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", "1/4", seq=1)
        data = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
        client = APIClient()
        client.force_login(self.admin, backend=AUTH_BACKEND)
        resp = client.post(
            "/api/imports/preview/",
            {
                "file": SimpleUploadedFile("near.jsonl", data, content_type="application/x-ndjson"),
                "subject": str(self.subject.pk),
            },
            format="multipart",
            REMOTE_ADDR="198.51.100.54",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["code"], "PREVIEW_OK")
        self.assertEqual(resp.data["ok"], 1)
        self.assertEqual(resp.data["near_duplicate"], 1)
        row_data = resp.data["near_duplicates"][0]
        self.assertEqual(row_data["line"], 1)
        self.assertEqual(row_data["question_id"], bank.pk)
        self.assertEqual(row_data["origin"], "bank")
        self.assertEqual(row_data["answer_status"], ANSWER_STATUS_NEAR)

    def test_import_command_reports_near_hint_and_can_skip(self):
        self._bank()
        row = self._row(r"计算定积分 $\int_{0}^{1} x^{2}\,dx$", "1/4", seq=1)
        path = self.tmp / "near_import_6954.jsonl"
        path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        out = io.StringIO()
        call_command("import_questions", "--file", str(path), "--dry-run",
                     "--no-kp", stdout=out)
        text = out.getvalue()
        self.assertIn("近似题提示: 1 行", text)
        self.assertIn("→ #%d" % Question.objects.get().pk, text)

        skip_out = io.StringIO()
        call_command("import_questions", "--file", str(path), "--dry-run",
                     "--no-kp", "--skip-near-check", stdout=skip_out)
        self.assertNotIn("近似题提示", skip_out.getvalue())
