"""每日试卷抽题算法（纯逻辑，可独立测试）。

本模块不依赖 Django ORM：输入为题目数据列表与历史使用 ID 集合，
输出明确的「选题结果 / 不足报告」。随机源可注入，保证测试可重复。

业务规则（来自 6.9 任务书）：
  - 简单 6 / 中等 10 / 困难 4，合计 20，不静默降低配比；
  - 优先选择近 30 天未使用过的题目；
  - 未重复候选不足时，允许从历史候选中补足，但必须明确报告复用数量；
  - 若某难度「未重复 + 历史」总量仍不足目标，返回不足结果，不生成试卷；
  - 区分未重复候选数、历史候选数、可抽取数、缺少数。
"""

import random
from datetime import date, timedelta

# 难度目标：1=简单 2=中等 3=困难
DIFFICULTY_TARGETS = {1: 6, 2: 10, 3: 4}
TOTAL_TARGET = 20
RECENT_DAYS = 30


def recent_cutoff_date(target_date, days=RECENT_DAYS):
    """近 N 天窗口的起始日期（含）。

    查询目标生成日期之前完整的 N 个自然日，不包含目标日期当天。
    配合调用方的 [cutoff, target) 左闭右开过滤，恰好覆盖 N 个自然日历史。

    days=30、target_date=2026-12-30 时返回 2026-11-30，
    即 paper_date >= 2026-11-30 且 < 2026-12-30 的试卷视为「近 30 天」内使用过。
    """
    if days < 1:
        raise ValueError("days 必须 >= 1")
    return target_date - timedelta(days=days)


def _normalize_candidates(candidates):
    """把候选题目标准化为 (id, difficulty) 元组列表；忽略无效项。"""
    normalized = []
    seen = set()
    for item in candidates or []:
        question_id = item["id"] if isinstance(item, dict) else item.id
        difficulty = item["difficulty"] if isinstance(item, dict) else item.difficulty
        try:
            difficulty = int(difficulty)
        except (TypeError, ValueError):
            continue
        if question_id in seen:
            continue
        seen.add(question_id)
        normalized.append((question_id, difficulty))
    return normalized


def select_paper_questions(candidates, recently_used_ids, targets=None, rng=None):
    """按难度配比抽题并返回结构化结果。

    参数:
        candidates: 候选题目列表，元素为 dict(id=..., difficulty=...) 或具备
                    同名属性的对象；这里应只传入「符合参与条件」的题目。
        recently_used_ids: 近 30 天已使用过的题目 ID 集合（可迭代）。
        targets: {难度: 目标数量}，默认 {1:6, 2:10, 3:4}。
        rng: 随机源，需提供 sample(population, k)，默认 random.Random()；
             测试时传入 random.Random(seed) 即可复现。

    返回 dict:
        ok: 是否可以生成完整试卷（所有难度都达到目标）
        selected_ids: 选题 ID 列表，顺序为简单 -> 中等 -> 困难（稳定保存）
        selected_by_difficulty: {难度: [ID, ...]}
        by_difficulty: {
            难度: {
                target, fresh_candidates, history_candidates,
                available, missing, selected, reused,
            }
        }
        total_selected / total_missing / total_reused
        message: 人类可读的结果说明
    """
    targets = dict(targets or DIFFICULTY_TARGETS)
    rng = rng if rng is not None else random.Random()
    used = set(recently_used_ids or [])

    pools = {d: [] for d in targets}
    for question_id, difficulty in _normalize_candidates(candidates):
        if difficulty in pools:
            pools[difficulty].append(question_id)

    by_difficulty = {}
    selected_by_difficulty = {}
    all_selected = []
    for difficulty in sorted(targets):
        need = int(targets[difficulty])
        pool = pools[difficulty]
        fresh = [qid for qid in pool if qid not in used]
        history = [qid for qid in pool if qid in used]

        take_fresh = min(need, len(fresh))
        picked_fresh = rng.sample(fresh, take_fresh)
        remain = need - take_fresh
        take_history = min(remain, len(history))
        picked_history = rng.sample(history, take_history)

        picked = picked_fresh + picked_history
        selected_by_difficulty[difficulty] = picked
        all_selected.extend(picked)

        by_difficulty[difficulty] = {
            "target": need,
            "fresh_candidates": len(fresh),
            "history_candidates": len(history),
            "available": len(pool),
            "missing": need - len(picked),
            "selected": len(picked),
            "reused": len(picked_history),
        }

    total_selected = len(all_selected)
    total_missing = sum(item["missing"] for item in by_difficulty.values())
    total_reused = sum(item["reused"] for item in by_difficulty.values())
    ok = total_missing == 0

    if ok:
        reused_note = (
            "；其中复用近 30 天题目 %d 道（已明确标记）" % total_reused
            if total_reused
            else ""
        )
        message = "已按难度配比抽取 %d 道题%s" % (total_selected, reused_note)
    else:
        parts = [
            "%s缺 %d 题" % (
                {1: "简单", 2: "中等", 3: "困难"}.get(d, "难度%s" % d),
                item["missing"],
            )
            for d, item in sorted(by_difficulty.items())
            if item["missing"] > 0
        ]
        message = "题库不足，无法生成完整 %d 题试卷：%s" % (
            TOTAL_TARGET, "；".join(parts)
        )

    return {
        "ok": ok,
        "selected_ids": all_selected,
        "selected_by_difficulty": selected_by_difficulty,
        "by_difficulty": by_difficulty,
        "total_selected": total_selected,
        "total_missing": total_missing,
        "total_reused": total_reused,
        "message": message,
    }
