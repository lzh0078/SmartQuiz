#!/usr/bin/env python3
"""C 段：把 B 段（本地 OCR）的输出结构化成项目题库 JSONL。

=== B 段必须遵守的接口契约 ===

对每一页，B 段产出一个 JSON 文件：_work/ocr/<pdf_stem>/p<NNN>.json

    {
      "pdf": "库课必刷2000 数学",          # 与 PDF 文件名一致（不含 .pdf）
      "page": 122,                          # 1 起，物理页序
      "dpi": 200,
      "lines": [                            # 按阅读顺序（上→下）即可，不必精确
        {"text": "12. 若 f(x) = x² + 1，则", "box": [x0, y0, x1, y1], "conf": 0.97},
        {"text": "f(2) = ______。", "box": [...]},
        {"text": "A. 3  B. 5  C. 6  D. 9", "box": [...]}
      ]
    }

宽松兜底：若只给得出纯文本，允许同目录下放 p<NNN>.txt（一行一个 OCR 行，无坐标）。

=== 本脚本做什么 ===

1. 读 B 段输出的 OCR 行，按题号切题、按选项标记切选项；
2. 判定题型（single / fill / judgment / short_answer）；
3. 拼装答案（来自答案册速查表或外部答案 JSON）；
4. 产出与既有 100 题完全同构的 JSONL，交给 D 段导入；
5. 输出质检报告（缺答案、单选项数异常、公式待补等），不写数据库。

用法（仓库根目录）：

    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\c_structure.py ^
        --pdf "库课必刷2000 数学" --subject 数学 --pages 122-123 ^
        --answer-pdf "数学答案" --answer-pages 90-91

    # 只解析答案册、导出答案映射，供人工核对
    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\c_structure.py ^
        --answers-only --pdf "数学答案" --pages 78-90 --out-answers _work\\6.9.11\\answers_math.json
"""

import argparse
import json
import pathlib
import re
import sys

def _find_root():
    """向上找含 backend/manage.py 的目录，避免依赖脚本所在层数。"""
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "backend" / "manage.py").exists():
            return parent
    raise SystemExit("找不到项目根（需要 backend/manage.py）")


ROOT = _find_root()
OCR_DIR = ROOT / "_work" / "6.9.11" / "ocr"
OUT_DIR = ROOT / "_work" / "6.9.11" / "extracted"

# ---------- 正则 ----------

RE_QUESTION_START = re.compile(r"^\s*(\d{1,3})\s*[.．、]\s*")
RE_OPTION = re.compile(r"^\s*[（(]?\s*([A-D])\s*[)）.．、]\s*")
RE_OPTION_INLINE = re.compile(r"([A-D])\s*[.．、]\s*")
RE_SECTION_HEADER = re.compile(
    r"^\s*(第[一二三四五六七八九十百]+[节章]|刷(要点|基础|真题|提高)|章节要点特训|"
    r"参考答案|答案|解析|速查|单项选择|填空题|判断题|计算题|证明题|解答题)"
)
RE_FILL_BLANK = re.compile(r"_{3,}|＿{2,}")
RE_JUDGE_PAREN = re.compile(r"[（(]\s*[)）]\s*$")
RE_ANSWER_RANGE = re.compile(r"(\d{1,3})\s*[-~～]\s*(\d{1,3})\s*[:：]?\s*([A-D]{2,26})")
RE_ANSWER_PAIR = re.compile(r"(?<!\d)(\d{1,3})\s*[.．、:：]\s*([A-D])(?![A-Za-z])")
RE_SQRT_ANSWER_RANGE = re.compile(r"(\d{1,3})\s*[-~～]\s*(\d{1,3})\s*[:：]?\s*([√×✓✗]{2,26})")

MATH_HINTS = ("\\", "^", "_{", "∫", "∑", "√", "≤", "≥", "≠", "∞", "π", "θ", "α", "β", "λ", "∂")
SUBJECT_FILE_HINTS = ("C语言", "数学")


# ---------- 读取 OCR 输出 ----------


