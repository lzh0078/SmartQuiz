"""题目导入公共服务（6.9.25）。

CLI（manage.py import_questions）与网页导入 API 共用这里的**同一套**校验与写库逻辑，
避免两份实现日后分叉。本模块不依赖 HTTP 层，也不读取上传文件对象：

  - 纯校验：prepare_row / _prepare_rows / parse_upload
  - 执行：execute_import（dry_run=True 即 preview，False 即 apply）
  - 门面：preview_import(rows, subject, user) / apply_import(rows, subject, user)

网页上传的字节在视图层读入内存后交给 parse_upload；service 绝不落盘，
也不接受文件路径作为导入来源（CLI 自己读文件后把行传进来）。
"""

import csv
import io
import json
import logging
import re
import unicodedata
from pathlib import Path

from django.db import transaction

from .duplication_service import (
    DEFAULT_THRESHOLD,
    answer_skeleton,
    build_bank_index,
    question_skeleton,
)
from .models import (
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

# 6.9.54 导入时近似题提示：每行最多带出的相似已入库题数；trace 里保留的题干长度
NEAR_MATCH_TOP = 3
NEAR_CONTENT_LIMIT = 120
NEAR_REPORT_LIMIT = 20


# 6.9.25 上传硬限制（在内存里解析，绝不写临时文件）
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_UPLOAD_ROWS = 2000
ALLOWED_UPLOAD_EXTENSIONS = {".jsonl", ".json", ".csv"}
ALLOWED_UPLOAD_CONTENT_TYPES = {
    "application/json",
    "application/x-ndjson",
    "text/csv",
}


class ImportInputError(ValueError):
    """上传文件层面的非法输入（大小/类型/编码/学科不一致），直接 400。"""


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


def _subject_key(value):
    """学科一致性比较用键：NFKC + 去首尾空白 + casefold。"""
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


def rules_path():
    return Path(__file__).resolve().parent / "kp_rules.json"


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
    """校验并映射单行；格式错误抛 ValueError（由调用方计入 failed）。"""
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
    """CLI 用：逐行读取 JSONL，返回 (有效行, [(行号, 原始行, 错误)])。"""
    valid, invalid = [], []
    with Path(path).open("r", encoding="utf-8") as fh:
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


def _prepare_rows(rows):
    """网页上传用：把已解析的行字典转成与 CLI 相同的 (有效, 无效) 结构。"""
    valid, invalid = [], []
    for line_no, row in enumerate(rows, 1):
        snippet = json.dumps(row, ensure_ascii=False)[:120] if isinstance(row, dict) else str(row)[:120]
        if not isinstance(row, dict):
            invalid.append((line_no, snippet, "行不是 JSON 对象"))
            continue
        try:
            valid.append((line_no, snippet, prepare_row(row)))
        except (ValueError, TypeError) as exc:
            invalid.append((line_no, snippet, str(exc)))
    return valid, invalid


def _decode_upload(data, filename, content_type, expected_subject=None):
    """校验上传字节并解析为行字典列表；失败抛 ImportInputError。"""
    if not isinstance(data, (bytes, bytearray)):
        raise ImportInputError("文件内容为空或格式不正确")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImportInputError(f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB 上限")
    name = str(filename or "")
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ImportInputError("只支持 .jsonl / .json / .csv 文件")
    ctype = str(content_type or "").split(";", 1)[0].strip().lower()
    if ctype not in ALLOWED_UPLOAD_CONTENT_TYPES:
        raise ImportInputError("上传 Content-Type 不在允许范围内")
    # 扩展名 + 内容类型必须匹配，避免改扩展名绕过限制
    expected_ctype = {
        ".jsonl": "application/x-ndjson",
        ".json": "application/json",
        ".csv": "text/csv",
    }[suffix]
    if ctype != expected_ctype:
        raise ImportInputError("文件扩展名与 Content-Type 不一致")
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError:
        raise ImportInputError("文件编码必须为 UTF-8")

    rows = []
    if suffix in (".jsonl", ".json"):
        if suffix == ".jsonl":
            for line_no, line in enumerate(text.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ImportInputError(f"第 {line_no} 行 JSON 解析失败: {exc.msg}")
                rows.append(row)
        else:
            try:
                document = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ImportInputError(f"JSON 解析失败: {exc.msg}")
            if not isinstance(document, list):
                raise ImportInputError("JSON 文件顶层必须是数组")
            rows = document
    else:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "content" not in reader.fieldnames:
            raise ImportInputError("CSV 缺少表头 content")
        for raw in reader:
            row = dict(raw)
            for key in ("options", "answer", "knowledge_points"):
                value = row.get(key)
                if isinstance(value, str) and value.strip():
                    try:
                        row[key] = json.loads(value)
                    except json.JSONDecodeError:
                        raise ImportInputError(f"CSV 字段 {key} 不是合法 JSON")
            rows.append(row)

    if len(rows) > MAX_UPLOAD_ROWS:
        raise ImportInputError(f"文件超过 {MAX_UPLOAD_ROWS} 行上限")
    if expected_subject is not None:
        target = _subject_key(expected_subject)
        for line_no, row in enumerate(rows, 1):
            if not isinstance(row, dict) or _subject_key(row.get("subject")) != target:
                raise ImportInputError(f"第 {line_no} 行学科与请求参数不一致")
    return rows


def parse_upload(data, filename, content_type, expected_subject=None):
    """公开门面：内存字节 → 行字典列表。供 API 调用，不落盘。"""
    return _decode_upload(data, filename, content_type, expected_subject)


def execute_import(
    valid_rows,
    invalid_rows,
    *,
    batch_name="题库导入",
    dry_run=False,
    no_kp=False,
    chunk_size=50,
    subject_name=None,
    uploaded_by=None,
    source_filename="",
    mode="apply",
    log=None,
    near_check=True,
    near_threshold=DEFAULT_THRESHOLD,
):
    """CLI/API 共用的核心执行器。

    valid_rows: [(line_no, raw_line, prepared)]；invalid_rows: [(line_no, snippet, reason)]。
    dry_run=True 只计算不写库（preview）；False 每 chunk_size 行一个事务。
    log: 可选的可调用对象（CLI 传 stdout.write），用于打印逐行与规则明细。
    near_check=True 时对新题做近似查重提示（6.9.54，只提示不拦截，不改 status）。
    """
    emit = log if callable(log) else (lambda *_args, **_kwargs: None)

    if no_kp:
        rules_by_subject = {}
    else:
        try:
            loaded = load_kp_rules()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"知识点规则表不可用: {exc}")
        rules_by_subject = loaded["subjects"]

    subject_names = {prepared["subject_name"] for _, _, prepared in valid_rows}
    if subject_name is not None:
        target = unicodedata.normalize("NFKC", str(subject_name)).strip()
        unexpected = subject_names - {target}
        if unexpected:
            raise ImportInputError(
                f"文件内学科与参数不一致: {sorted(unexpected)} != {target}"
            )

    existing_keys = build_existing_keys()
    near_index = (
        build_bank_index(threshold=near_threshold)
        if near_check and valid_rows
        else None
    )
    existing_kp_names = {}
    for kp in KnowledgePoint.objects.all().only("subject", "name"):
        name = unicodedata.normalize("NFKC", kp.subject.name).strip()
        existing_kp_names.setdefault(name, set()).add(kp.name)

    hit_counts = {}
    for name, rules in rules_by_subject.items():
        for rule in rules:
            hit_counts[(name, rule["name"])] = 0

    items = []
    seen_this_run = set()
    counters = {
        "total": len(valid_rows) + len(invalid_rows),
        "success": 0, "duplicate": 0, "failed": 0,
        "kp_created": 0, "kp_attached": 0, "no_kp": 0,
        "near_duplicate": 0,
    }
    write_failures = []

    def plan_row(line_no, prepared):
        name = prepared["subject_name"]
        question_type = prepared["question_type"]
        key = prepared["key"]
        stored_key = prepared["stored_key"]
        fingerprint = build_content_fingerprint(
            prepared["stored_content"], question_type,
            prepared["answer"], prepared["options"],
        )
        group = existing_keys.setdefault((name, question_type), set())
        duplicate = (
            key in group or stored_key in group or "hash:" + fingerprint in group
            or (name, question_type, key) in seen_this_run
            or (name, question_type, stored_key) in seen_this_run
            or ("hash:" + fingerprint) in seen_this_run
        )

        selected, hits = [], {}
        if not no_kp:
            selected, hits = match_knowledge_points(
                rules_by_subject.get(name, []), name, prepared["match_text"],
            )
            for rule_name, count in hits.items():
                if count:
                    hit_counts[(name, rule_name)] += 1
        kp_names = [item[0] for item in selected]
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
                emit(
                    f"[DRY] {line_no:03d} {name} seq={trace['seq']} "
                    f"DUPLICATE {trace['original_content'][:40]}"
                )
            return None

        # 6.9.54 近似查重：精确判重没拦住的新题，再和已入库题 / 本批已计划题比骨架相似度。
        # 只写入 trace 与计数，不改 status、不拦截导入（供人工复核）。
        if near_index is not None:
            skeleton = question_skeleton(prepared["stored_content"], prepared["options"])
            answer_skel = answer_skeleton(prepared["answer"])
            matches = near_index.query(
                skeleton, top=NEAR_MATCH_TOP, answer_skeleton=answer_skel,
            )
            if matches:
                counters["near_duplicate"] += 1
                trace["near_duplicates"] = [
                    {
                        "question_id": match["question_id"],
                        "similarity": match["similarity"],
                        "content_identical": match["content_identical"],
                        "answer_similarity": match["answer_similarity"],
                        "answer_status": match["answer_status"],
                        "content": str(match.get("content") or "")[:NEAR_CONTENT_LIMIT],
                        "origin": match["origin"],
                        "line_no": match.get("line_no"),
                        "subject_name": match["subject_name"],
                        "question_type": match["question_type"],
                    }
                    for match in matches
                ]
            near_index.add(
                f"line:{line_no}",
                skeleton,
                answer_skel,
                meta={
                    "id": f"line:{line_no}",
                    "subject_name": name,
                    "question_type": question_type,
                    "content": prepared["stored_content"],
                    "origin": "batch",
                    "line_no": line_no,
                },
            )

        counters["success"] += 1
        new_kp_names = [
            kp_name for kp_name in kp_names
            if kp_name not in existing_kp_names.get(name, set())
        ]
        counters["kp_created"] += len(new_kp_names)
        if kp_names:
            counters["kp_attached"] += len(kp_names)
        trace["status"] = "success"
        existing_kp_names.setdefault(name, set()).update(new_kp_names)
        seen_this_run.update({
            (name, question_type, key),
            (name, question_type, stored_key),
            "hash:" + fingerprint,
        })
        items.append(trace)
        if dry_run:
            emit(
                f"[DRY] {line_no:03d} {name} seq={trace['seq']} "
                f"NEW kp={','.join(kp_names) or '-'} {trace['original_content'][:40]}"
            )
            return None
        return {
            "trace": trace, "prepared": prepared, "subject_name": name,
            "question_type": question_type, "kp_names": kp_names,
            "item_index": len(items) - 1,
        }

    for start in range(0, len(valid_rows), chunk_size):
        chunk = valid_rows[start:start + chunk_size]
        counters_snapshot = dict(counters)
        seen_snapshot = set(seen_this_run)
        kp_snapshot = {key: set(value) for key, value in existing_kp_names.items()}
        tasks = []
        for line_no, raw_line, prepared in chunk:
            task = plan_row(line_no, prepared)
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
                                subject=subject, name=kp_name
                            )[0]
                            for kp_name in task["kp_names"]
                        ]
                        question.knowledge_points.add(*kps)
        except Exception as exc:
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
        "dry_run": dry_run,
        "no_kp": no_kp,
        **counters,
        "kp_hit_rate": round(rate, 1),
        "status": status,
    }

    batch_id = None
    if not dry_run:
        with transaction.atomic():
            batch = ImportBatch.objects.create(
                file_name=batch_name,
                subject=Subject.objects.filter(name=subject_name).first() if subject_name else None,
                total_rows=counters["total"],
                success_count=counters["success"],
                failed_count=counters["failed"],
                duplicate_count=counters["duplicate"],
                status=status,
                report={"summary": summary, "items": items},
                uploaded_by=uploaded_by,
                source_filename=source_filename[:255],
                mode=mode,
            )
            batch_id = batch.pk

    return {
        "summary": summary,
        "items": items,
        "counters": counters,
        "hit_counts": hit_counts,
        "rules_by_subject": rules_by_subject,
        "all_failures": invalid_rows + write_failures,
        "batch_id": batch_id,
        # 注意：这里必须保存**选项开关**，不能用 counters["no_kp"]（那是未命中
        # 知识点的题目数），否则 --no-kp=False 时也会跳过规则命中报告。
        "no_kp_option": no_kp,
    }


