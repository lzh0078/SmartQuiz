"""判分逻辑（纯函数，可独立测试）。

6.9.2-E 最小实现：按题型比较用户答案与快照中的标准答案。
6.9.46：填空题 / 解答题（fill、short_answer）改为「用户自评对错」，
  提交 answer 形如 {"self_correct": true/false} 即可，不再需要填写答案文本；
  若仍提交 {"text": "..."}（历史客户端/旧记录兼容）则沿用文本规范化比较。
  - 单选/多选/判断：answer 形如 {"A": true, ...}，比较被标记为 True 的选项集合；
  - 填空/简答：优先识别 self_correct 布尔自评；否则 {"text": "..."} 做 Unicode/空白规范化后比较文本。
判分只产出 bool，不返回标准答案本身，避免提交接口泄露。
"""

import json
import re
import unicodedata


def normalize_text(value):
    value = unicodedata.normalize("NFKC", value or "")
    value = re.sub(r"\s+", " ", value).strip()
    return value.casefold()


def grade_answer(question_type, correct_answer, submitted_answer):
    """返回 (is_correct: bool, error: str|None)。"""
    if not isinstance(correct_answer, dict):
        return False, "标准答案格式异常"
    if not isinstance(submitted_answer, dict):
        return False, "用户答案格式异常"

    if question_type in ("single", "multiple", "judgment"):
        correct_keys = {k for k, v in correct_answer.items() if v is True}
        submitted_keys = {k for k, v in submitted_answer.items() if v is True}
        if not submitted_keys:
            return False, "未选择任何选项"
        return correct_keys == submitted_keys, None

    if question_type in ("fill", "short_answer"):
        # 6.9.46：自评对错优先，不要求提交答案文本
        if "self_correct" in submitted_answer:
            self_correct = submitted_answer.get("self_correct")
            if not isinstance(self_correct, bool):
                return False, "自评结果必须为 true/false"
            return self_correct, None
        correct_text = correct_answer.get("text")
        submitted_text = submitted_answer.get("text")
        if submitted_text is None or not str(submitted_text).strip():
            return False, "答案为空"
        if correct_text is None:
            return False, "标准答案缺少 text"
        # 文本答案统一规范化后比较；简答题在最小实现中采用严格相等。
        return normalize_text(str(correct_text)) == normalize_text(str(submitted_text)), None

    return False, "不支持的题型：%s" % question_type


def canonical_answer(answer):
    """稳定序列化，便于日志记录（不对外暴露）。"""
    return json.dumps(answer, ensure_ascii=False, sort_keys=True)
