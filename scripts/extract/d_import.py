#!/usr/bin/env python3
"""D 段：把 C 段产出的 JSONL 批量导入项目库（复用官方 import_questions，幂等）。

为什么不自己写写库逻辑：导入命令已经处理了去重（学科+归一化题干+题型 + content_hash 兜底）、
needs_review、知识点挂接、ImportBatch 溯源。这里只做「调度 + 校验 + 报告」。

用法（仓库根目录，用项目 venv 的 python）：

    # 只演练，不写库
    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\d_import.py --dry-run

    # 正式导入全部 *_ocr.jsonl（每文件先 dry-run，再正式，再幂等复跑）
    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\d_import.py --apply

    # 只导某几个文件
    backend\\.venv\\Scripts\\python.exe _work\\6.9.11\\pipeline\\d_import.py --apply --files "数学_122-123_ocr.jsonl"

产物：_work/import_report.json（每文件的 total/success/duplicate/failed + 耗时）
"""

import argparse
import difflib
import json
import pathlib
import re
import sqlite3
import subprocess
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
BACKEND = ROOT / "backend"
MANAGE = BACKEND / "manage.py"
EXTRACT_DIR = ROOT / "_work" / "6.9.11" / "extracted"
REPORT = ROOT / "_work" / "6.9.11" / "import_report.json"

RE_SUMMARY = re.compile(
    r"total=(\d+)\s+success=(\d+)\s+duplicate=(\d+)\s+failed=(\d+)"
)

DB_PATH = BACKEND / "db.sqlite3"
FUZZY_THRESHOLD = 0.90


def _normalize(text):
    """与导入命令同口径的粗归一化：NFKC + 去空白 + 去题号前缀。"""
    import unicodedata
    text = unicodedata.normalize("NFKC", text or "")
    text = re.sub(r"^\s*\d{1,3}\s*[.．、]\s*", "", text)
    text = re.sub(r"\s+", "", text)
    return text


def load_existing():
    """只读打开本地库，取 (subject, question_type, normalized_content)。"""
    if not DB_PATH.exists():
        return {}
    con = sqlite3.connect("file:%s?mode=ro" % DB_PATH, uri=True)
    try:
        rows = con.execute(
            "select s.name, q.question_type, q.content from questions_question q "
            "join questions_subject s on s.id = q.subject_id"
        ).fetchall()
    finally:
        con.close()
    index = {}
    for subj, qtype, content in rows:
        index.setdefault((subj, qtype), []).append(_normalize(content))
    return index


def fuzzy_duplicates(src, existing):
    """返回疑似重复：与库内同科同题型题干相似度 >= 阈值。"""
    suspects = []
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        pool = existing.get((row.get("subject"), row.get("question_type"))) or []
        target = _normalize(row.get("content"))
        if not target or not pool:
            continue
        best = 0.0
        near = None
        for cand in pool:
            if abs(len(cand) - len(target)) > max(8, int(len(target) * 0.3)):
                continue
            ratio = difflib.SequenceMatcher(None, target, cand).ratio()
            if ratio > best:
                best, near = ratio, cand
        if best >= FUZZY_THRESHOLD:
            suspects.append({
                "seq": row.get("seq"),
                "similarity": round(best, 3),
                "content": target[:60],
                "near": (near or "")[:60],
            })
    return suspects


