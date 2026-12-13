#!/usr/bin/env python3
"""B 段：把 A 段渲染的逐页 PNG 用本地 OCR 识别成带坐标的 OCR 行。

只用本地 RapidOCR（onnxruntime CPU），不调用任何外部服务。

用法（仓库根目录执行，用 .venv 的 python）：

    .venv/Scripts/python.exe scripts/extract/b_ocr.py \
        --pdf "库课必刷2000 数学" --pages 122-130 [--dpi 200] [--force] [--limit 2]

输入（A 段产物）：

    _work/pages/<pdf_stem>/pNNN.png        # NNN = 三位页码，如 p122.png

输出（符合 README §1 契约）：

    _work/ocr/<pdf_stem>/pNNN.json
    {
      "pdf": "<pdf_stem>", "page": 122, "dpi": 200,
      "lines": [{"text": "...", "box": [x0,y0,x1,y1], "conf": 0.97}, ...]
    }

设计要点：
- 幂等：目标 JSON 已存在且非 --force 时跳过（可续跑）；
- 失败隔离：单页 OCR 异常记入 _work/ocr/failed_pages.json，继续下一页；
- 逐页打印页数 / 行数 / 平均置信度 / 耗时，末尾汇总；
- 不渲染 PDF（只读 A 段 PNG）、不写数据库、不碰 _work 以外目录。
"""

import argparse
import json
import pathlib
import re
import sys
import time


def _find_root():
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "backend" / "manage.py").exists():
            return parent
    raise SystemExit("找不到项目根（需要 backend/manage.py）")


ROOT = _find_root()
PAGES_DIR = ROOT / "_work" / "6.9.11" / "pages"
OCR_DIR = ROOT / "_work" / "6.9.11" / "ocr"
FAILED_PATH = OCR_DIR / "failed_pages.json"


def parse_pages(expr):
    """'122-174' / '5' / '122,124,130-132' -> 有序页码列表（1 起）。"""
    picked = []
    for chunk in (expr or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if lo > hi:
                lo, hi = hi, lo
            picked.extend(range(lo, hi + 1))
        elif chunk.isdigit():
            picked.append(int(chunk))
        else:
            raise SystemExit("页码表达式无效: %r" % chunk)
    return list(dict.fromkeys(picked))


def load_failed():
    if FAILED_PATH.exists():
        try:
            data = json.loads(FAILED_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except (ValueError, OSError):
            pass
    return []


def save_failed(failed):
    FAILED_PATH.parent.mkdir(parents=True, exist_ok=True)
    FAILED_PATH.write_text(
        json.dumps(failed, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def mark_failed(failed, pdf_stem, page_no, reason):
    """记录失败页；同一页成功重跑后由 clear_failed 移除。"""
    failed[:] = [f for f in failed if not (f.get("pdf") == pdf_stem and f.get("page") == page_no)]
    failed.append({"pdf": pdf_stem, "page": page_no, "error": str(reason)[:300]})
    save_failed(failed)


def clear_failed(failed, pdf_stem, page_no):
    new = [f for f in failed if not (f.get("pdf") == pdf_stem and f.get("page") == page_no)]
    if len(new) != len(failed):
        failed[:] = new
        save_failed(failed)


def ocr_one(engine, png_path, dpi):
    """返回 (lines, avg_conf)。RapidOCR 结果项: [box(4点), text, score]。"""
    result, _ = engine(str(png_path))
    lines = []
    conf_sum = 0.0
    for item in result or []:
        if len(item) < 3:
            continue
        box, text, score = item[0], item[1], item[2]
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            rect = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
        except (TypeError, IndexError, ValueError):
            rect = None
        text = str(text).strip()
        if not text:
            continue
        conf = round(float(score), 4)
        conf_sum += conf
        lines.append({"text": text, "box": rect, "conf": conf})
    avg = (conf_sum / len(lines)) if lines else 0.0
    return lines, avg


def main():
    ap = argparse.ArgumentParser(description="B 段：本地 OCR（PNG -> JSON 行）")
    ap.add_argument("--pdf", required=True, help="PDF 名（不含 .pdf），对应 pages/ocr 目录名")
    ap.add_argument("--pages", help="页码范围，如 122-174 或 122,124,130-132")
    ap.add_argument("--dpi", type=int, default=200, help="写入 JSON 的 dpi 标记（默认 200）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的 OCR JSON")
    ap.add_argument("--limit", type=int, help="本次最多实际 OCR 多少页（用于冒烟测试）")
    args = ap.parse_args()

    pdf_stem = args.pdf
    pages = parse_pages(args.pages)
    if not pages:
        raise SystemExit("请给 --pages")

    page_dir = PAGES_DIR / pdf_stem
    if not page_dir.exists():
        raise SystemExit("A 段 PNG 目录不存在: %s（请先跑 a_render.py）" % page_dir)

    out_dir = OCR_DIR / pdf_stem
    out_dir.mkdir(parents=True, exist_ok=True)

    from rapidocr_onnxruntime import RapidOCR
    engine = RapidOCR()  # 模型加载一次，全批复用

    failed = load_failed()
    stat = {"plan": len(pages), "done": 0, "skip": 0, "fail": 0,
            "lines": 0, "conf_sum": 0.0, "limit": args.limit}
    t0 = time.time()

    for page_no in pages:
        if stat["limit"] is not None and stat["done"] >= stat["limit"]:
            break
        png = page_dir / ("p%03d.png" % page_no)
        out = out_dir / ("p%03d.json" % page_no)
        if out.exists() and not args.force:
            stat["skip"] += 1
            print("[p%03d] skip（已存在）" % page_no)
            continue
        if not png.exists():
            stat["fail"] += 1
            print("[p%03d] FAIL: 缺 PNG %s" % (page_no, png))
            mark_failed(failed, pdf_stem, page_no, "缺 PNG: %s" % png)
            continue
        tp = time.time()
        try:
            lines, avg = ocr_one(engine, png, args.dpi)
            payload = {
                "pdf": pdf_stem,
                "page": page_no,
                "dpi": args.dpi,
                "lines": lines,
            }
            # 原子写：先写临时文件再改名，避免中断留下半截 JSON
            tmp = out.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(out)
            stat["done"] += 1
            stat["lines"] += len(lines)
            stat["conf_sum"] += avg
            clear_failed(failed, pdf_stem, page_no)
            print("[p%03d] OK 行数=%d 平均置信度=%.3f 耗时=%.1fs"
                  % (page_no, len(lines), avg, time.time() - tp))
        except Exception as exc:  # 单页失败不中断整批
            stat["fail"] += 1
            print("[p%03d] FAIL: %s" % (page_no, exc))
            mark_failed(failed, pdf_stem, page_no, repr(exc))

    avg_all = (stat["conf_sum"] / stat["done"]) if stat["done"] else 0.0
    print("\n=== B 段汇总 ===")
    print("  书 = %s" % pdf_stem)
    print("  计划 %d 页 / OCR %d 页 / 跳过 %d 页 / 失败 %d 页"
          % (stat["plan"], stat["done"], stat["skip"], stat["fail"]))
    print("  总行数 = %d / 平均置信度 = %.3f" % (stat["lines"], avg_all))
    print("  用时 = %.1fs" % (time.time() - t0))
    print("  失败记录 = %s" % FAILED_PATH.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
