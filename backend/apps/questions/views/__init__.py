"""题库与试卷 HTTP 视图（6.9.63 自 views.py 拆分为 views 包）。

对外保持原模块接口：`from .views import X` 全部可用；子模块按职责划分：
common（参数/分页辅助）、subjects、questions、papers、reports、rules、
imports、wrong_book、practice、stats。
"""

# 保持 patch("apps.questions.views.timezone.now/localdate") 兼容：该属性指向
# django.utils.timezone 模块本身，补丁对全部子模块生效。
from django.utils import timezone  # noqa: F401

from .common import (
    _bounded_int_param,
    _optional_int,
    _paginate_queryset,
    _parse_choice_list,
    _parse_date,
    _parse_int_list,
    _positive_int_param,
)
from .imports import (
    ImportApplyView,
    ImportBatchDetailSerializer,
    ImportBatchListSerializer,
    ImportDetailView,
    ImportPreviewView,
    _audit_import,
    _import_subject,
    _import_upload,
    _parse_import_request,
)
from .papers import (
    PaperAnswerView,
    PaperDetailView,
    PaperGenerateView,
    PaperListView,
    PaperReportView,
    PaperStatusView,
    PaperSubmitView,
    TodayPaperView,
)
from .practice import (
    PracticeGradeView,
    PracticePaperView,
    PracticeQuestionListView,
)
from .questions import QuestionViewSet
from .reports import (
    MyQuestionReportDetailView,
    MyQuestionReportListView,
    QuestionReportDetailView,
    QuestionReportListView,
    QuestionReportSubmitView,
    QuestionReportSummaryView,
    _filter_reports,
    _report_admin_queryset,
)
from .rules import (
    PaperRuleDetailView,
    PaperRuleHistoryView,
    PaperRuleListCreateView,
    PaperRulePreviewView,
    _rule_queryset,
)
from .stats import DashboardSummaryView, LearningStatsView
from .subjects import (
    KnowledgePointListSerializer,
    KnowledgePointListView,
    KnowledgePointViewSet,
    SubjectListSerializer,
    SubjectListView,
    SubjectViewSet,
)
from .wrong_book import (
    WrongBookItemsView,
    WrongBookRetestView,
    WrongBookSummaryView,
    _serialize_wrong_entry,
    _wrong_book_pagination,
)

__all__ = [
    "DashboardSummaryView",
    "ImportApplyView",
    "ImportBatchDetailSerializer",
    "ImportBatchListSerializer",
    "ImportDetailView",
    "ImportPreviewView",
    "KnowledgePointListSerializer",
    "KnowledgePointListView",
    "KnowledgePointViewSet",
    "LearningStatsView",
    "MyQuestionReportDetailView",
    "MyQuestionReportListView",
    "PaperAnswerView",
    "PaperDetailView",
    "PaperGenerateView",
    "PaperListView",
    "PaperReportView",
    "PaperRuleDetailView",
    "PaperRuleHistoryView",
    "PaperRuleListCreateView",
    "PaperRulePreviewView",
    "PaperStatusView",
    "PaperSubmitView",
    "PracticeGradeView",
    "PracticePaperView",
    "PracticeQuestionListView",
    "QuestionReportDetailView",
    "QuestionReportListView",
    "QuestionReportSubmitView",
    "QuestionReportSummaryView",
    "QuestionViewSet",
    "SubjectListSerializer",
    "SubjectListView",
    "SubjectViewSet",
    "TodayPaperView",
    "WrongBookItemsView",
    "WrongBookRetestView",
    "WrongBookSummaryView",
]
