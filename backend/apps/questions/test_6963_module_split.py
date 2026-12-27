"""6.9.63 后端大文件拆分契约测试（views 包 / paper_service 包接口不变）。

覆盖：
  - 原 views.py / paper_service.py 单文件已由同名包替代，旧文件不再存在；
  - 原模块全部顶层名称（含下划线辅助函数/常量）仍可经包 __init__ 访问；
  - urls 路由可正常导入/反向解析，关键路由可用；
  - 状态轻量模式经 selection 命名空间调用 _subject_result（test_6962 的 patch 目标保持有效）。
"""

import importlib
import inspect
import os

from django.test import SimpleTestCase
from django.urls import reverse

from . import paper_service, views

VIEW_NAMES = [
    "_parse_date",
    "SubjectListSerializer",
    "KnowledgePointListSerializer",
    "SubjectListView",
    "KnowledgePointListView",
    "QuestionViewSet",
    "SubjectViewSet",
    "KnowledgePointViewSet",
    "TodayPaperView",
    "PaperListView",
    "PaperDetailView",
    "PaperAnswerView",
    "PaperReportView",
    "PaperSubmitView",
    "PaperStatusView",
    "PaperGenerateView",
    "QuestionReportSubmitView",
    "_positive_int_param",
    "_paginate_queryset",
    "_filter_reports",
    "_report_admin_queryset",
    "QuestionReportListView",
    "QuestionReportSummaryView",
    "QuestionReportDetailView",
    "MyQuestionReportListView",
    "MyQuestionReportDetailView",
    "_rule_queryset",
    "PaperRuleListCreateView",
    "PaperRuleDetailView",
    "PaperRuleHistoryView",
    "PaperRulePreviewView",
    "ImportBatchListSerializer",
    "ImportBatchDetailSerializer",
    "_import_subject",
    "_import_upload",
    "_audit_import",
    "_parse_import_request",
    "ImportPreviewView",
    "ImportApplyView",
    "ImportDetailView",
    "_wrong_book_pagination",
    "_serialize_wrong_entry",
    "WrongBookSummaryView",
    "WrongBookItemsView",
    "WrongBookRetestView",
    "_parse_int_list",
    "_parse_choice_list",
    "_optional_int",
    "PracticeQuestionListView",
    "PracticePaperView",
    "PracticeGradeView",
    "_bounded_int_param",
    "LearningStatsView",
    "DashboardSummaryView",
]

PAPER_SERVICE_NAMES = [
    "_PAPER_REPORT_KEYS",
    "_RULE_REPORT_KEYS",
    "RETEST_DEFAULT_LIMIT",
    "PaperGenerationError",
    "AlreadyGenerated",
    "_local_date",
    "_paper_queryset",
    "_recent_used_ids",
    "_candidate_queryset",
    "_is_math_subject",
    "_is_c_subject",
    "_minimum_candidates",
    "_rule_candidates",
    "_rule_paper_report",
    "_preview_by_difficulty",
    "_math_candidates",
    "_c_candidates",
    "_paper_report",
    "_fill_paper_items",
    "_subject_result",
    "visible_papers_for_user",
    "generation_status_summary",
    "get_generation_status_by_subject",
    "get_generation_status_brief",
    "get_generation_status",
    "get_or_create_daily_paper",
    "generate_all_subjects",
    "preview_subject_rule",
    "_retest_unsubmitted_paper",
    "get_or_create_retest_paper",
    "PRACTICE_DEFAULT_LIMIT",
    "PRACTICE_MAX_LIMIT",
    "practice_candidate_queryset",
    "create_practice_paper",
]


class ViewsPackageTests(SimpleTestCase):
    def test_views_is_package_and_legacy_module_file_removed(self):
        self.assertTrue(views.__file__.replace("\\", "/").endswith("views/__init__.py"))
        app_dir = os.path.dirname(os.path.dirname(views.__file__))
        self.assertFalse(os.path.exists(os.path.join(app_dir, "views.py")))
        for module_name in (
            "common",
            "subjects",
            "questions",
            "papers",
            "reports",
            "rules",
            "imports",
            "wrong_book",
            "practice",
            "stats",
        ):
            mod = importlib.import_module(f"apps.questions.views.{module_name}")
            self.assertIsNotNone(mod)

    def test_views_reexports_all_legacy_names(self):
        missing = [name for name in VIEW_NAMES if not hasattr(views, name)]
        self.assertEqual(missing, [], f"views 包缺少重导出: {missing}")

    def test_views_urls_resolve(self):
        self.assertEqual(reverse("paper-status"), "/api/papers/status/")
        self.assertEqual(reverse("dashboard-summary"), "/api/dashboard/summary/")
        self.assertEqual(reverse("question-list"), "/api/questions/")
        self.assertEqual(reverse("subject-list"), "/api/subjects/")
        self.assertEqual(reverse("paper-rule-list"), "/api/paper-rules/")


class PaperServicePackageTests(SimpleTestCase):
    def test_paper_service_is_package_and_legacy_module_file_removed(self):
        self.assertTrue(
            paper_service.__file__.replace("\\", "/").endswith("paper_service/__init__.py")
        )
        app_dir = os.path.dirname(os.path.dirname(paper_service.__file__))
        self.assertFalse(os.path.exists(os.path.join(app_dir, "paper_service.py")))
        for module_name in ("core", "selection", "status", "generation", "retest", "practice"):
            mod = importlib.import_module(f"apps.questions.paper_service.{module_name}")
            self.assertIsNotNone(mod)

    def test_paper_service_reexports_all_legacy_names(self):
        missing = [name for name in PAPER_SERVICE_NAMES if not hasattr(paper_service, name)]
        self.assertEqual(missing, [], f"paper_service 包缺少重导出: {missing}")

    def test_status_brief_uses_selection_namespace_for_patchability(self):
        from .paper_service import selection, status

        self.assertIn("def _subject_result(", inspect.getsource(selection))
        status_src = inspect.getsource(status)
        self.assertIn("selection._subject_result(subject, target_date, cutoff_date, None)", status_src)
        self.assertIn(
            "selection._subject_result(subject, target_date, cutoff_date, paper)", status_src
        )
