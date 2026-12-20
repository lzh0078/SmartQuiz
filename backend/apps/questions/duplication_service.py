"""近似题查重服务（6.9.54）：指纹骨架 + 倒排索引，识别重复/高度相似题目。

背景：导入时已有的精确去重（`build_content_fingerprint`：题干 + 题型 + 答案 +
选项完全一致）拦不住「同一道题换种写法」的近似题——例如同批或跨批导库时，
一道题是纯文本版、另一道是 LaTeX 版，或者只差一个标点/空格/题号/错别字。
本模块在精确去重之上做一层**指纹近似匹配**（纯 Python，无外部依赖，服务器可直接跑）：

  1. 归一化 `normalize_for_similarity`：NFKC → casefold → 去题号 → LaTeX 归一
     （`\\frac{a}{b}` → `a/b`、希腊字母/运算符命令 → 对应符号、去 `\\left/\\right`
     等修饰、去 `$ { } _ ^` 与转义）→ 中文标点统一 → 去空白；
  2. 骨架 `content_skeleton`：只保留文字/数字/希腊字母与关键数学运算符
     （`+ - = < > * / ± × ≤ ≥ ≠ · ∫ Σ √ ∞ → ∩ ∪ ∈ ⊆ ⊂ ⊇ ⊃ ∅ % ! |`），丢弃标点等格式差异；
  3. 候选生成：骨架字符 3-gram 倒排索引（跳过高频公共 gram 防组合爆炸），
     共享 gram 数达到下限的题对才进入验证；
  4. 判定：骨架完全一致 → `content_identical=True`（完全重复）；否则用
     `difflib.SequenceMatcher` 计算骨架相似比，≥ threshold 记为「高度相似」；
     同时比较答案骨架（`answer_similarity` / `answer_status`）辅助人工复核：
     内容一致但答案不一致的题对通常是「同题不同答案」，最需要处理。

设计为只读：不修改题库、不自动合并/删除，只输出供人工判断的清单。
"""

import difflib
import json
import re
import unicodedata
from collections import defaultdict

DEFAULT_THRESHOLD = 0.9
MIN_THRESHOLD = 0.5
MAX_THRESHOLD = 1.0
SHINGLE_SIZE = 3
MIN_SHARED_SHINGLES = 3
MAX_DF_RATIO = 0.02
MAX_DF_FLOOR = 20
MAX_DF_CAP = 200

# 中文/全角标点统一成半角（NFKC 已处理全角 ASCII，这里补中文标点与数学减号等）
_PUNCT_TRANSLATION = str.maketrans({
    "。": ".", "，": ",", "、": ",", "；": ";", "：": ":", "？": "?", "！": "!",
    "（": "(", "）": ")", "【": "[", "】": "]", "《": "<", "》": ">",
    "“": '"', "”": '"', "‘": "'", "’": "'",
    "—": "-", "－": "-", "−": "-", "–": "-", "～": "~",
})

