"""JSONL 题库导入（学科/知识点自动创建、规则表驱动、幂等、可 dry-run）。

用法：
    python manage.py import_questions --file _work/6.9.6/A1/all_questions.jsonl \
        --batch-name "6.9.9 题库试点100道" [--dry-run] [--no-kp]

约定：
  - --dry-run 不写任何数据（不建学科/知识点/题目/ImportBatch）。
  - 正式执行整体包在 transaction.atomic 中；单题格式错误只计入 failed。
  - 判重：学科 + 归一化题干 + 题型（另用模型 content_hash 做兜底）。
  - 新增题目一律 review_status=needs_review，不自动 approved。
  - 溯源、OCR 标记与知识点命中全部记入 ImportBatch.report，不改模型字段。
"""

import json
import logging
import re
import unicodedata
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.questions.models import (
    ImportBatch,
    KnowledgePoint,
    Question,
    QuestionOption,
    Subject,
    build_content_fingerprint,
)

logger = logging.getLogger(__name__)

CHOICE_TYPES = {"single", "multiple", "judgment"}
TEXT_TYPES = {"fill", "short_answer"}
ALLOWED_TYPES = CHOICE_TYPES | TEXT_TYPES
MAX_KP_PER_QUESTION = 3

# 全角/中文标点统一到半角（NFKC 已处理全角 ASCII 字符，这里补中文标点）
_PUNCT_TRANSLATION = str.maketrans({
    "。": ".", "，": ",", "、": ",", "；": ";", "：": ":", "？": "?", "！": "!",
    "（": "(", "）": ")", "【": "[", "】": "]", "《": "<", "》": ">",
    "“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "－": "-",
})


def normalize_question_key(text):
    """归一化题干：NFKC → 去全部空白 → 全半角标点统一 → casefold。"""
    value = unicodedata.normalize("NFKC", text or "")
    value = "".join(value.split())
    value = value.translate(_PUNCT_TRANSLATION)
    return value.casefold()


def normalize_match_text(text):
    """规则匹配用文本：NFKC + casefold，空白折叠为单个空格（保留词边界）。"""
    value = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"\s+", " ", value).strip().casefold()


def rules_path():
    return Path(__file__).resolve().parents[2] / "kp_rules.json"


def load_kp_rules(path=None):
    """读取规则文件；结构不合法时抛 ValueError。"""
    p = Path(path) if path else rules_path()
    with p.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("subjects"), dict):
        raise ValueError("kp_rules.json 顶层必须含 subjects 对象")
    for subject, rules in data["subjects"].items():
        if not isinstance(rules, list):
            raise ValueError(f"学科 {subject} 的规则必须是数组")
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError(f"学科 {subject} 存在非对象规则")
            if not isinstance(rule.get("name"), str) or not rule["name"].strip():
                raise ValueError(f"学科 {subject} 的规则缺少 name")
            if not isinstance(rule.get("keywords"), list):
                raise ValueError(f"规则 {rule['name']} 的 keywords 必须是数组")
            try:
                float(rule.get("priority", 0))
            except (TypeError, ValueError):
                raise ValueError(f"规则 {rule['name']} 的 priority 必须是数字")
    return data


def keyword_hits(keyword, match_text):
    """单条关键词命中数（0/1）；正则写错按 0 命中并 WARNING。"""
    keyword = str(keyword)
    if keyword.startswith("re:"):
        pattern = keyword[3:]
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            logger.warning("知识点正则无效，按 0 命中处理: %r (%s)", keyword, exc)
            return 0
        return 1 if regex.search(match_text) else 0
    needle = normalize_match_text(keyword)
    return 1 if needle and needle in match_text else 0


def match_knowledge_points(rules, subject_name, match_text):
    """返回 (最多 3 条 [(name, hits, priority)], {规则名: 命中数})。"""
    text = normalize_match_text(match_text)
    hits = {}
    ranked = []
    for index, rule in enumerate(rules):
        count = sum(keyword_hits(kw, text) for kw in rule["keywords"])
        hits[rule["name"]] = count
        if count:
            ranked.append((rule["name"], count, float(rule.get("priority", 0)), index))
    ranked.sort(key=lambda item: (-item[1], -item[2], item[3]))
    selected = [(name, count, priority) for name, count, priority, _ in ranked[:MAX_KP_PER_QUESTION]]
    return selected, hits