def page_file(pdf_stem, page_no):
    base = OCR_DIR / pdf_stem
    js = base / ("p%03d.json" % page_no)
    if js.exists():
        return js, "json"
    txt = base / ("p%03d.txt" % page_no)
    if txt.exists():
        return txt, "txt"
    return None, None


def load_lines(pdf_stem, page_no):
    """返回 [{'text': str, 'box': [...]|None, 'conf': float|None}]，按阅读顺序。"""
    path, kind = page_file(pdf_stem, page_no)
    if path is None:
        return None
    if kind == "json":
        data = json.loads(path.read_text(encoding="utf-8"))
        lines = []
        for item in data.get("lines", []):
            text = (item.get("text") or "").strip()
            if text:
                lines.append({"text": text, "box": item.get("box"), "conf": item.get("conf")})
        if lines and all(l["box"] for l in lines):
            # 有坐标时按 y 再 x 排序，避免 OCR 乱序
            lines.sort(key=lambda l: (round(l["box"][1] / 10), l["box"][0]))
        return lines
    lines = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        text = raw.strip()
        if text:
            lines.append({"text": text, "box": None, "conf": None})
    return lines


# ---------- 答案册解析 ----------


_SEP_TRANS = str.maketrans({
    "\u4e00": "-",  # 汉字 一
    "\u2014": "-",  # em dash —
    "\u2013": "-",  # en dash –
    "\uff5e": "-",  # 全角 ～
    "\uff0d": "-",  # 全角 －
    "\u301c": "-",  # 〜
    "\u223c": "-",  # ∼
})


def normalize_ocr_punct(text):
    """OCR 常把范围连接符识别成 一 / — / ～ 等，统一成 '-'，否则答案区间正则全部失效。"""
    return (text or "").translate(_SEP_TRANS)


RE_DETAIL_ANCHOR = re.compile(r"^\s*(\d{1,3})\s*[.．、]\s*[【\[]")
RE_DETAIL_MARK = re.compile(r"([A-D])\s*[（(]\s*([V√✓/对])\s*[)）]")


def parse_answer_details(lines):
    """从「N.【精析】」详解块里，找被标为正确的选项（(V)/(√)/(/)）。

    该书的详解会把错项标 (X)、对项标 (V)。覆盖率不高，作为速查表的兜底。
    """
    answers = {}
    current = None
    for line in lines:
        text = normalize_ocr_punct(line["text"])
        m = RE_DETAIL_ANCHOR.match(text)
        if m:
            current = int(m.group(1))
            marks = RE_DETAIL_MARK.findall(text)
            if marks:
                answers[current] = marks[-1][0]
            continue
        if current is None:
            continue
        marks = RE_DETAIL_MARK.findall(text)
        if marks and current not in answers:
            answers[current] = marks[-1][0]
    return answers


def parse_answer_lines(lines):
    """从答案册 OCR 行里抽取 {seq: 'A'} 或 {seq: 'T'/'F'}。

    支持三类写法：
      1-5 CABDB          → 1..5 依次 C A B D B
      12.C  13、A        → 单题
      1-5 √××√√          → 判断题
    """
    answers = {}
    for line in lines:
        text = normalize_ocr_punct(line["text"])
        for m in RE_ANSWER_RANGE.finditer(text):
            lo, hi, letters = int(m.group(1)), int(m.group(2)), m.group(3)
            for offset, ch in enumerate(letters):
                seq = lo + offset
                if seq <= hi:
                    answers[seq] = ch
        for m in RE_SQRT_ANSWER_RANGE.finditer(text):
            lo, hi, marks = int(m.group(1)), int(m.group(2)), m.group(3)
            for offset, ch in enumerate(marks):
                seq = lo + offset
                if seq <= hi:
                    answers[seq] = "T" if ch in "√✓" else "F"
        for m in RE_ANSWER_PAIR.finditer(text):
            answers.setdefault(int(m.group(1)), m.group(2))
    return answers


# ---------- 切题 ----------


