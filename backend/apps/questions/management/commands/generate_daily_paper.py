"""生成每日试卷的管理命令（供 Windows 任务计划程序调用）。

用法：
    python manage.py generate_daily_paper
    python manage.py generate_daily_paper --date 2026-06-15
    python manage.py generate_daily_paper --dry-run

6.9.12：按学科逐科出卷；题量不足的学科打印「跳过」原因，不影响其他学科。
幂等：同日同学科已有试卷时跳过，退出码 0。
全部学科均不可出卷：打印原因；CLI 退出码 0（明确标注，不判 cron 失败）。
其他异常：打印异常堆栈，退出码 1。
"""

from datetime import date as date_type

from django.core.management.base import BaseCommand, CommandError

from apps.questions.models import DailyPaper
from apps.questions.paper_service import (
    generate_all_subjects,
    get_generation_status,
)


class Command(BaseCommand):
    help = "生成指定日期（默认今日，Asia/Shanghai）各学科的每日试卷"

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            dest="paper_date",
            help="指定日期 YYYY-MM-DD，默认 Asia/Shanghai 当日",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="只检查状态与题库可用量，不实际生成",
        )

    def handle(self, *args, **options):
        paper_date = None
        if options.get("paper_date"):
            try:
                paper_date = date_type.fromisoformat(options["paper_date"])
            except ValueError:
                raise CommandError("--date 格式应为 YYYY-MM-DD")

        if options.get("dry_run"):
            status = get_generation_status(paper_date)
            self.stdout.write("[DRY-RUN] 状态报告：")
            self.stdout.write(self.style.WARNING(str(status)))
            if status["has_paper"]:
                self.stdout.write(self.style.SUCCESS("当日已有试卷，跳过生成。"))
            elif status["can_generate"]:
                self.stdout.write(self.style.SUCCESS("题库充足，可以生成。"))
            else:
                self.stdout.write(self.style.ERROR(status["message"]))
            for item in status.get("subjects", []):
                if item["can_generate"]:
                    self.stdout.write(
                        self.style.SUCCESS(
                            "可生成：%s（approved %d 道）"
                            % (item["subject_name"], item["available"])
                        )
                    )
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            "跳过：%s（%s）"
                            % (item["subject_name"], item["reason"])
                        )
                    )
            return

        results = generate_all_subjects(target_date=paper_date)
        if not results:
            self.stdout.write(self.style.WARNING("没有可处理的学科，未生成试卷。"))
            return

        created = existing = 0
        for item in results:
            name = item["subject_name"]
            label = item.get("reason") or ""
            if item["status"] == "created":
                paper = DailyPaper.objects.filter(pk=item["paper_id"]).first()
                unlock_at = paper.answer_unlock_at if paper else None
                self.stdout.write(
                    self.style.SUCCESS(
                        "生成成功：%s %s（%d 题，解锁 %s）"
                        % (
                            name,
                            paper.paper_date if paper else "",
                            item["question_count"],
                            unlock_at,
                        )
                    )
                )
                created += 1
            elif item["status"] == "existing":
                self.stdout.write(
                    self.style.WARNING(
                        "当日已有试卷（ID=%s，%s），未重复生成。"
                        % (item["paper_id"], name)
                    )
                )
                existing += 1
            elif item["status"] == "skipped":
                self.stdout.write(
                    self.style.WARNING("跳过：%s（%s）" % (name, label))
                )
            else:
                self.stdout.write(
                    self.style.ERROR("失败：%s（%s）" % (name, label))
                )

        if created == 0 and existing == 0:
            # 兼容既有命令语义：调用方（含测试）仍能收到明确的 CommandError，
            # 但 returncode=0 —— 按 6.9.12 要求全部跳过时不判 cron 失败。
            raise CommandError(
                "全部学科均不可出卷（题库不足或生成失败），详见上方逐科原因",
                returncode=0,
            )