def prepare_row(row):
    """校验并映射单行 JSONL；格式错误抛 ValueError（由调用方计入 failed）。"""
    if not isinstance(row, dict):
        raise ValueError("JSONL 行不是对象")
    subject_name = unicodedata.normalize("NFKC", str(row.get("subject") or "")).strip()
    if not subject_name:
        raise ValueError("缺少 subject")
    question_type = str(row.get("question_type") or "").strip()
    if question_type not in ALLOWED_TYPES:
        raise ValueError(f"不支持的 question_type: {question_type!r}")

    original_content = str(row.get("content") or "").strip()
    latex = str(row.get("content_latex") or "").strip()
    stored_content = latex or original_content
    if not stored_content:
        raise ValueError("题干为空")

    options = []
    seen_labels = set()
    for index, option in enumerate(row.get("options") or []):
        if not isinstance(option, dict):
            raise ValueError(f"第 {index + 1} 个选项不是对象")
        label = str(option.get("label") or "").strip()
        option_text = str(option.get("content") or "").strip()
        option_latex = str(option.get("content_latex") or "").strip()
        if not label or not (option_text or option_latex):
            raise ValueError(f"第 {index + 1} 个选项缺少 label 或 content")
        if label in seen_labels:
            raise ValueError(f"选项 label 重复: {label}")
        seen_labels.add(label)
        options.append({
            "label": label,
            "content": option_latex or option_text,
            "sort_order": index,
        })

    raw_answer = row.get("answer")
    if raw_answer is None or (isinstance(raw_answer, str) and not raw_answer.strip()):
        raise ValueError("缺少 answer")
    answer = json.loads(raw_answer) if isinstance(raw_answer, str) else raw_answer
    if not isinstance(answer, dict) or not answer:
        raise ValueError("answer 必须是非空 JSON 对象")
    if question_type in CHOICE_TYPES:
        true_labels = {key for key, value in answer.items() if value is True}
        if not true_labels:
            raise ValueError("选择题答案缺少标记为 true 的选项")
        unknown = true_labels - seen_labels
        if unknown:
            raise ValueError(f"答案选项不存在: {sorted(unknown)}")
    else:
        text_answer = answer.get("text")
        if text_answer is None or not str(text_answer).strip():
            raise ValueError("填空/简答题答案缺少 text")

    explanation = str(row.get("explanation") or "")
    match_text_parts = [original_content, latex, explanation]
    for option in row.get("options") or []:
        if isinstance(option, dict):
            match_text_parts.extend([
                str(option.get("content") or ""),
                str(option.get("content_latex") or ""),
            ])

    trace = {
        "subject": subject_name,
        "source_file": str(row.get("source_file") or ""),
        "answer_source_file": str(row.get("answer_source_file") or ""),
        "page_from": row.get("page_from"),
        "page_to": row.get("page_to"),
        "answer_page": row.get("answer_page"),
        "seq": row.get("seq"),
        "question_type": question_type,
        "original_content": original_content,
        "ocr_confidence": row.get("ocr_confidence"),
        "needs_manual_fix": row.get("needs_manual_fix") or [],
        "raw_ocr_snippet": str(row.get("raw_ocr_snippet") or "")[:300],
    }
    return {
        "subject_name": subject_name,
        "question_type": question_type,
        "stored_content": stored_content,
        "original_content": original_content,
        "options": options,
        "answer": answer,
        "explanation": explanation,
        "match_text": " ".join(part for part in match_text_parts if part),
        "key": normalize_question_key(original_content),
        "stored_key": normalize_question_key(stored_content),
        "trace": trace,
    }