def normalize(text):
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_questions(lines):
    """把一行行 OCR 文本切成 [{seq, blocks:[str,...]}]。"""
    questions = []
    current = None
    for item in lines:
        text = normalize(item["text"])
        if not text:
            continue
        box = item.get("box")
        # 页眉/页脚：坐标在页面最上 4% 或最下 4% 的短行，直接丢弃
        if box and len(text) <= 12:
            y0, y1 = box[1], box[3]
            if y0 is not None and y1 is not None:
                pass  # 未传页面高度时不做比例判断，交由页眉正则
        if RE_SECTION_HEADER.match(text):
            continue

        m = RE_QUESTION_START.match(text)
        if m:
            seq = int(m.group(1))
            body = text[m.end():].strip()
            # 跳过 “P264”“第3页” 这类被误判为题号的行
            if seq <= 0 or seq > 999:
                m = None
            else:
                if current is not None:
                    questions.append(current)
                current = {"seq": seq, "blocks": [body] if body else []}
                continue

        if current is not None:
            current["blocks"].append(text)
    if current is not None:
        questions.append(current)
    return questions


def build_question(block, subject, pdf_stem, answer_pdf, page_from, page_to, answers,
                   seq_offset=0):
    seq = block["seq"] + seq_offset
    texts = block["blocks"]
    if not texts:
        return None

    stem_parts = []
    options = []
    for text in texts:
        # 顺序很重要：先判「一行挤多个选项」，否则 RE_OPTION.match 会把行首的 A. 当成唯一选项，
        # 把 B/C/D 全部吞进 A 的内容里（实测踩过）。
        inline = list(RE_OPTION_INLINE.finditer(text))
        if len(inline) >= 2 and not options:
            for idx, hit in enumerate(inline):
                start = hit.end()
                end = inline[idx + 1].start() if idx + 1 < len(inline) else len(text)
                body = text[start:end].strip(" ，,;；")
                if body:
                    options.append({"label": hit.group(1), "content": body})
            if len(options) >= 2:
                continue
            options = []  # 拆失败则回退
        m = RE_OPTION.match(text)
        if m:
            options.append({"label": m.group(1), "content": text[m.end():].strip()})
            continue
        if options:
            # 选项的续行
            options[-1]["content"] = (options[-1]["content"] + " " + text).strip()
        else:
            stem_parts.append(text)

    content = normalize(" ".join(stem_parts))
    if not content:
        return None

    # 题型判定
    if len(options) >= 2:
        qtype = "single"
    elif RE_FILL_BLANK.search(content):
        qtype = "fill"
    elif RE_JUDGE_PAREN.search(content):
        qtype = "judgment"
    else:
        qtype = "short_answer"

    needs_fix = []
    raw_answer = answers.get(seq)
    if raw_answer is None:
        answer_obj = {}
        needs_fix.append("缺答案（答案映射未覆盖 seq=%d，需按栏目提供 --answers-file）" % seq)
    elif qtype == "judgment" or raw_answer in ("T", "F"):
        answer_obj = {("T" if raw_answer == "T" else "F"): True}
        qtype = "judgment" if qtype == "judgment" else qtype
    elif qtype == "single" and str(raw_answer) in ("A", "B", "C", "D"):
        answer_obj = {str(raw_answer): True}
    else:
        # 速查页给的是「单项选择题」字母答案。同一 seq 在填空/解答题里是另一道题，
        # 把字母套上去就是错答案——错答案比缺答案更糟，宁可留空待补。
        answer_obj = {}
        needs_fix.append(
            "答案映射字母(%s)与题型(%s)不符，拒绝注入以免错答案" % (raw_answer, qtype)
        )

    if qtype == "single" and len(options) < 2:
        needs_fix.append("选项解析异常（只识别到 %d 个选项）" % len(options))

    # 质量门禁：选项残缺/重复、或答案字母根本不在选项里时，导入命令必报 failed。
    # 这类题（多为公式型 OCR 乱码）即便导进去也是错题，宁可留空待人工修。
    if answer_obj and qtype == "single" and options:
        labels = [o["label"] for o in options]
        problems = []
        if len(labels) != len(set(labels)):
            problems.append("label重复")
        if any(not o["content"] for o in options):
            problems.append("选项内容为空")
        hit = [k for k, v in answer_obj.items() if v]
        if hit and hit[0] not in labels:
            problems.append("答案%s不在选项中" % hit[0])
        if problems:
            answer_obj = {}
            needs_fix.append("选项结构异常(%s)，答案留空不导入" % ",".join(problems))

    # 公式待补标记（本地 OCR 给不出 LaTeX）
    mathy = any(h in content for h in MATH_HINTS) or any(
        any(h in o["content"] for h in MATH_HINTS) for o in options
    )
    if mathy:
        needs_fix.append("公式/符号需人工或专门工具转 LaTeX")

    confidence = "high"
    if needs_fix:
        confidence = "medium" if len(needs_fix) == 1 else "low"

    return {
        "subject": subject,
        "source_file": pdf_stem + ".pdf",
        "answer_source_file": (answer_pdf + ".pdf") if answer_pdf else "",
        "page_from": page_from,
        "page_to": page_to,
        "seq": seq,
        "question_type": qtype,
        "content": content,
        "content_latex": "",
        "options": [
            {"label": o["label"], "content": normalize(o["content"]), "content_latex": ""}
            for o in options
        ],
        "answer": json.dumps(answer_obj, ensure_ascii=False),
        "answer_latex": "",
        "explanation": "",
        "ocr_confidence": confidence,
        "needs_manual_fix": needs_fix,
        "raw_ocr_snippet": texts[0][:80],
        "answer_page": None,
    }


