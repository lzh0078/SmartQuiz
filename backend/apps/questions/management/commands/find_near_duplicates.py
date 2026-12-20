"""只读扫描题库中的重复/近似题目（6.9.54，指纹骨架相似度）。

用法：
    python manage.py find_near_duplicates
    python manage.py find_near_duplicates --threshold 0.92 --subject 21 --limit 20
    python manage.py find_near_duplicates --json-out near_duplicates.json

说明：
  - 完全只读：不改题库、不合并、不删除；结果供人工复核。
  - 分两类：identical（题面骨架完全一致 → 完全重复）、similar（骨架相似度 ≥ 阈值）。
  - 每对附答案相似度与提示：same（一致）/ near（表述不同）/ diff（差异较大，需复核）。
"""

import json
import time

from django.core.management.base import BaseCommand, CommandError

from apps.questions.duplication_service import (
    DEFAULT_THRESHOLD,
    MAX_THRESHOLD,
    MIN_THRESHOLD,
    scan_near_duplicates,
)

ANSWER_STATUS_LABELS = {
    "same": "答案一致",
    "near": "答案表述不同",
    "diff": "答案差异较大",
}


class Command(BaseCommand):
    help = "只读扫描题库中的重复/近似题目（指纹骨架相似度）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--threshold",
            type=float,
            default=DEFAULT_THRESHOLD,
            help="高度相似阈值（%.1f-%.1f，默认 %.2f）" % (MIN_THRESHOLD, MAX_THRESHOLD, DEFAULT_THRESHOLD),
        )
        parser.add_argument("--subject", type=int, help="只扫描指定学科 ID")
        parser.add_argument("--limit", type=int, default=20, help="每类最多打印条数（默认 20）")
        parser.add_argument(
            "--published-only",
            action="store_true",
            help="只扫描 status=published 的题目（默认全部）",
        )
        parser.add_argument("--json-out", dest="json_out", help="把完整结果写入 JSON 文件")

    def handle(self, *args, **options):
        threshold = options["threshold"]
        if threshold < MIN_THRESHOLD or threshold > MAX_THRESHOLD:
            raise CommandError("--threshold 须在 %.1f-%.1f 之间" % (MIN_THRESHOLD, MAX_THRESHOLD))
        limit = options["limit"]
        if limit < 1:
            raise CommandError("--limit 必须 ≥ 1")

        started = time.time()
        try:
            result = scan_near_duplicates(
                threshold=threshold,
                subject_id=options.get("subject"),
                published_only=options["published_only"],
            )
        except ValueError as exc:
            raise CommandError(str(exc))
        elapsed = time.time() - started

        identical = result["identical_pairs"]
        similar = result["similar_pairs"]
        self.stdout.write("=== 近似题查重（只读）===")
        self.stdout.write(
            "阈值=%s 扫描题目=%d 完全重复=%d 对 高度相似=%d 对 其中答案不一致=%d 对 耗时=%.2fs"
            % (
                result["threshold"],
                result["total_questions"],
                result["identical_count"],
                result["similar_count"],
                result["answer_conflict_count"],
                elapsed,
            )
        )

        if identical:
            self.stdout.write("--- 完全重复（题面骨架一致）---")
            self._emit_pairs(identical, limit)
        if similar:
            self.stdout.write("--- 高度相似（相似度 ≥ 阈值）---")
            self._emit_pairs(similar, limit)
        if not identical and not similar:
            self.stdout.write("未发现近似题。")

        if options.get("json_out"):
            with open(options["json_out"], "w", encoding="utf-8") as fh:
                json.dump(result, fh, ensure_ascii=False, indent=2)
            self.stdout.write("完整结果已写入：%s" % options["json_out"])

    def _emit_pairs(self, pairs, limit):
        for pair in pairs[:limit]:
            a, b = pair["a"], pair["b"]
            answer_label = ANSWER_STATUS_LABELS.get(pair["answer_status"], pair["answer_status"])
            self.stdout.write(
                "  #%s ↔ #%s 相似度=%.3f 答案相似度=%.3f（%s） %s/%s"
                % (
                    a.get("id"),
                    b.get("id"),
                    pair["similarity"],
                    pair["answer_similarity"],
                    answer_label,
                    a.get("subject_name") or a.get("subject_id"),
                    a.get("question_type"),
                )
            )
            self.stdout.write("    A: %s" % self._snippet(a.get("content")))
            self.stdout.write("    B: %s" % self._snippet(b.get("content")))
        if len(pairs) > limit:
            self.stdout.write("  ... 其余 %d 对未打印（可用 --json-out 查看全部）" % (len(pairs) - limit))

    @staticmethod
    def _snippet(text, length=60):
        compact = " ".join(str(text or "").split())
        return compact if len(compact) <= length else compact[: length - 1] + "…"