def build_existing_keys():
    """已有题目指纹：model content_hash + 两种归一化题干，按 (学科, 题型) 分组。"""
    keys = {}
    for question in Question.objects.all().only("subject", "question_type", "content", "content_hash"):
        subject_name = unicodedata.normalize("NFKC", question.subject.name).strip()
        group = keys.setdefault((subject_name, question.question_type), set())
        if question.content_hash:
            group.add("hash:" + question.content_hash)
        group.add(normalize_question_key(question.content))
    # order_by() 去掉模型默认 -imported_at 排序；values_list 只取 report 列。
    # 批次多（>100）且每批 report 很大时，带排序的完整对象查询会在 SQLite 上
    # 因临时排序文件报 unable to open database file（6.9.10 实测）。
    for report in ImportBatch.objects.order_by().values_list("report", flat=True):
        items = report.get("items", []) if isinstance(report, dict) else (
            report if isinstance(report, list) else []
        )
        for item in items:
            if not isinstance(item, dict):
                continue
            subject_name = str(item.get("subject") or "")
            group = keys.setdefault((subject_name, str(item.get("question_type") or "")), set())
            if item.get("normalized_key"):
                group.add(item["normalized_key"])
            if item.get("stored_normalized_key"):
                group.add(item["stored_normalized_key"])
            if item.get("content_hash"):
                group.add("hash:" + item["content_hash"])
    return keys


def read_rows(path):
    """逐行读取 JSONL，返回 (有效行, [(行号, 原始行, 错误)])。"""
    valid, invalid = [], []
    with path.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                invalid.append((line_no, line[:120], f"JSON 解析失败: {exc.msg}"))
                continue
            try:
                valid.append((line_no, line, prepare_row(row)))
            except (ValueError, TypeError) as exc:
                invalid.append((line_no, line[:120], str(exc)))
    return valid, invalid


