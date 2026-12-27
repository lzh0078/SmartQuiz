"""每日试卷生成服务（6.9.63 自 paper_service.py 拆分为 paper_service 包）。

集中实现：幂等（同日同学科唯一）、近 30 天防重复抽题（按学科隔离）、
题目快照、事务原子写入。业务逻辑与 HTTP 层解耦，便于独立测试与管理命令复用。

6.9.12：每个学科每天各出一份独立试卷。
  - subject=None 时保留旧行为（全库抽题 / 当日任意卷），兼容历史卷与既有调用；
  - subject 给定时只取该学科 approved 题，近 30 天去重也只看该学科；
  - 门槛：该学科可用 approved < 20 时跳过，不生成半张卷。

6.9.27：仅 subject.name == "数学" 的日常卷改走主题模式
  - 6 个固定主题槽 + 4 道附加题（共 10 题），主题顺序固定；
  - 数学门槛为 10 题，C 语言及其余学科仍是 6/10/4=20 题；
  - 重练卷、答题/提交/解锁、DailyPaperSerializer 字段一律不变。

6.9.45：数学日常卷对齐山西省专升本高等数学真题题型结构
  - 8 道单项选择题 + 5 道填空题 + 6 道解答题（共 19 题），各节考点按真题分布；
  - 命题配置仍由 math_paper_topics.json 提供，数学门槛随 total_slots 变为 19；
  - 其余学科（含 C 语言）、自定义出卷规则（6.9.43）、重练卷逻辑均不变。

6.9.57：C 程序设计日常卷对齐 2023/2024/2026 年山西省专升本 C 语言真题结构
  - 10 道单项选择题 + 10 道填空题 + 6 道程序阅读题 + 4 道程序设计题（共 30 题）；
  - 题库仍使用既有题型（single / fill / short_answer），由 c_paper_selection
    按题干特征分区抽题；C 学科门槛随之为 30，其余学科仍为 6/10/4=20 题。

关于 SQLite 并发：
    这里用 transaction.atomic + (paper_date, subject) 部分唯一约束保证
    「同一进程内」以及「能观察到唯一约束冲突」的场景下不会产生两份试卷。
    SQLite 的写锁是数据库级的，多进程并发写仍可能出现 database is locked；
    本服务捕获 IntegrityError 后回读已有试卷，保证重复执行安全，
    但不宣称已解决真实多进程高并发写问题（该问题需引入外部锁/队列，
    按既定技术决策 V1.0 不引入 Celery/Redis）。
"""

# 对外保持原模块全部公开/私有名称，`from apps.questions.paper_service import X` 不变。
from .core import (
    AlreadyGenerated,
    PaperGenerationError,
    RETEST_DEFAULT_LIMIT,
    _PAPER_REPORT_KEYS,
    _RULE_REPORT_KEYS,
    _candidate_queryset,
    _fill_paper_items,
    _is_c_subject,
    _is_math_subject,
    _local_date,
    _minimum_candidates,
    _paper_queryset,
    _recent_used_ids,
    visible_papers_for_user,
)
from .generation import (
    generate_all_subjects,
    get_or_create_daily_paper,
    preview_subject_rule,
)
from .practice import (
    PRACTICE_DEFAULT_LIMIT,
    PRACTICE_MAX_LIMIT,
    create_practice_paper,
    practice_candidate_queryset,
)
from .retest import (
    _retest_unsubmitted_paper,
    get_or_create_retest_paper,
)
from .selection import (
    _c_candidates,
    _math_candidates,
    _paper_report,
    _preview_by_difficulty,
    _rule_candidates,
    _rule_paper_report,
    _subject_result,
)
from .status import (
    generation_status_summary,
    get_generation_status,
    get_generation_status_brief,
    get_generation_status_by_subject,
)