# ---------- 主流程 ----------


def parse_pages(expr, default):
    if not expr:
        return default
    out = []
    for chunk in expr.split(","):
        chunk = chunk.strip()
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk)
        if m:
            out.extend(range(int(m.group(1)), int(m.group(2)) + 1))
        elif chunk.isdigit():
            out.append(int(chunk))
    return sorted(set(out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True, help="题册 PDF 名（不含 .pdf），对应 OCR 目录名")
    ap.add_argument("--subject", help="学科名，如 数学 / C程序设计")
    ap.add_argument("--pages", help="处理页范围，如 122-123")
    ap.add_argument("--answer-pdf", help="答案册 PDF 名（不含 .pdf）")
    ap.add_argument("--answer-pages", help="答案册页范围")
    ap.add_argument("--answers-only", action="store_true", help="只解析答案册，导出答案映射")
    ap.add_argument("--out-answers", help="答案映射输出路径（JSON）")
    ap.add_argument("--out", help="JSONL 输出路径（默认自动命名）")
    ap.add_argument("--allow-inline-answers", action="store_true",
                    help="允许直接用答案页的页内题号匹配（危险：多栏目各自从 1 编号会串味，"
                         "默认关闭；推荐用 --answers-file 显式注入按栏目隔离的映射）")
    ap.add_argument("--answers-file",
                    help="外部答案映射 JSON（{seq: 'A'}），用于按栏目隔离答案，避免多栏目 seq 串味")
    ap.add_argument("--answers-pages",
                    help="答案映射适用的题册页范围（如 122）。同一段题册含多个栏目且 seq 各自从 1 "
                         "重新编号时必须限定，否则其他栏目会被套上错答案")
    ap.add_argument("--seq-offset", type=int, default=0,
                    help="题号偏移。默认 0=用书上的页内题号；答案册速查表也用同一编号口径")
    args = ap.parse_args()

    if args.answers_only:
        if not args.answer_pages:
            raise SystemExit("--answers-only 需要 --answer-pages")
        merged = {}
        pages = parse_pages(args.answer_pages, [])
        missing = []
        for page_no in pages:
            lines = load_lines(args.pdf, page_no)
            if lines is None:
                missing.append(page_no)
                continue
            merged.update(parse_answer_lines(lines))
        if missing:
            print("警告：这些答案页没有 OCR 产物: %s" % missing)
        out = pathlib.Path(args.out_answers) if args.out_answers else OUT_DIR / "answers.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(merged, ensure_ascii=False, indent=1, sort_keys=True),
                       encoding="utf-8")
        print("答案条目 %d 条 → %s" % (len(merged), out))
        return 0

    if not args.subject:
        raise SystemExit("需要 --subject")
    pages = parse_pages(args.pages, [])
    if not pages:
        raise SystemExit("需要 --pages")

    answers = {}
    detail_answers = {}
    if args.answers_file:
        ext_answers = json.loads(pathlib.Path(args.answers_file).read_text(encoding="utf-8"))
        # JSON 对象的键一定是字符串，而 build_question 用 int seq 取值，必须先转 int，
        # 否则映射全部落空（实测：注入 16 条后缺答案仍是 102）。
        ext_answers = {int(k): v for k, v in ext_answers.items()}
        answers.update(ext_answers)
        print("已加载外部答案 %d 条：%s" % (len(ext_answers), args.answers_file))
    if args.answer_pdf and args.answer_pages and not args.allow_inline_answers:
        print("⚠️ 已跳过答案页的页内题号匹配（多栏目题号会串味，会产生错答案）。")
        print("   如需使用请加 --allow-inline-answers；推荐改用 --answers-file 注入按栏目隔离的映射。")
    if args.answer_pdf and args.answer_pages and args.allow_inline_answers:
        for page_no in parse_pages(args.answer_pages, []):
            lines = load_lines(args.answer_pdf, page_no)
            if not lines:
                continue
            # 速查表权威；详解式 (V) 作为兜底
            for seq, letter in parse_answer_details(lines).items():
                detail_answers.setdefault(seq, letter)
            answers.update(parse_answer_lines(lines))
    for seq, letter in detail_answers.items():
        answers.setdefault(seq, letter)
    if args.answer_pdf:
        print("答案解析：速查/外部 %d 条，详解兜底 %d 条，合计 %d 条"
              % (len(answers) - len([k for k in detail_answers if k in answers and answers[k] == detail_answers[k]]),
                 len(detail_answers), len(answers)))
    answers_pages = parse_pages(args.answers_pages, None) if args.answers_pages else None
    if answers_pages:
        print("答案映射仅适用于题册页: %s（其余页不套用，避免栏目串味）" % answers_pages)

    out_path = pathlib.Path(args.out) if args.out else (
        OUT_DIR / ("%s_%d-%d_ocr.jsonl" % (args.subject, pages[0], pages[-1]))
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    total = 0
    report = {"pages_missing": [], "no_answer": 0, "single_without_options": 0,
              "math_flagged": 0, "by_type": {}}
    with out_path.open("w", encoding="utf-8") as fh:
        for page_no in pages:
            lines = load_lines(args.pdf, page_no)
            if lines is None:
                report["pages_missing"].append(page_no)
                continue
            # 映射按栏目准备，只作用于该栏目所在页；其他栏目 seq 重新编号，套用必错。
            page_answers = answers if (answers_pages is None or page_no in answers_pages) else {}
            for block in split_questions(lines):
                row = build_question(block, args.subject, args.pdf,
                                     args.answer_pdf, page_no, page_no, page_answers,
                                     seq_offset=args.seq_offset)
                if not row:
                    continue
                total += 1
                report["by_type"][row["question_type"]] = report["by_type"].get(row["question_type"], 0) + 1
                if not json.loads(row["answer"]):
                    report["no_answer"] += 1
                if row["question_type"] == "single" and len(row["options"]) < 2:
                    report["single_without_options"] += 1
                if any("公式" in n for n in row["needs_manual_fix"]):
                    report["math_flagged"] += 1
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    print("=== C 段结果 ===")
    print("  输出 = %s" % out_path.relative_to(ROOT))
    print("  题数 = %d" % total)
    print("  题型 = %s" % report["by_type"])
    print("  缺答案 = %d" % report["no_answer"])
    print("  单选但选项不足 = %d" % report["single_without_options"])
    print("  公式待补 = %d" % report["math_flagged"])
    if report["pages_missing"]:
        print("  缺 OCR 产物的页 = %s" % report["pages_missing"])
    if total == 0:
        print("  ⚠️ 一题都没有切出来，检查 B 段输出格式是否符合契约")
    return 0


if __name__ == "__main__":
    sys.exit(main())
