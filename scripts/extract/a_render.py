#!/usr/bin/env python3
"""A 段：把扫描版 PDF 逐页渲染成 PNG（可选同时裁剪上下半页）。

用法（在仓库根目录执行）：

    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\a_render.py --pdf "库课必刷2000 数学.pdf"
    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\a_render.py --all
    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\a_render.py --pdf "库课必刷2000 数学.pdf" --pages 120-130

产物：

    _work/pages/<pdf_stem>/p001.png ...
    _work/pages/manifest.jsonl       每行一条：{pdf, page, png, width, height, dpi}

设计要点：
- 幂等：已存在的 PNG 默认跳过（--force 覆盖）；
- 可续跑：manifest 按 pdf+page 去重；
- 不写数据库、不碰 _work 以外目录；
- 单进程即可（542 页约 5–8 分钟），不引入并发复杂度。
"""

import argparse
import json
import pathlib
import re
import sys
import time

def _find_root():
    """向上找含 backend/manage.py 的目录，避免依赖脚本所在层数。"""
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "backend" / "manage.py").exists():
            return parent
    raise SystemExit("找不到项目根（需要 backend/manage.py）")


ROOT = _find_root()
PDF_DIR = ROOT / "_work" / "6.9.10" / "pdf"
OUT_DIR = ROOT / "_work" / "6.9.11" / "pages"
MANIFEST = OUT_DIR / "manifest.jsonl"


def parse_pages(expr, total):
    """'120-130' / '5' / '1-9,12,20-22' -> 有序页码列表（1 起）。"""
    if not expr:
        return list(range(1, total + 1))
    picked = []
    for chunk in expr.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            picked.extend(range(lo, hi + 1))
        elif chunk.isdigit():
            picked.append(int(chunk))
        else:
            raise SystemExit("页码表达式无效: %r" % chunk)
    return [p for p in dict.fromkeys(picked) if 1 <= p <= total]


def load_manifest_keys():
    keys = set()
    if MANIFEST.exists():
        for line in MANIFEST.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                keys.add((rec["pdf"], rec["page"]))
            except (ValueError, KeyError):
                continue
    return keys


def render_one(pdf_path, page_no, dpi, force, manifest_keys):
    import fitz  # pymupdf，延迟导入便于给出清晰报错

    stem = pdf_path.stem
    page_dir = OUT_DIR / stem
    page_dir.mkdir(parents=True, exist_ok=True)
    png = page_dir / ("p%03d.png" % page_no)

    if png.exists() and not force and (stem, page_no) in manifest_keys:
        return "skip", None

    doc = fitz.open(str(pdf_path))
    try:
        page = doc.load_page(page_no - 1)
        pix = page.get_pixmap(dpi=dpi)
        pix.save(str(png))
        rec = {
            "pdf": stem,
            "page": page_no,
            "png": str(png.relative_to(ROOT)).replace("\\", "/"),
            "width": pix.width,
            "height": pix.height,
            "dpi": dpi,
        }
    finally:
        doc.close()
    return "done", rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", help="PDF 文件名（在 _work/pdf 下）")
    ap.add_argument("--all", action="store_true", help="渲染全部 PDF")
    ap.add_argument("--pages", help="页码范围，如 120-130 或 1-9,12")
    ap.add_argument("--dpi", type=int, default=200, help="渲染 DPI，默认 200")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的 PNG")
    args = ap.parse_args()

    if not PDF_DIR.exists():
        raise SystemExit("PDF 目录不存在: %s" % PDF_DIR)
    if args.all:
        targets = sorted(PDF_DIR.glob("*.pdf"))
    elif args.pdf:
        p = PDF_DIR / args.pdf
        if not p.exists():
            raise SystemExit("找不到 PDF: %s" % p)
        targets = [p]
    else:
        raise SystemExit("请给 --pdf <文件名> 或 --all")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest_keys = load_manifest_keys()

    total_done = total_skip = total_plan = 0
    t0 = time.time()
    with MANIFEST.open("a", encoding="utf-8") as mf:
        for pdf_path in targets:
            import fitz

            doc = fitz.open(str(pdf_path))
            page_count = doc.page_count
            doc.close()

            pages = parse_pages(args.pages, page_count)
            print("[%s] 共 %d 页，本次处理 %d 页，dpi=%d"
                  % (pdf_path.name, page_count, len(pages), args.dpi))
            for page_no in pages:
                total_plan += 1
                state, rec = render_one(pdf_path, page_no, args.dpi, args.force, manifest_keys)
                if state == "skip":
                    total_skip += 1
                    continue
                mf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                mf.flush()
                manifest_keys.add((rec["pdf"], rec["page"]))
                total_done += 1
                if total_done % 25 == 0:
                    print("   已渲染 %d 页（%.1fs）" % (total_done, time.time() - t0))

    print("\n完成：新渲染 %d 页，跳过 %d 页，计划 %d 页，用时 %.1fs"
          % (total_done, total_skip, total_plan, time.time() - t0))
    print("manifest: %s" % MANIFEST.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