# LaTeX 归一规则：先分数（简单嵌套逐层处理两次），再符号命令
_FRAC_RE = re.compile(r"\\(?:d|t)?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_FRAC_SHORT_RE = re.compile(r"\\(?:d|t)?frac\s*([0-9a-zA-Z])\s*([0-9a-zA-Z])")
_LATEX_SYMBOL_MAP = [
    (r"\\(lambda)(?![a-zA-Z])", "λ"),
    (r"\\(theta)(?![a-zA-Z])", "θ"),
    (r"\\(alpha)(?![a-zA-Z])", "α"),
    (r"\\(beta)(?![a-zA-Z])", "β"),
    (r"\\(gamma)(?![a-zA-Z])", "γ"),
    (r"\\(delta)(?![a-zA-Z])", "δ"),
    (r"\\(mu)(?![a-zA-Z])", "μ"),
    (r"\\(sigma)(?![a-zA-Z])", "σ"),
    (r"\\(xi)(?![a-zA-Z])", "ξ"),
    (r"\\(pi)(?![a-zA-Z])", "π"),
    (r"\\(omega)(?![a-zA-Z])", "ω"),
    (r"\\(varphi)(?![a-zA-Z])", "φ"),
    (r"\\(phi)(?![a-zA-Z])", "φ"),
    (r"\\(infty)(?![a-zA-Z])", "∞"),
    (r"\\(leq|le)(?![a-zA-Z])", "≤"),
    (r"\\(geq|ge)(?![a-zA-Z])", "≥"),
    (r"\\(neq|ne)(?![a-zA-Z])", "≠"),
    (r"\\(pm)(?![a-zA-Z])", "±"),
    (r"\\(times)(?![a-zA-Z])", "×"),
    (r"\\(cdot)(?![a-zA-Z])", "·"),
    (r"\\(int)(?![a-zA-Z])", "∫"),
    (r"\\(sum)(?![a-zA-Z])", "Σ"),
    (r"\\(mid)(?![a-zA-Z])", "|"),
    (r"\\(to|rightarrow)(?![a-zA-Z])", "→"),
    (r"\\(ldots|dots|cdots)(?![a-zA-Z])", "…"),
    (r"\\(sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|ln|log|exp|lim)(?![a-zA-Z])", r"\1"),
]
_LATEX_NOISE_RE = re.compile(
    r"\\(?:left|right|displaystyle|limits|quad|qquad|text|mathrm)(?![a-zA-Z])"
)
_LATEX_ESCAPE_RE = re.compile(r"\\([%{},;! ])")
_LEADING_NUMBER_RE = re.compile(r"^\s*\d+\s*[.．、)]\s*")
# 骨架保留：数字、拉丁字母、汉字、希腊字母、关键数学运算符
_SKELETON_DROP_RE = re.compile(
    r"[^0-9a-z\u4e00-\u9fff\u0370-\u03ff+\-=<>*/±×≤≥≠·∫Σ√∞→∩∪∈⊆⊂⊇⊃∅%!|]+"
)

ANSWER_STATUS_SAME = "same"
ANSWER_STATUS_NEAR = "near"
ANSWER_STATUS_DIFF = "diff"
ANSWER_SAME_RATIO = 0.999
ANSWER_DIFF_RATIO = 0.6


def normalize_for_similarity(text, *, strip_numbering=True):
    """把题面/答案文本归一化成便于比较的形式（保留全部字符与运算符）。"""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    if strip_numbering:
        value = _LEADING_NUMBER_RE.sub("", value, count=1)
    value = _LATEX_NOISE_RE.sub("", value)
    for _ in range(2):
        value = _FRAC_RE.sub(r" \1/\2 ", value)
    value = _FRAC_SHORT_RE.sub(r" \1/\2 ", value)
    for pattern, replacement in _LATEX_SYMBOL_MAP:
        value = re.sub(pattern, replacement, value)
    value = _LATEX_ESCAPE_RE.sub(r"\1", value)
    value = value.translate(_PUNCT_TRANSLATION)
    for ch in "$_{}^":
        value = value.replace(ch, "")
    return re.sub(r"\s+", "", value)


def content_skeleton(text, *, strip_numbering=True):
    """题面骨架：在归一化基础上去掉标点与非关键符号，只留文字/数字/运算符。"""
    return _SKELETON_DROP_RE.sub("", normalize_for_similarity(text, strip_numbering=strip_numbering))


def answer_text(answer):
    """从答案 JSON 里取出可比较的文本（自评/文本/选项键/通用 JSON）。"""
    if answer is None:
        return ""
    if isinstance(answer, str):
        return answer
    if isinstance(answer, (list, tuple)):
        return " ".join(answer_text(item) for item in answer)
    if isinstance(answer, dict):
        for key in ("text", "value"):
            if key in answer and not isinstance(answer[key], (dict, list)):
                text = str(answer[key] or "").strip()
                if text:
                    return text
        if "self_correct" in answer and len(answer) <= 2:
            return "自评正确" if answer.get("self_correct") else "自评错误"
        picked = sorted(key for key, flag in answer.items() if flag is True)
        if picked:
            return "".join(picked)
        return json.dumps(answer, ensure_ascii=False, sort_keys=True)
    return str(answer)


def answer_skeleton(answer):
    """答案骨架：答案文本归一化后的骨架（用于比较答案是否一致）。"""
    text = answer_text(answer)
    if not text:
        return ""
    return _SKELETON_DROP_RE.sub("", normalize_for_similarity(text, strip_numbering=False))


def _option_texts(options):
    """选项文本列表：支持 dict（label/content）或模型/元组对象。"""
    texts = []
    for option in options or []:
        if isinstance(option, dict):
            label = str(option.get("label") or "")
            text = str(option.get("content") or "")
        elif isinstance(option, (tuple, list)) and len(option) >= 2:
            label, text = str(option[0] or ""), str(option[1] or "")
        else:
            label = str(getattr(option, "label", "") or "")
            text = str(getattr(option, "content", "") or "")
        texts.append(f"{label} {text}".strip())
    return texts


def question_skeleton(content, options=None):
    """题目骨架 = 题干 + 选项文本（选择题选项也参与近似比较）。"""
    parts = [str(content or "")]
    option_texts = _option_texts(options)
    if option_texts:
        parts.extend(option_texts)
    return content_skeleton(" ".join(parts))


def _shingles(skeleton, size=SHINGLE_SIZE):
    if not skeleton:
        return set()
    if len(skeleton) < size:
        return {skeleton}
    return {skeleton[i:i + size] for i in range(len(skeleton) - size + 1)}


def _compare_answer(answer_skel_a, answer_skel_b):
    """返回 (answer_similarity, answer_status)。两边都为空视为一致。"""
    if answer_skel_a == answer_skel_b:
        return 1.0, ANSWER_STATUS_SAME
    if not answer_skel_a or not answer_skel_b:
        return 0.0, ANSWER_STATUS_DIFF
    ratio = difflib.SequenceMatcher(None, answer_skel_a, answer_skel_b).ratio()
    if ratio >= ANSWER_SAME_RATIO:
        status = ANSWER_STATUS_SAME
    elif ratio < ANSWER_DIFF_RATIO:
        status = ANSWER_STATUS_DIFF
    else:
        status = ANSWER_STATUS_NEAR
    return round(ratio, 3), status


def _skeleton_similarity(skeleton_a, skeleton_b, threshold):
    """骨架相似度（达到阈值返回相似比，否则 None）。

    先用长度上界与 `quick_ratio()`（字符计数上界）廉价预筛，
    都不通过再算精确 `ratio()`；结果与直接算 ratio() 完全一致。
    """
    if skeleton_a == skeleton_b:
        return 1.0
    len_a, len_b = len(skeleton_a), len(skeleton_b)
    if not len_a or not len_b:
        return None
    longer, shorter = (len_a, len_b) if len_a >= len_b else (len_b, len_a)
    # ratio ≤ 2*min/(len_a+len_b)：长度差太多不可能达到阈值
    if shorter / longer < threshold / (2.0 - threshold):
        return None
    matcher = difflib.SequenceMatcher(None, skeleton_a, skeleton_b)
    if matcher.quick_ratio() < threshold:
        return None
    similarity = matcher.ratio()
    return similarity if similarity >= threshold else None


class NearDuplicateIndex:
    """内存倒排索引：加入题目骨架后查询近似题，或两两生成重复对。"""

    def __init__(
        self,
        threshold=DEFAULT_THRESHOLD,
        *,
        shingle_size=SHINGLE_SIZE,
        max_df_ratio=MAX_DF_RATIO,
        max_df_floor=MAX_DF_FLOOR,
        max_df_cap=MAX_DF_CAP,
    ):
        self.threshold = threshold
        self.shingle_size = shingle_size
        self.max_df_ratio = max_df_ratio
        self.max_df_floor = max_df_floor
        self.max_df_cap = max_df_cap
        self.items = {}
        self._shingles = {}
        self._postings = defaultdict(list)
        self._common = None

    def __len__(self):
        return len(self.items)

    def add(self, key, skeleton, answer_skeleton="", meta=None):
        """加入一道题；重复 key 覆盖前先忽略（键由调用方保证唯一）。"""
        if key in self.items:
            return
        shingle_set = _shingles(skeleton, self.shingle_size)
        self.items[key] = {
            "key": key,
            "skeleton": skeleton,
            "answer_skeleton": answer_skeleton or "",
            "meta": meta or {},
        }
        self._shingles[key] = shingle_set
        for shingle in shingle_set:
            self._postings[shingle].append(key)
        self._common = None

    def _max_df(self):
        total = max(1, len(self.items))
        return min(self.max_df_cap, max(self.max_df_floor, int(total * self.max_df_ratio)))

    def _common_shingles(self):
        if self._common is None:
            max_df = self._max_df()
            self._common = {
                shingle for shingle, keys in self._postings.items() if len(keys) > max_df
            }
        return self._common

    def _candidate_counts(self, skeleton, exclude=None):
        common = self._common_shingles()
        counts = defaultdict(int)
        for shingle in _shingles(skeleton, self.shingle_size):
            if shingle in common:
                continue
            for key in self._postings.get(shingle, ()):
                if key != exclude:
                    counts[key] += 1
        return counts

    def _compare(self, key, skeleton, threshold):
        return _skeleton_similarity(
            skeleton, self.items[key]["skeleton"], threshold
        )

    def query(self, skeleton, *, exclude=None, threshold=None, top=3, answer_skeleton=None):
        """查询与给定骨架近似的已入库题目，返回最多 top 条（按相似度降序）。"""
        if not skeleton:
            return []
        threshold = self.threshold if threshold is None else threshold
        counts = self._candidate_counts(skeleton, exclude=exclude)
        matches = []
        for key, shared in counts.items():
            other_skeleton = self.items[key]["skeleton"]
            if other_skeleton != skeleton and shared < MIN_SHARED_SHINGLES:
                continue
            similarity = self._compare(key, skeleton, threshold)
            if similarity is None:
                continue
            other = self.items[key]
            answer_similarity, answer_status = _compare_answer(
                other["answer_skeleton"], answer_skeleton or ""
            )
            matches.append({
                "question_id": key,
                "similarity": round(similarity, 3),
                "content_identical": other_skeleton == skeleton,
                "answer_similarity": answer_similarity,
                "answer_status": answer_status,
                "content": other["meta"].get("content", ""),
                "subject_id": other["meta"].get("subject_id"),
                "subject_name": other["meta"].get("subject_name", ""),
                "question_type": other["meta"].get("question_type", ""),
                "origin": other["meta"].get("origin", ""),
                "line_no": other["meta"].get("line_no"),
            })
        matches.sort(key=lambda m: (-m["similarity"], str(m["question_id"])))
        return matches[:top]

    def iter_pairs(self, threshold=None):
        """生成全部近似题对（a_key < b_key），返回 (identical, similar) 两个列表。"""
        threshold = self.threshold if threshold is None else threshold
        common = self._common_shingles()
        overlap = defaultdict(int)
        for shingle, keys in self._postings.items():
            if shingle in common or len(keys) < 2:
                continue
            ordered = sorted(keys)
            for i in range(len(ordered)):
                for j in range(i + 1, len(ordered)):
                    overlap[(ordered[i], ordered[j])] += 1

        identical, similar = [], []
        for (key_a, key_b), shared in overlap.items():
            item_a, item_b = self.items[key_a], self.items[key_b]
            skeleton_a, skeleton_b = item_a["skeleton"], item_b["skeleton"]
            if skeleton_a == skeleton_b:
                similarity = 1.0
            elif shared < MIN_SHARED_SHINGLES:
                continue
            else:
                similarity = _skeleton_similarity(skeleton_a, skeleton_b, threshold)
                if similarity is None:
                    continue
            answer_similarity, answer_status = _compare_answer(
                item_a["answer_skeleton"], item_b["answer_skeleton"]
            )
            payload = {
                "a": item_a["meta"],
                "b": item_b["meta"],
                "similarity": round(similarity, 3),
                "content_identical": skeleton_a == skeleton_b,
                "answer_similarity": answer_similarity,
                "answer_status": answer_status,
            }
            (identical if skeleton_a == skeleton_b else similar).append(payload)

        identical.sort(
            key=lambda p: (p["answer_status"] == ANSWER_STATUS_SAME, p["answer_similarity"]),
        )
        similar.sort(key=lambda p: (-p["similarity"], p["a"].get("id", 0), p["b"].get("id", 0)))
        return identical, similar


def _question_meta(question):
    return {
        "id": question.pk,
        "subject_id": question.subject_id,
        "subject_name": question.subject.name if question.subject_id else "",
        "question_type": question.question_type,
        "status": question.status,
        "review_status": question.review_status,
        "content": question.content,
        "answer": question.answer,
    }


def add_question_to_index(index, question, *, origin="bank"):
    """把 ORM Question 实例加入索引（meta 带完整题面/答案/状态）。"""
    meta = _question_meta(question)
    meta["origin"] = origin
    options = [(option.label, option.content) for option in question.options.all()]
    skeleton = question_skeleton(question.content, options)
    index.add(question.pk, skeleton, answer_skeleton(question.answer), meta=meta)
    return skeleton


def build_bank_index(*, threshold=DEFAULT_THRESHOLD, exclude_ids=None):
    """从数据库现有题目构建索引（只读）。"""
    from django.db.models import Prefetch

    from .models import Question, QuestionOption

    index = NearDuplicateIndex(threshold=threshold)
    queryset = (
        Question.objects.all()
        .select_related("subject")
        .prefetch_related(
            Prefetch("options", queryset=QuestionOption.objects.order_by("sort_order")),
        )
    )
    excluded = set(exclude_ids or [])
    for question in queryset:
        if question.pk in excluded:
            continue
        add_question_to_index(index, question, origin="bank")
    return index


def scan_near_duplicates(threshold=DEFAULT_THRESHOLD, *, subject_id=None, published_only=False):
    """只读扫描题库，返回完全重复/高度相似题对。"""
    from django.db.models import Prefetch

    from .models import Question, QuestionOption

    threshold = float(threshold)
    if threshold < MIN_THRESHOLD or threshold > MAX_THRESHOLD:
        raise ValueError("threshold 须在 %.1f-%.1f 之间" % (MIN_THRESHOLD, MAX_THRESHOLD))
    queryset = (
        Question.objects.all()
        .select_related("subject")
        .prefetch_related(
            Prefetch("options", queryset=QuestionOption.objects.order_by("sort_order")),
        )
        .order_by("id")
    )
    if subject_id is not None:
        queryset = queryset.filter(subject_id=subject_id)
    if published_only:
        queryset = queryset.filter(status="published")
    index = NearDuplicateIndex(threshold=threshold)
    for question in queryset:
        add_question_to_index(index, question, origin="bank")
    identical, similar = index.iter_pairs(threshold=threshold)
    answer_conflicts = sum(1 for pair in identical if pair["answer_status"] != ANSWER_STATUS_SAME)
    return {
        "threshold": threshold,
        "total_questions": len(index),
        "identical_count": len(identical),
        "similar_count": len(similar),
        "answer_conflict_count": answer_conflicts,
        "identical_pairs": identical,
        "similar_pairs": similar,
    }