def render_report(result, emit=None):
    """CLI 报告输出（与 6.9.9 既有格式保持一致）。"""
    emit = emit if callable(emit) else (lambda *_args, **_kwargs: None)
    counters = result["counters"]
    emit("=== 导入汇总 ===")
    emit(
        "total={total} success={success} duplicate={duplicate} failed={failed} "
        "kp_created={kp_created} kp_attached={kp_attached} no_kp={no_kp}".format(**counters)
    )
    valid_count = counters["success"] + counters["duplicate"]
    rate = result["summary"]["kp_hit_rate"]
    emit(f"知识点挂接率: {valid_count - counters['no_kp']}/{valid_count} = {rate:.1f}%")
    near_count = counters.get("near_duplicate", 0)
    if near_count:
        emit(f"近似题提示: {near_count} 行（与已有题高度相似，不拦截导入，建议人工复核）")
        emitted = 0
        for item in result["items"]:
            for match in item.get("near_duplicates") or []:
                if emitted >= NEAR_REPORT_LIMIT:
                    break
                target = (
                    f"本批第{match['line_no']}行" if match.get("origin") == "batch"
                    else f"#{match.get('question_id')}"
                )
                emit(
                    f"  {item.get('line_no')} → {target} 相似度={match.get('similarity')} "
                    f"答案={'一致' if match.get('answer_status') == 'same' else match.get('answer_status')} "
                    f"{str(item.get('original_content') or '')[:40]}"
                )
                emitted += 1
        if emitted >= NEAR_REPORT_LIMIT:
            emit(f"  ... 其余近似提示见批次明细")

    rules_by_subject = result["rules_by_subject"]
    if rules_by_subject and not result["no_kp_option"]:
        emit("=== 规则命中（含 0 命中，按题数）===")
        for name, rules in rules_by_subject.items():
            for rule in rules:
                emit(
                    f"  [{name}] {rule['name']} "
                    f"priority={rule['priority']} hits={result['hit_counts'][(name, rule['name'])]}"
                )
    if not result["no_kp_option"]:
        emit("=== 未挂知识点的题（学科/seq/题干前40字）===")
        found = False
        for item in result["items"]:
            if item.get("status") in ("success", "duplicate") and not item.get("knowledge_points"):
                found = True
                emit(
                    f"  {item.get('subject')} seq={item.get('seq')} "
                    f"{str(item.get('original_content') or '')[:40]}"
                )
        if not found:
            emit("  （无）")
    if result["all_failures"]:
        emit("=== 格式错误明细 ===")
        for line_no, snippet, reason in result["all_failures"]:
            emit(f"  行{line_no}: {reason}; {snippet}")
    if result["summary"]["dry_run"]:
        emit("[DRY-RUN] 未写入任何数据")