class Command(BaseCommand):
    help = "导入 JSONL 题库（自动建学科/知识点、幂等、规则表驱动、可 dry-run、按批提交）"

    def handle(self, *args, **options):
        # 6.9.11-A：不在整个命令外加事务。按批（--chunk-size）各自 atomic，
        # 任一批失败只回滚该批并继续后续批次，已成功批次保留（status=partial）。
        return self._handle(*args, **options)

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="待导入 JSONL 路径")
        parser.add_argument("--batch-name", default="题库导入", help="ImportBatch 名称")
        parser.add_argument("--dry-run", action="store_true", help="只统计并打印报告，不写数据")
        parser.add_argument("--no-kp", action="store_true", help="不识别、不创建、不挂接知识点")
        parser.add_argument(
            "--chunk-size", type=int, default=50,
            help="每批提交题数（默认 50）；每批一个 atomic，失败批回滚后继续",
        )

    def _handle(self, *args, **options):
        # Windows 默认 GBK 控制台下，题干里的 ∛ / LaTeX 等字符会让
        # self.stdout.write 抛 UnicodeEncodeError，整条命令直接崩（已实测）。
        # 这里把标准输出统一切到 UTF-8，保证 dry-run 报告能完整打印。
        import sys

        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                try:
                    reconfigure(encoding="utf-8", errors="replace")
                except (ValueError, OSError):
                    pass

        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"文件不存在: {path}")
        batch_name = str(options["batch_name"])

        if options["no_kp"]:
            rules_by_subject = {}
        else:
            try:
                loaded = load_kp_rules()
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                raise CommandError(f"知识点规则表不可用: {exc}")
            rules_by_subject = loaded["subjects"]

        valid_rows, invalid_rows = read_rows(path)
        existing_keys = build_existing_keys()
        existing_kp_names = {}
        for kp in KnowledgePoint.objects.all().only("subject", "name"):
            subject_name = unicodedata.normalize("NFKC", kp.subject.name).strip()
            existing_kp_names.setdefault(subject_name, set()).add(kp.name)

        hit_counts = {}  # (subject, rule_name) -> 命中题数
        for subject_name, rules in rules_by_subject.items():
            for rule in rules:
                hit_counts[(subject_name, rule["name"])] = 0

        items = []
        seen_this_run = set()
        counters = {
            "total": len(valid_rows) + len(invalid_rows),
            "success": 0, "duplicate": 0, "failed": 0,
            "kp_created": 0, "kp_attached": 0, "no_kp": 0,
        }
        dry_run = options["dry_run"]
        no_kp = options["no_kp"]
        chunk_size = max(1, options["chunk_size"])
        write_failures = []  # (行号, 片段, 原因)：批次写入失败的题

        def plan_row(line_no, raw_line, prepared):
            """纯计算判重/知识点/trace 并更新内存态；返回写库任务或 None。"""
            subject_name = prepared["subject_name"]
            question_type = prepared["question_type"]
            key = prepared["key"]
            stored_key = prepared["stored_key"]
            fingerprint = build_content_fingerprint(
                prepared["stored_content"], question_type,
                prepared["answer"], prepared["options"],
            )
            group = existing_keys.setdefault((subject_name, question_type), set())
            duplicate = (
                key in group or stored_key in group or "hash:" + fingerprint in group
                or (subject_name, question_type, key) in seen_this_run
                or (subject_name, question_type, stored_key) in seen_this_run
                or ("hash:" + fingerprint) in seen_this_run
            )

            selected, hits = [], {}
            if not no_kp:
                selected, hits = match_knowledge_points(
                    rules_by_subject.get(subject_name, []),
                    subject_name, prepared["match_text"],
                )
                for name, count in hits.items():
                    if count:
                        hit_counts[(subject_name, name)] += 1
            kp_names = [name for name, _, _ in selected]
            if not kp_names:
                counters["no_kp"] += 1

            trace = dict(prepared["trace"])
            trace.update({
                "line_no": line_no,
                "normalized_key": key,
                "stored_normalized_key": stored_key,
                "content_hash": fingerprint,
                "knowledge_points": kp_names,
                "kp_rule_hits": hits,
            })

            if duplicate:
                counters["duplicate"] += 1
                trace["status"] = "duplicate"
                items.append(trace)
                if dry_run:
                    self.stdout.write(
                        f"[DRY] {line_no:03d} {subject_name} seq={trace['seq']} "
                        f"DUPLICATE {trace['original_content'][:40]}"
                    )
                return None

            counters["success"] += 1
            new_kp_names = [
                name for name in kp_names
                if name not in existing_kp_names.get(subject_name, set())
            ]
            counters["kp_created"] += len(new_kp_names)
            if kp_names:
                counters["kp_attached"] += len(kp_names)
            trace["status"] = "success"
            existing_kp_names.setdefault(subject_name, set()).update(new_kp_names)
            seen_this_run.update({
                (subject_name, question_type, key),
                (subject_name, question_type, stored_key),
                "hash:" + fingerprint,
            })
            items.append(trace)
            if dry_run:
                self.stdout.write(
                    f"[DRY] {line_no:03d} {subject_name} seq={trace['seq']} "
                    f"NEW kp={','.join(kp_names) or '-'} {trace['original_content'][:40]}"
                )
                return None
            return {
                "trace": trace, "prepared": prepared, "subject_name": subject_name,
                "question_type": question_type, "kp_names": kp_names,
                "item_index": len(items) - 1,
            }

        # 按批规划 + 按批提交：每批一个 atomic；失败批整体回滚，已成功批保留。
        for start in range(0, len(valid_rows), chunk_size):
            chunk = valid_rows[start:start + chunk_size]
            counters_snapshot = dict(counters)
            seen_snapshot = set(seen_this_run)
            kp_snapshot = {k: set(v) for k, v in existing_kp_names.items()}
            tasks = []
            for line_no, raw_line, prepared in chunk:
                task = plan_row(line_no, raw_line, prepared)
                if task is not None:
                    tasks.append(task)
            if dry_run or not tasks:
                continue
            try:
                with transaction.atomic():
                    for task in tasks:
                        prepared = task["prepared"]
                        subject, _ = Subject.objects.get_or_create(
                            name=task["subject_name"],
                            defaults={"description": "题库导入自动创建"},
                        )
                        question = Question(
                            subject=subject,
                            content=prepared["stored_content"],
                            question_type=task["question_type"],
                            answer=prepared["answer"],
                            explanation=prepared["explanation"],
                            review_status="needs_review",
                        )
                        question._options_snapshot = prepared["options"]
                        question.save()
                        if prepared["options"]:
                            QuestionOption.objects.bulk_create([
                                QuestionOption(
                                    question=question,
                                    label=option["label"],
                                    content=option["content"],
                                    sort_order=option["sort_order"],
                                )
                                for option in prepared["options"]
                            ])
                        if task["kp_names"]:
                            kps = [
                                KnowledgePoint.objects.get_or_create(
                                    subject=subject, name=name
                                )[0]
                                for name in task["kp_names"]
                            ]
                            question.knowledge_points.add(*kps)
            except Exception as exc:
                # 单批失败：回滚该批内存态，把该批 success 题改记为 failed，继续后续批次。
                counters.clear(); counters.update(counters_snapshot)
                seen_this_run.clear(); seen_this_run.update(seen_snapshot)
                existing_kp_names.clear(); existing_kp_names.update(kp_snapshot)
                for task in tasks:
                    trace = task["trace"]
                    line_no = trace["line_no"]
                    reason = f"批次写入失败: {type(exc).__name__}: {exc}"
                    items[task["item_index"]] = {
                        "line_no": line_no, "status": "failed", "reason": reason,
                        "snippet": trace["original_content"][:120],
                    }
                    write_failures.append(
                        (line_no, trace["original_content"][:120], reason)
                    )

        for line_no, snippet, reason in invalid_rows:
            items.append({
                "line_no": line_no, "status": "failed", "reason": reason,
                "snippet": snippet,
            })
        counters["failed"] = len(invalid_rows) + len(write_failures)

        updated = counters["total"] - counters["failed"]
        if counters["failed"] == 0:
            status = "success"
        elif updated > 0:
            status = "partial"
        else:
            status = "failed"
        valid_count = len(valid_rows)
        rate = (
            (valid_count - counters["no_kp"]) / valid_count * 100
            if valid_count else 0.0
        )
        summary = {
            "batch_name": batch_name,
            "source_path": str(path),
            "dry_run": dry_run,
            "no_kp": no_kp,
            **counters,
            "kp_hit_rate": round(rate, 1),
            "status": status,
        }

        if not dry_run:
            with transaction.atomic():
                ImportBatch.objects.create(
                    file_name=batch_name,
                    total_rows=counters["total"],
                    success_count=counters["success"],
                    failed_count=counters["failed"],
                    duplicate_count=counters["duplicate"],
                    status=status,
                    report={"summary": summary, "items": items},
                )

        self.stdout.write("=== 导入汇总 ===")
        self.stdout.write(
            "total={total} success={success} duplicate={duplicate} failed={failed} "
            "kp_created={kp_created} kp_attached={kp_attached} no_kp={no_kp}".format(**counters)
        )
        valid_count = len(valid_rows)
        self.stdout.write(
            f"知识点挂接率: {valid_count - counters['no_kp']}/{valid_count} = {rate:.1f}%"
        )
        if rules_by_subject and not no_kp:
            self.stdout.write("=== 规则命中（含 0 命中，按题数）===")
            for subject_name, rules in rules_by_subject.items():
                for rule in rules:
                    self.stdout.write(
                        f"  [{subject_name}] {rule['name']} "
                        f"priority={rule['priority']} hits={hit_counts[(subject_name, rule['name'])]}"
                    )
        if not no_kp:
            self.stdout.write("=== 未挂知识点的题（学科/seq/题干前40字）===")
            found = False
            for item in items:
                if item.get("status") in ("success", "duplicate") and not item.get("knowledge_points"):
                    found = True
                    self.stdout.write(
                        f"  {item.get('subject')} seq={item.get('seq')} "
                        f"{str(item.get('original_content') or '')[:40]}"
                    )
            if not found:
                self.stdout.write("  （无）")
        all_failures = invalid_rows + write_failures
        if all_failures:
            self.stdout.write("=== 格式错误明细 ===")
            for line_no, snippet, reason in all_failures:
                self.stdout.write(f"  行{line_no}: {reason}; {snippet}")
        if dry_run:
            self.stdout.write(self.style.WARNING("[DRY-RUN] 未写入任何数据"))
