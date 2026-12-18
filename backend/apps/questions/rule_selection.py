"""6.9.43 按学科自定义规则抽题算法（纯逻辑，不依赖 ORM，可独立测试）。

输入候选题目（id / question_type / difficulty）、近 30 天已使用 ID 集合、
题型数量目标与难度数量目标，输出：
  - 是否可满足（题型计数与难度计数同时满足）；
  - 选中的题目 ID（按题型顺序 → 难度顺序，组内随机但可注入固定 rng 复现）；
  - 分题型 / 分难度 / 分单元格可用量与缺失量，供管理员预览与不足提示。

规则（与任务书 6.9.43 对齐）：
  - 只会从调用方传入的候选集抽题（调用方已限定 status=published 且
    review_status=approved，本模块不感知审核字段，也不做任何降级）；
  - 严格满足各题型目标数与各难度目标数，二者是二维约束，用最大流判定可行性；
  - 自定义规则**不复用**近 30 天已使用的题目：fresh 不足即判不足并明确报告
    （包含因近 30 天去重被排除的题目数量），绝不静默重复凑数；
  - 不足报告区分「题型不足」「难度不足」「组合约束不足」三类原因。
"""

import random

TYPE_ORDER = ("single", "multiple", "judgment", "fill", "short_answer")
TYPE_LABELS = {
    "single": "单选题",
    "multiple": "多选题",
    "judgment": "判断题",
    "fill": "填空题",
    "short_answer": "简答题",
}
DIFFICULTY_ORDER = ("1", "2", "3")
DIFFICULTY_LABELS = {"1": "简单", "2": "中等", "3": "困难"}


def _normalize_targets(counts, keys):
    """把配置里的计数归一化为 {key: int}，未提供键补 0。"""
    normalized = {key: 0 for key in keys}
    for raw_key, value in (counts or {}).items():
        key = str(raw_key)
        if key not in normalized:
            continue
        try:
            normalized[key] = int(value)
        except (TypeError, ValueError):
            normalized[key] = 0
    return normalized


def _max_flow(type_targets, diff_targets, capacities, rng_unused=None):
    """二分图最大流（Edmonds-Karp），返回 (maxflow, flow[type][diff])。

    源点 -> 题型（容量=题型目标）-> 难度（容量=该题型该难度可用题数）-> 汇点（容量=难度目标）。
    """
    types = [t for t in TYPE_ORDER if type_targets.get(t, 0) > 0]
    diffs = [d for d in DIFFICULTY_ORDER if diff_targets.get(d, 0) > 0]
    if not types or not diffs:
        return 0, {t: {d: 0 for d in DIFFICULTY_ORDER} for t in TYPE_ORDER}

    source = 0
    t_base = 1
    d_base = t_base + len(types)
    sink = d_base + len(diffs)
    size = sink + 1
    cap = [[0] * size for _ in range(size)]

    for i, t in enumerate(types):
        cap[source][t_base + i] = int(type_targets[t])
    for j, d in enumerate(diffs):
        cap[d_base + j][sink] = int(diff_targets[d])
    for i, t in enumerate(types):
        for j, d in enumerate(diffs):
            cap[t_base + i][d_base + j] = int(capacities.get(t, {}).get(d, 0))

    original = [row[:] for row in cap]
    flow = 0
    while True:
        parent = [-1] * size
        parent[source] = source
        queue = [source]
        head = 0
        while head < len(queue) and parent[sink] == -1:
            u = queue[head]
            head += 1
            for v in range(size):
                if parent[v] == -1 and cap[u][v] > 0:
                    parent[v] = u
                    queue.append(v)
                    if v == sink:
                        break
        if parent[sink] == -1:
            break
        # 找增广路瓶颈
        bottleneck = float("inf")
        v = sink
        while v != source:
            u = parent[v]
            bottleneck = min(bottleneck, cap[u][v])
            v = u
        v = sink
        while v != source:
            u = parent[v]
            cap[u][v] -= bottleneck
            cap[v][u] += bottleneck
            v = u
        flow += bottleneck

    flows = {t: {d: 0 for d in DIFFICULTY_ORDER} for t in TYPE_ORDER}
    for i, t in enumerate(types):
        for j, d in enumerate(diffs):
            used = original[t_base + i][d_base + j] - cap[t_base + i][d_base + j]
            flows[t][d] = used
    return flow, flows