def preview_import(rows, subject, user):
    """只校验不写库：返回统计、逐行错误与样例。"""
    valid_rows, invalid_rows = _prepare_rows(rows)
    result = execute_import(
        valid_rows,
        invalid_rows,
        batch_name="preview",
        dry_run=True,
        chunk_size=max(1, len(valid_rows) or 1),
        subject_name=subject.name if subject else None,
        uploaded_by=user,
        mode="preview",
    )
    counters = result["counters"]
    near_rows = []
    for item in result["items"]:
        for match in item.get("near_duplicates") or []:
            near_rows.append({
                "line": item.get("line_no"),
                "content": str(item.get("original_content") or "")[:60],
                "question_id": match.get("question_id"),
                "similarity": match.get("similarity"),
                "content_identical": bool(match.get("content_identical")),
                "answer_status": match.get("answer_status"),
                "answer_similarity": match.get("answer_similarity"),
                "match_content": str(match.get("content") or "")[:60],
                "origin": match.get("origin") or "bank",
                "match_line": match.get("line_no"),
                "subject_name": match.get("subject_name") or "",
                "question_type": match.get("question_type") or "",
            })
    return {
        "total": counters["total"],
        "ok": counters["success"],
        "duplicate": counters["duplicate"],
        "invalid": len(invalid_rows),
        "near_duplicate": counters.get("near_duplicate", 0),
        "errors": [
            {"line": line_no, "reason": reason, "snippet": snippet}
            for line_no, snippet, reason in invalid_rows
        ],
        "near_duplicates": near_rows,
        "sample": [
            {
                "line": item.get("line_no"),
                "subject": item.get("subject"),
                "content": str(item.get("original_content") or "")[:40],
                "status": item.get("status"),
            }
            for item in result["items"][:5]
            if item.get("status") in ("success", "duplicate")
        ],
    }


def apply_import(rows, subject, user, chunk_size=50, source_filename="", batch_name="网页导入"):
    """正式导入：每 50 行一个事务，单行失败计入 failed，返回 batch_id。"""
    valid_rows, invalid_rows = _prepare_rows(rows)
    result = execute_import(
        valid_rows,
        invalid_rows,
        batch_name=batch_name,
        dry_run=False,
        chunk_size=max(1, chunk_size),
        subject_name=subject.name if subject else None,
        uploaded_by=user,
        source_filename=source_filename,
        mode="apply",
    )
    counters = result["counters"]
    return {
        "total": counters["total"],
        "success": counters["success"],
        "duplicate": counters["duplicate"],
        "failed": counters["failed"],
        "near_duplicate": counters.get("near_duplicate", 0),
        "batch_id": result["batch_id"],
    }