def run_import(src, batch_name, dry_run):
    cmd = [
        sys.executable, str(MANAGE), "import_questions",
        "--file", str(src), "--batch-name", batch_name,
    ]
    if dry_run:
        cmd.append("--dry-run")
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=str(BACKEND), capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    elapsed = time.time() - t0
    out = (proc.stdout or "") + (proc.stderr or "")
    stats = {"total": 0, "success": 0, "duplicate": 0, "failed": 0}
    for line in out.splitlines():
        m = RE_SUMMARY.search(line)
        if m:
            stats = dict(zip(("total", "success", "duplicate", "failed"),
                             (int(x) for x in m.groups())))
    return proc.returncode, stats, elapsed, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只演练，不写库")
    ap.add_argument("--apply", action="store_true", help="正式导入")
    ap.add_argument("--files", nargs="*", help="只处理指定文件名（不含目录）")
    ap.add_argument("--limit", type=int, help="最多处理几个文件")
    ap.add_argument("--skip-idempotent", action="store_true",
                    help="跳过正式导入后的幂等复跑（默认会跑）")
    ap.add_argument("--batch-prefix", default="OCR import",
                    help="ImportBatch 批次名前缀")
    ap.add_argument("--allow-fuzzy", action="store_true",
                    help="允许导入疑似重复的题（默认拦截：生成过滤后文件再导入）")
    args = ap.parse_args()

    if not args.dry_run and not args.apply:
        raise SystemExit("请给 --dry-run 或 --apply")
    if not MANAGE.exists():
        raise SystemExit("找不到 %s" % MANAGE)

    targets = sorted(EXTRACT_DIR.glob("*_ocr.jsonl")) if EXTRACT_DIR.exists() else []
    if args.files:
        wanted = set(args.files)
        targets = [p for p in targets if p.name in wanted]
    if args.limit:
        targets = targets[: args.limit]
    if not targets:
        raise SystemExit("没有可导入的 *_ocr.jsonl（先跑 C 段）")

    existing = load_existing()
    print("库内已有题干索引：%d 组（学科+题型）" % len(existing))

    report = {"started": time.strftime("%Y-%m-%d %H:%M:%S"),
              "mode": "dry-run" if args.dry_run else "apply",
              "files": []}
    grand = {"total": 0, "success": 0, "duplicate": 0, "failed": 0}

    for idx, src in enumerate(targets, 1):
        rows = sum(1 for line in src.read_text(encoding="utf-8").splitlines() if line.strip())
        label = "%s %s" % (args.batch_prefix, src.stem)
        print("[%d/%d] %s（%d 题）" % (idx, len(targets), src.name, rows))

        # 先把"缺答案"的题分离出去：import_questions 会判它们 failed，
        # 而错答案比缺答案更糟，所以既不导入、也不猜。
        src_for_import = src
        noanswer_rows = []
        has_answer_rows = []
        for line in src.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            try:
                ans = json.loads(row.get("answer") or "{}")
            except (ValueError, TypeError):
                ans = {}
            (has_answer_rows if ans else noanswer_rows).append(line)
        if noanswer_rows:
            na_path = src.with_name(src.stem + "_noanswer.jsonl")
            na_path.write_text("\n".join(noanswer_rows) + "\n", encoding="utf-8")
            src_for_import = src.with_name(src.stem + "_answered.jsonl")
            src_for_import.write_text("\n".join(has_answer_rows) + ("\n" if has_answer_rows else ""),
                                      encoding="utf-8")
            print("   缺答案 %d 题 → %s（不导入）" % (len(noanswer_rows), na_path.name))
            if not has_answer_rows:
                print("   本文件全部缺答案，跳过（等答案映射）")
                report["files"].append({
                    "file": src.name, "rows": rows,
                    "noanswer": len(noanswer_rows),
                    "skipped": "all_noanswer",
                })
                continue

        suspects = fuzzy_duplicates(src_for_import, existing)
        if suspects:
            print("   ⚠️ 疑似与库内重复 %d 题（相似度≥%.2f，仅供参考）"
                  % (len(suspects), FUZZY_THRESHOLD))
            for s in suspects[:3]:
                print("      seq=%s sim=%.3f %s" % (s["seq"], s["similarity"], s["content"]))

        rc, stats, elapsed, out = run_import(src_for_import, label, dry_run=True)
        print("   dry-run: rc=%d %s %.1fs" % (rc, stats, elapsed))
        entry = {"file": src.name, "rows": rows,
                 "noanswer": len(noanswer_rows), "dry_run": stats,
                 "dry_run_rc": rc, "elapsed_dry": round(elapsed, 2),
                 "fuzzy_suspects": len(suspects),
                 "fuzzy_samples": suspects[:5]}
        if args.dry_run:
            for k in ("total", "success", "duplicate", "failed"):
                grand[k] += stats.get(k, 0)
        if rc != 0:
            entry["error"] = out.strip().splitlines()[-1][:300] if out.strip() else "unknown"
            report["files"].append(entry)
            continue

        if args.apply:
            import_src = src_for_import
            excluded = 0
            if suspects and not args.allow_fuzzy:
                # 生成"剔除疑似重复"的临时文件再导入，原文件不动
                keep = []
                # 按 seq 排除即可：疑似清单由同一文件生成，seq 在文件内唯一。
                # 不要拿 content 比对——疑似清单里的 content 是截断过的，长度不同会漏。
                suspect_seqs = {s["seq"] for s in suspects}
                for line in src_for_import.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if row.get("seq") in suspect_seqs:
                        excluded += 1
                        continue
                    keep.append(line)
                import_src = src_for_import.with_name(src_for_import.stem + "_filtered.jsonl")
                import_src.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
                print("   已剔除疑似重复 %d 题，剩余 %d 题 → %s"
                      % (excluded, len(keep), import_src.name))
                entry["excluded_fuzzy"] = excluded
                if not keep:
                    print("   全部被判为疑似重复，跳过导入（需人工核对后加 --allow-fuzzy）")
                    report["files"].append(entry)
                    continue

            rc2, stats2, elapsed2, out2 = run_import(import_src, label, dry_run=False)
            print("   导入: rc=%d %s %.1fs" % (rc2, stats2, elapsed2))
            entry.update({"import": stats2, "import_rc": rc2,
                          "elapsed_import": round(elapsed2, 2)})
            if rc2 != 0:
                entry["error"] = out2.strip().splitlines()[-1][:300] if out2.strip() else "unknown"
            elif not args.skip_idempotent:
                rc3, stats3, elapsed3, _ = run_import(import_src, label + " 幂等复跑", dry_run=False)
                entry["idempotent"] = stats3
                ok = stats3.get("success") == 0 and stats3.get("duplicate") == stats2.get("success")
                entry["idempotent_ok"] = ok
                print("   幂等: rc=%d %s → %s" % (rc3, stats3, "OK" if ok else "⚠️ 不一致"))
            for k in ("total", "success", "duplicate", "failed"):
                grand[k] += stats2.get(k, 0)
        report["files"].append(entry)

    report["totals"] = grand
    report["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== D 段汇总（%s）===" % report["mode"])
    print("  文件数 = %d" % len(targets))
    print("  累计 = %s" % grand)
    if args.apply:
        ok_files = sum(1 for f in report["files"] if f.get("idempotent_ok"))
        print("  幂等通过 = %d / %d" % (ok_files, len(targets)))
    print("  报告 = %s" % REPORT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
