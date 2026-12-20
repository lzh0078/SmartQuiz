"""JSONL 题库导入命令行入口（6.9.25 起与网页导入共用 import_service）。

用法：
    python manage.py import_questions --file _work/6.9.6/A1/all_questions.jsonl \
        --batch-name "6.9.9 题库试点100道" [--dry-run] [--no-kp]

约定：
  - --dry-run 不写任何数据（不建学科/知识点/题目/ImportBatch）。
  - 正式执行每 --chunk-size 行一个事务；单行格式错误只计入 failed。
  - 判重：学科 + 归一化题干 + 题型（另用模型 content_hash 做兜底）。
  - 新增题目一律 review_status=needs_review，不自动 approved。
  - 溯源、OCR 标记与知识点命中全部记入 ImportBatch.report，不改模型字段。

校验与写库逻辑**只存在于 apps/questions/import_service.py**，CLI 与 API 共用。
"""

import sys

from django.core.management.base import BaseCommand, CommandError

from apps.questions.import_service import (
    ImportInputError,
    execute_import,
    normalize_question_key,  # 兼容历史导入路径（6.9.9 测试从此模块 import）
    read_rows,
    render_report,
)


class Command(BaseCommand):
    help = "导入 JSONL 题库（自动建学科/知识点、幂等、规则表驱动、可 dry-run、按批提交）"

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="待导入 JSONL 路径")
        parser.add_argument("--batch-name", default="题库导入", help="ImportBatch 名称")
        parser.add_argument("--dry-run", action="store_true", help="只统计并打印报告，不写数据")
        parser.add_argument("--no-kp", action="store_true", help="不识别、不创建、不挂接知识点")
        parser.add_argument(
            "--chunk-size", type=int, default=50,
            help="每批提交题数（默认 50）；每批一个 atomic，失败批回滚后继续",
        )
        parser.add_argument(
            "--skip-near-check", action="store_true",
            help="跳过近似题查重提示（6.9.54，默认开启；只提示不拦截导入）",
        )

    def handle(self, *args, **options):
        # Windows 默认 GBK 控制台下，题干里的 ∛ / LaTeX 等字符会让
        # self.stdout.write 抛 UnicodeEncodeError，整条命令直接崩（已实测）。
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                try:
                    reconfigure(encoding="utf-8", errors="replace")
                except (ValueError, OSError):
                    pass

        from pathlib import Path

        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"文件不存在: {path}")

        try:
            valid_rows, invalid_rows = read_rows(path)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise CommandError(f"读取导入文件失败: {exc}")

        try:
            result = execute_import(
                valid_rows,
                invalid_rows,
                batch_name=str(options["batch_name"]),
                dry_run=bool(options["dry_run"]),
                no_kp=bool(options["no_kp"]),
                chunk_size=max(1, options["chunk_size"]),
                source_filename=path.name,
                log=self.stdout.write,
                near_check=not options["skip_near_check"],
            )
        except (ImportInputError, ValueError) as exc:
            raise CommandError(str(exc))

        render_report(result, self.stdout.write)
