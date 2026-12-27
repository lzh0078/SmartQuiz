"""每日出卷状态查询（完整/轻量 brief，只读不写库，6.9.63 拆自 paper_service.py）。"""

import random

from django.utils import timezone

from ..models import Subject
from ..paper_selection import RECENT_DAYS, recent_cutoff_date, select_paper_questions
from . import selection
from .core import (
    _candidate_queryset,
    _local_date,
    _paper_queryset,
    _recent_used_ids,
)


def generation_status_summary(target_date=None):
    """当日生成状态顶层字段（不含按学科明细），只读、不写库。

    6.9.61：从 get_generation_status 拆出，首页汇总只需要 has_paper / can_generate，
    避免为按学科明细支付整卷预演开销。字段与语义与原 get_generation_status
    顶层完全一致（has_paper / paper_id / by_difficulty / total_available /
    can_generate / message / paper_date）。
    """
    target_date = _local_date(target_date)
    existing = _paper_queryset(target_date).first()
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)

    candidates = list(_candidate_queryset().values("id", "difficulty"))
    used_ids = _recent_used_ids(target_date, cutoff_date)

    by_difficulty = {}
    total_available = 0
    for difficulty in (1, 2, 3):
        pool = [c for c in candidates if c["difficulty"] == difficulty]
        fresh = [c for c in pool if c["id"] not in used_ids]
        history = [c for c in pool if c["id"] in used_ids]
        by_difficulty[str(difficulty)] = {
            "available": len(pool),
            "fresh_candidates": len(fresh),
            "history_candidates": len(history),
        }
        total_available += len(pool)

    # 用充足随机源做一次干跑，复用同一套算法判定是否可生成。
    dry = select_paper_questions(candidates, used_ids, rng=random.Random(0))
    return {
        "paper_date": target_date.isoformat(),
        "has_paper": existing is not None,
        "paper_id": existing.pk if existing else None,
        "by_difficulty": by_difficulty,
        "total_available": total_available,
        "can_generate": dry["ok"],
        "message": dry["message"],
    }


def get_generation_status_by_subject(target_date=None):
    """按学科返回当日可用题数 / 是否可出卷 / 已有卷 ID（只读）。

    返回列表按学科 ID 升序；没有任何学科时返回空列表。
    """
    target_date = _local_date(target_date)
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)
    results = []
    for subject in Subject.objects.all().order_by("id"):
        paper = _paper_queryset(target_date, subject).first()
        results.append(
            selection._subject_result(subject, target_date, cutoff_date, paper)
        )
    return results


def get_generation_status_brief(target_date=None):
    """6.9.62：状态接口轻量模式（每日试卷页使用），只读、不写库。

    与 get_generation_status 的差异：
      - 顶层字段完全一致（含 by_difficulty / can_generate / message）；
      - subjects 仅返回「是否已出卷」清单（subject_id / subject_name /
        has_paper / paper_id / can_generate），不做逐学科整卷预演；
      - 仅当「目标日期就是今天且该学科尚无卷」时，才为该学科补跑只读预演
        得到准确的 can_generate / reason（空态提示需要）；已有卷或历史/其他
        日期一律不跑昂贵预演，can_generate 记 None。
    """
    target_date = _local_date(target_date)
    data = generation_status_summary(target_date)
    is_today = target_date == timezone.localdate()
    cutoff_date = recent_cutoff_date(target_date, RECENT_DAYS)
    subjects = []
    for subject in Subject.objects.all().order_by("id"):
        paper = _paper_queryset(target_date, subject).first()
        entry = {
            "subject_id": subject.pk,
            "subject_name": subject.name,
            "has_paper": paper is not None,
            "paper_id": paper.pk if paper else None,
            "can_generate": None,
        }
        if paper is None and is_today:
            detail = selection._subject_result(subject, target_date, cutoff_date, None)
            entry["can_generate"] = detail["can_generate"]
            entry["reason"] = detail["reason"]
        subjects.append(entry)
    data["subjects"] = subjects
    return data


def get_generation_status(target_date=None):
    """返回指定日期的生成状态与题库可用量（只读，不写库）。

    顶层字段保持旧契约（has_paper / paper_id / by_difficulty /
    total_available / can_generate / message / paper_date 一个不少），
    只新增 subjects 数组（按学科明细）。

    6.9.61：顶层字段由 generation_status_summary 计算，本函数追加 subjects。
    """
    target_date = _local_date(target_date)
    data = generation_status_summary(target_date)
    data["subjects"] = get_generation_status_by_subject(target_date)
    return data