def select_questions_by_rule(
    candidates, recently_used_ids, type_counts, difficulty_counts, rng=None
):
    """按自定义规则选题；详见模块 docstring。"""
    rng = rng if rng is not None else random.Random()
    used = set(recently_used_ids or [])
    type_targets = _normalize_targets(type_counts, TYPE_ORDER)
    diff_targets = _normalize_targets(difficulty_counts, DIFFICULTY_ORDER)
    total_required = sum(type_targets.values())

    fresh_pools = {
        t: {d: [] for d in DIFFICULTY_ORDER} for t in TYPE_ORDER
    }
    used_pools = {
        t: {d: 0 for d in DIFFICULTY_ORDER} for t in TYPE_ORDER
    }
    seen = set()
    for item in candidates or []:
        qid = item.get("id") if isinstance(item, dict) else getattr(item, "id", None)
        qtype = (
            item.get("question_type")
            if isinstance(item, dict)
            else getattr(item, "question_type", None)
        )
        difficulty = (
            item.get("difficulty")
            if isinstance(item, dict)
            else getattr(item, "difficulty", None)
        )
        if qid is None or qid in seen:
            continue
        seen.add(qid)
        if qtype not in fresh_pools:
            continue
        try:
            diff_key = str(int(difficulty))
        except (TypeError, ValueError):
            continue
        if diff_key not in DIFFICULTY_ORDER:
            continue
        if qid in used:
            used_pools[qtype][diff_key] += 1
        else:
            fresh_pools[qtype][diff_key].append(qid)

    capacities = {
        t: {d: len(fresh_pools[t][d]) for d in DIFFICULTY_ORDER}
        for t in TYPE_ORDER
    }
    max_assignable, flows = _max_flow(type_targets, diff_targets, capacities)
    total_missing = max(0, total_required - max_assignable)
    ok = total_missing == 0

    by_type = {}
    for t in TYPE_ORDER:
        fresh_avail = sum(len(fresh_pools[t][d]) for d in DIFFICULTY_ORDER)
        used_excluded = sum(used_pools[t][d] for d in DIFFICULTY_ORDER)
        target = type_targets[t]
        by_type[t] = {
            "label": TYPE_LABELS[t],
            "target": target,
            "fresh_candidates": fresh_avail,
            "used_excluded": used_excluded,
            "available": fresh_avail,
            "selected": sum(flows[t].values()),
            "missing": max(0, target - fresh_avail),
        }

    by_difficulty = {}
    for d in DIFFICULTY_ORDER:
        fresh_avail = sum(len(fresh_pools[t][d]) for t in TYPE_ORDER)
        used_excluded = sum(used_pools[t][d] for t in TYPE_ORDER)
        target = diff_targets[d]
        by_difficulty[d] = {
            "label": DIFFICULTY_LABELS[d],
            "target": target,
            "fresh_candidates": fresh_avail,
            "history_candidates": used_excluded,
            "used_excluded": used_excluded,
            "available": fresh_avail,
            "selected": sum(flows[t][d] for t in TYPE_ORDER),
            "missing": max(0, target - fresh_avail),
            "reused": 0,
        }

    cells = {
        t: {
            d: {
                "available": len(fresh_pools[t][d]),
                "used_excluded": used_pools[t][d],
                "selected": flows[t][d],
            }
            for d in DIFFICULTY_ORDER
        }
        for t in TYPE_ORDER
    }
    dedup_excluded = sum(
        used_pools[t][d] for t in TYPE_ORDER for d in DIFFICULTY_ORDER
    )

    selected_ids = []
    selected_by_type = {t: [] for t in TYPE_ORDER}
    selected_by_difficulty = {d: [] for d in DIFFICULTY_ORDER}

    if ok:
        for t in TYPE_ORDER:
            for d in DIFFICULTY_ORDER:
                take = flows[t][d]
                if take <= 0:
                    continue
                pool = sorted(fresh_pools[t][d])
                picked = pool if take >= len(pool) else rng.sample(pool, take)
                selected_by_type[t].extend(picked)
                selected_by_difficulty[d].extend(picked)
                selected_ids.extend(picked)
        message = "已按规则抽取 %d 题" % len(selected_ids)
    else:
        parts = []
        for t in TYPE_ORDER:
            item = by_type[t]
            if item["missing"] > 0:
                parts.append(
                    "%s缺 %d 题（需 %d，近 30 天可用 %d）"
                    % (TYPE_LABELS[t], item["missing"], item["target"], item["available"])
                )
        for d in DIFFICULTY_ORDER:
            item = by_difficulty[d]
            if item["missing"] > 0:
                parts.append(
                    "%s难度缺 %d 题（需 %d，近 30 天可用 %d）"
                    % (
                        DIFFICULTY_LABELS[d],
                        item["missing"],
                        item["target"],
                        item["available"],
                    )
                )
        if not parts and total_missing > 0:
            parts.append(
                "题型与难度组合无法同时满足，最多可抽取 %d 题，缺 %d 题"
                % (max_assignable, total_missing)
            )
        message = "题库不足，无法按规则生成 %d 题试卷：%s" % (
            total_required,
            "；".join(parts),
        )
        if dedup_excluded > 0:
            message += "（近 30 天已使用题目已排除 %d 道）" % dedup_excluded

    return {
        "ok": ok,
        "selected_ids": selected_ids,
        "selected_by_type": selected_by_type,
        "selected_by_difficulty": selected_by_difficulty,
        "by_type": by_type,
        "by_difficulty": by_difficulty,
        "cells": cells,
        "flows": flows,
        "total_required": total_required,
        "total_selected": max_assignable,
        "max_assignable": max_assignable,
        "total_missing": total_missing,
        "dedup_excluded": dedup_excluded,
        "message": message,
    }
