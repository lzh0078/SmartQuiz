from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .auth_views import (
    CsrfInitView,
    CurrentUserView,
    LoginView,
    LogoutView,
    RegisterView,
    RegistrationInfoView,
)
from .views import (
    DashboardSummaryView,
    ImportApplyView,
    ImportDetailView,
    ImportPreviewView,
    KnowledgePointListView,
    KnowledgePointViewSet,
    LearningStatsView,
    PaperAnswerView,
    PaperDetailView,
    PaperGenerateView,
    PaperListView,
    PaperReportView,
    PaperStatusView,
    PaperSubmitView,
    PracticeGradeView,
    PracticePaperView,
    PracticeQuestionListView,
    MyQuestionReportDetailView,
    MyQuestionReportListView,
    PaperRuleDetailView,
    PaperRuleHistoryView,
    PaperRuleListCreateView,
    PaperRulePreviewView,
    QuestionReportDetailView,
    QuestionReportListView,
    QuestionReportSubmitView,
    QuestionReportSummaryView,
    QuestionViewSet,
    SubjectListView,
    SubjectViewSet,
    TodayPaperView,
    WrongBookItemsView,
    WrongBookRetestView,
    WrongBookSummaryView,
)

router = DefaultRouter()
router.register(
    r"questions",
    QuestionViewSet,
    basename="question",
)
router.register(
    r"subjects",
    SubjectViewSet,
    basename="subject",
)
router.register(
    r"knowledge-points",
    KnowledgePointViewSet,
    basename="knowledgepoint",
)

urlpatterns = [
    # 6.9.3-B 正式登录入口（Session + CSRF）
    path("auth/csrf/", CsrfInitView.as_view(), name="auth-csrf"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    # 6.9.25 自由注册（三档开关；前端 UI 读 registration-info）
    path(
        "auth/registration-info/",
        RegistrationInfoView.as_view(),
        name="auth-registration-info",
    ),
    path("auth/register/", RegisterView.as_view(), name="auth-register"),
    path("", include(router.urls)),
    path("subjects/", SubjectListView.as_view(), name="subject-list"),
    path(
        "knowledge-points/",
        KnowledgePointListView.as_view(),
        name="knowledge-point-list",
    ),
    # 6.9 每日试卷
    path("papers/status/", PaperStatusView.as_view(), name="paper-status"),
    path("papers/generate/", PaperGenerateView.as_view(), name="paper-generate"),
    path("papers/today/", TodayPaperView.as_view(), name="paper-today"),
    path("papers/<int:pk>/answers/", PaperAnswerView.as_view(), name="paper-answers"),
    # 6.9.56 提交反馈报告（完成情况 + 对错 + 需要补习的知识点；未解锁仅完成情况）
    path("papers/<int:pk>/report/", PaperReportView.as_view(), name="paper-report"),
    path("papers/<int:pk>/submit/", PaperSubmitView.as_view(), name="paper-submit"),
    path("papers/<int:pk>/", PaperDetailView.as_view(), name="paper-detail"),
    path("papers/", PaperListView.as_view(), name="paper-list"),
    # 6.9.18 题目报错反馈
    path(
        "questions/<int:pk>/report/",
        QuestionReportSubmitView.as_view(),
        name="question-report-submit",
    ),
    path(
        "question-reports/summary/",
        QuestionReportSummaryView.as_view(),
        name="question-report-summary",
    ),
    path(
        "question-reports/<int:pk>/",
        QuestionReportDetailView.as_view(),
        name="question-report-detail",
    ),
    path(
        "question-reports/",
        QuestionReportListView.as_view(),
        name="question-report-list",
    ),
    # 6.9.42 普通用户查看自己的反馈进度（仅本人）
    path(
        "my/question-reports/<int:pk>/",
        MyQuestionReportDetailView.as_view(),
        name="my-question-report-detail",
    ),
    path(
        "my/question-reports/",
        MyQuestionReportListView.as_view(),
        name="my-question-report-list",
    ),
    # 6.9.43 每日出卷规则管理（仅管理员；预览只读）
    path(
        "paper-rules/preview/",
        PaperRulePreviewView.as_view(),
        name="paper-rule-preview",
    ),
    path(
        "paper-rules/<int:pk>/history/",
        PaperRuleHistoryView.as_view(),
        name="paper-rule-history",
    ),
    path(
        "paper-rules/<int:pk>/",
        PaperRuleDetailView.as_view(),
        name="paper-rule-detail",
    ),
    path(
        "paper-rules/",
        PaperRuleListCreateView.as_view(),
        name="paper-rule-list",
    ),
    # 6.9.25 网页导入（仅管理员）
    path("imports/preview/", ImportPreviewView.as_view(), name="import-preview"),
    path("imports/<int:pk>/", ImportDetailView.as_view(), name="import-detail"),
    path("imports/", ImportApplyView.as_view(), name="import-list"),
    # 6.9.26 错题本 + 重练（登录用户；只读优先）
    path("wrong-book/summary/", WrongBookSummaryView.as_view(), name="wrong-book-summary"),
    path("wrong-book/items/", WrongBookItemsView.as_view(), name="wrong-book-items"),
    path("wrong-book/retest/", WrongBookRetestView.as_view(), name="wrong-book-retest"),
    # 6.9.52 专项练习（登录用户；组卷 + 逐题即时反馈）
    path(
        "practice/questions/",
        PracticeQuestionListView.as_view(),
        name="practice-questions",
    ),
    path("practice/papers/", PracticePaperView.as_view(), name="practice-papers"),
    path(
        "practice/papers/<int:pk>/grade/",
        PracticeGradeView.as_view(),
        name="practice-grade",
    ),
    # 6.9.53 学习统计（登录用户；只读）
    path("stats/overview/", LearningStatsView.as_view(), name="stats-overview"),
    # 6.9.61 首页汇总（登录用户；只读，替代首页旧的多请求聚合）
    path(
        "dashboard/summary/",
        DashboardSummaryView.as_view(),
        name="dashboard-summary",
    ),
]
