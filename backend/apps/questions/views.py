from datetime import date as date_type

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView, RetrieveAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    AnswerRecord,
    DailyPaper,
    DailyPaperRule,
    DailyPaperRuleLog,
    ImportBatch,
    KnowledgePoint,
    Question,
    QuestionReport,
    Subject,
    WrongQuestion,
)
from .auth_views import SessionAuthentication401
from .answer_service import grade_answer
from .audit_log import write_event
from .login_rate import client_ip
from .import_service import ImportInputError, apply_import, parse_upload, preview_import
from .services import (
    ResourceInUseError,
    check_knowledge_point_deletable,
    check_subject_deletable,
)
from .paper_service import (
    PRACTICE_DEFAULT_LIMIT,
    PRACTICE_MAX_LIMIT,
    AlreadyGenerated,
    PaperGenerationError,
    create_practice_paper,
    generate_all_subjects,
    get_generation_status,
    get_generation_status_brief,
    get_or_create_daily_paper,
    get_or_create_retest_paper,
    practice_candidate_queryset,
    preview_subject_rule,
    visible_papers_for_user as _visible_papers_for_user,
)
from .dashboard_service import build_dashboard_summary
from .feedback_service import (
    FeedbackValidationError,
    apply_report_update,
    build_report_question_snapshot,
    normalize_status_input,
    report_summary,
)
from .rule_service import (
    RuleConflictError,
    RuleNotFound,
    RuleValidationError,
    RuleVersionConflict,
    create_rule,
    update_rule,
    validate_rule_config,
    resolve_subject,
)
from .wrong_book_service import (
    aggregate_by_knowledge_point,
    list_wrong_questions,
    record_answer,
)
from .stats_service import (
    TREND_DEFAULT_DAYS,
    TREND_MAX_DAYS,
    WEAK_DEFAULT_LIMIT,
    WEAK_MAX_LIMIT,
    build_learning_stats,
)
from .paper_report_service import build_paper_report
from .serializers import (
    DailyPaperListSerializer,
    DailyPaperSerializer,
    KnowledgePointSerializer,
    MyQuestionReportDetailSerializer,
    MyQuestionReportListSerializer,
    PaperRuleLogSerializer,
    PaperRuleSerializer,
    QuestionPublicSerializer,
    QuestionReportAdminDetailSerializer,
    QuestionReportSerializer,
    QuestionReportStatusSerializer,
    QuestionSerializer,
    SubjectSerializer,
)


def _parse_date(value):
    """解析 'YYYY-MM-DD'；非法值抛 DRF ValidationError。"""
    if not value:
        return None
    try:
        return date_type.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValidationError({"date": "日期格式应为 YYYY-MM-DD"})


class SubjectListSerializer(serializers.ModelSerializer):
    """学科只读序列化器。"""

    class Meta:
        model = Subject
        fields = (
            "id",
            "name",
            "description",
            "is_active",
            "created_at",
        )


class KnowledgePointListSerializer(serializers.ModelSerializer):
    """知识点只读序列化器。"""

    class Meta:
        model = KnowledgePoint
        fields = (
            "id",
            "subject",
            "name",
            "parent",
            "created_at",
        )


class SubjectListView(ListAPIView):
    """获取学科列表。"""

    serializer_class = SubjectListSerializer
    queryset = Subject.objects.all().order_by("id")


class KnowledgePointListView(ListAPIView):
    """获取知识点列表，支持 ?subject=<id> 按学科过滤。"""

    serializer_class = KnowledgePointListSerializer

    def get_queryset(self):
        queryset = KnowledgePoint.objects.all().order_by("id")
        subject_id = self.request.query_params.get("subject")
        if subject_id and subject_id.isdigit():
            queryset = queryset.filter(subject_id=int(subject_id))
        return queryset


class QuestionViewSet(viewsets.ModelViewSet):
    """题目 CRUD。

    6.9.2-E 安全边界（6.9.6 收紧）：
      - 读：**需登录**；非管理员只拿到脱敏序列化（无答案/解析/审核态）；
        此前 IsAuthenticatedOrReadOnly 让整个题库对匿名（现已公网可达）可读，已改为 IsAuthenticated；
        管理员（is_staff）拿到完整字段，便于题库管理。
      - 写：仅管理员可增删改，防止普通登录用户绕过审核流程直接改状态/答案。
      - review_status 在序列化器中设为只读，任何 API 写都无法直接置为 approved；
        审核必须通过 review 动作（管理员专用）完成，留下明确入口。
      - 支持 ?review_status=xxx 过滤，便于待复核题查询。
    """

    serializer_class = QuestionSerializer
    # 6.9.6：公网暴露治理——匿名不得列出题库
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = (
            Question.objects.all()
            .select_related("subject")
            .prefetch_related("options", "knowledge_points")
            .order_by("-created_at", "-id")
        )
        return self._filter_queryset(queryset)

    def _filter_queryset(self, queryset):
        """6.9.62：服务端筛选（题库管理页分页使用），全部可选。

        - review_status：沿用旧行为，仅合法值生效（非法值忽略）
        - subject / knowledge_point：正整数 ID
        - question_type：Question.TYPE_CHOICES 内
        - difficulty：1-3
        - search：题干包含（不区分大小写）
        """
        params = self.request.query_params
        review_status = params.get("review_status")
        if review_status in dict(Question.REVIEW_CHOICES):
            queryset = queryset.filter(review_status=review_status)
        subject_id = _optional_int(params.get("subject"), "subject")
        if subject_id is not None:
            queryset = queryset.filter(subject_id=subject_id)
        kp_id = _optional_int(params.get("knowledge_point"), "knowledge_point")
        if kp_id is not None:
            queryset = queryset.filter(knowledge_points__id=kp_id)
        qtype = params.get("question_type") or None
        if qtype is not None:
            if qtype not in dict(Question.TYPE_CHOICES):
                raise ValidationError({"question_type": "不支持的题型"})
            queryset = queryset.filter(question_type=qtype)
        difficulty = _optional_int(params.get("difficulty"), "difficulty")
        if difficulty is not None:
            if difficulty not in (1, 2, 3):
                raise ValidationError({"difficulty": "难度须为 1-3"})
            queryset = queryset.filter(difficulty=difficulty)
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(content__icontains=search)
        return queryset

    def list(self, request, *args, **kwargs):
        """6.9.62：带 page/page_size 时返回分页结构，不带时保持旧裸数组契约。

        分页结构：{count, page, page_size, total_pages, results}（复用
        _paginate_queryset）。非管理员仍由 get_serializer_class 输出脱敏字段。
        """
        params = request.query_params
        if "page" in params or "page_size" in params:
            queryset = self.filter_queryset(self.get_queryset())
            payload = _paginate_queryset(
                request, queryset, self.get_serializer_class(), default_page_size=20
            )
            return Response(payload)
        return super().list(request, *args, **kwargs)

    def get_serializer_class(self):
        user = getattr(self.request, "user", None)
        if user is not None and user.is_authenticated and user.is_staff:
            return QuestionSerializer
        return QuestionPublicSerializer

    def get_permissions(self):
        # 写操作（create/update/partial_update/destroy/review）仅管理员
        if self.action in ("create", "update", "partial_update", "destroy", "review"):
            return [IsAdminUser()]
        return super().get_permissions()

    def _save_with_duplicate_guard(self, serializer):
        """在 serializer.save() 外层兜底并发写入的数据库唯一约束冲突。

        Serializer 的 create/update 已自带 transaction.atomic，异常传播到这里时
        内层事务已回滚，不能再包裹新事务；直接转成 DRF ValidationError 返回 400。
        """
        try:
            serializer.save()
        except IntegrityError:
            raise serializers.ValidationError(
                {
                    "detail": (
                        "题目重复：数据库中已存在相同指纹的题目"
                        "（唯一约束拦截），未覆盖原题。"
                    )
                }
            )

    def perform_create(self, serializer):
        self._save_with_duplicate_guard(serializer)

    def perform_update(self, serializer):
        self._save_with_duplicate_guard(serializer)

    @action(detail=True, methods=["post"], url_path="review")
    def review(self, request, pk=None):
        """管理员审核：仅接受 needs_review / approved / rejected 三态。"""
        question = self.get_object()
        target = request.data.get("review_status")
        if target not in dict(Question.REVIEW_CHOICES):
            raise ValidationError(
                {"review_status": "必须是 needs_review / approved / rejected"}
            )
        question.review_status = target
        question.save(update_fields=["review_status", "updated_at"])
        return Response(
            {
                "id": question.pk,
                "review_status": question.review_status,
                "detail": "审核状态已更新",
            }
        )


class SubjectViewSet(viewsets.ModelViewSet):
    """学科 CRUD；读开放（全局 IsAuthenticatedOrReadOnly），写仅管理员。

    6.9.3-B：普通登录用户不得创建/修改/删除学科，后端强制 IsAdminUser。
    """

    serializer_class = SubjectSerializer
    queryset = Subject.objects.all().order_by("id")

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsAdminUser()]
        return super().get_permissions()

    def destroy(self, request, *args, **kwargs):
        """删除前检查关联，冲突返回 409；get_object 保证不存在返回 404。"""
        instance = self.get_object()
        try:
            check_subject_deletable(instance)
        except ResourceInUseError as exc:
            return Response(
                {"code": "RESOURCE_IN_USE", "detail": exc.detail},
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class KnowledgePointViewSet(viewsets.ModelViewSet):
    """知识点 CRUD；支持 ?subject=<id> 过滤，读开放、写仅管理员。

    6.9.3-B：普通登录用户不得创建/修改/删除知识点，后端强制 IsAdminUser。
    """

    serializer_class = KnowledgePointSerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsAdminUser()]
        return super().get_permissions()

    def get_queryset(self):
        queryset = KnowledgePoint.objects.all().order_by("id")
        subject_id = self.request.query_params.get("subject")
        if subject_id and subject_id.isdigit():
            queryset = queryset.filter(subject_id=int(subject_id))
        return queryset

    def _save_with_integrity_guard(self, serializer):
        """并发唯一约束冲突兜底：转成 400，不泄漏 500。"""
        try:
            serializer.save()
        except IntegrityError:
            raise serializers.ValidationError(
                {
                    "name": (
                        "该学科下已存在相同名称的知识点"
                        "（数据库唯一约束拦截），请更换名称。"
                    )
                }
            )

    def perform_create(self, serializer):
        self._save_with_integrity_guard(serializer)

    def perform_update(self, serializer):
        self._save_with_integrity_guard(serializer)

    def destroy(self, request, *args, **kwargs):
        """删除前检查子级与题目关联，冲突返回 409。"""
        instance = self.get_object()
        try:
            check_knowledge_point_deletable(instance)
        except ResourceInUseError as exc:
            return Response(
                {"code": "RESOURCE_IN_USE", "detail": exc.detail},
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)


class TodayPaperView(RetrieveAPIView):
    """今日试卷：不存在返回 404 + 明确 code，供前端展示空态。

    6.9.12：
      - 带 ?subject=<id>：返回单卷且字段结构与旧版完全一致（供兼容/切换）；
      - 不带参数：保留旧的所有字段，并新增 papers 数组（当天全部学科卷）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    serializer_class = DailyPaperSerializer

    def get_object(self):
        today = timezone.localdate()
        # 6.9.36：今日卷只能是日常卷，不能让当天生成的重练卷串入。
        queryset = _visible_papers_for_user(
            self.request.user, source=DailyPaper.SOURCE_DAILY
        ).filter(paper_date=today)
        subject_id = self.request.query_params.get("subject")
        if subject_id not in (None, ""):
            if not str(subject_id).isdigit():
                raise ValidationError({"subject": "学科 ID 必须为数字"})
            queryset = queryset.filter(subject_id=int(subject_id))
        paper = queryset.first()
        if paper is None:
            from rest_framework.exceptions import NotFound

            raise NotFound("今日试卷尚未生成")
        return paper

    def retrieve(self, request, *args, **kwargs):
        paper = self.get_object()
        data = dict(self.get_serializer(paper).data)
        subject_id = request.query_params.get("subject")
        if subject_id not in (None, ""):
            # 单卷结构严格保持旧版：新增的学科字段不出现在该响应中
            data.pop("subject_id", None)
            data.pop("subject_name", None)
            return Response(data)

        papers = (
            DailyPaper.objects.filter(
                paper_date=paper.paper_date, source=DailyPaper.SOURCE_DAILY
            )
            .select_related("subject")
            .order_by("subject__id")
        )
        # 旧字段一个不少，只新增 paper_date / papers
        data["paper_date"] = paper.paper_date.isoformat()
        data["papers"] = [
            {
                "subject_id": item.subject_id,
                "subject_name": item.subject.name if item.subject_id else None,
                "paper_id": item.pk,
                "status": item.status,
                "question_count": item.question_count,
                "answer_unlock_at": item.answer_unlock_at,
            }
            for item in papers
        ]
        return Response(data)


class PaperListView(ListAPIView):
    """历史试卷列表：按日期倒序。

    6.9.36：普通用户不列出他人的重练卷；管理员保持全量。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    serializer_class = DailyPaperListSerializer

    def get_queryset(self):
        # 6.9.52：专项练习卷（source=practice）只在「专项练习」自己的记录入口展示，
        # 不混入每日/历史卷列表，保持既有列表语义不变。
        # 6.9.61：同日多学科卷以 id 倒序作稳定次序（与首页汇总取「最近 30 份」一致）。
        return (
            _visible_papers_for_user(self.request.user)
            .exclude(source=DailyPaper.SOURCE_PRACTICE)
            .order_by("-paper_date", "-id")
        )


class PaperDetailView(RetrieveAPIView):
    """试卷详情：按主键查询，含题目快照（答案已脱敏）。

    6.9.36：他人重练卷返回 404（隐藏存在），日常卷仍全员共享。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    serializer_class = DailyPaperSerializer

    def get_queryset(self):
        return _visible_papers_for_user(self.request.user).prefetch_related("items")

    def get_object(self):
        paper = self.get_queryset().filter(pk=self.kwargs["pk"]).first()
        if paper is None:
            # 统一与答案/提交接口的 404 结构，且不泄露他人重练卷是否存在
            raise NotFound({"code": "PAPER_NOT_FOUND", "detail": "试卷不存在"})
        return paper


class PaperAnswerView(APIView):
    """30 分钟答案解锁接口（6.9.2-E）。

    服务端时间为唯一可信时间源：
      - answer_unlock_at 为 NULL 或解析失败 -> 拒绝（不允许降级放行）；
      - now < answer_unlock_at -> 返回 409 + code=ANSWER_LOCKED，不携带答案；
      - now >= answer_unlock_at -> 返回每题正确答案与解析。
    历史试卷解锁时间在生成时一次性固定，本接口只读取、不重算。
    6.9.2-F：登录用户可读取答案与解析；30 分钟时间锁对所有身份一致生效，
    判分结果只查询当前 request.user 自己的作答记录。
    6.9.36：重练卷答案也按归属隔离；归属校验在时间锁之前，避免泄露锁状态。
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        paper = (
            _visible_papers_for_user(request.user)
            .filter(pk=pk)
            .prefetch_related("items")
            .first()
        )
        if paper is None:
            return Response(
                {"code": "PAPER_NOT_FOUND", "detail": "试卷不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        unlock_at = paper.answer_unlock_at
        if unlock_at is None:
            return Response(
                {
                    "code": "ANSWER_NOT_AVAILABLE",
                    "detail": "该试卷未设置答案解锁时间",
                    "answer_unlock_at": None,
                },
                status=status.HTTP_409_CONFLICT,
            )
        now = timezone.now()
        if now < unlock_at:
            remaining = int((unlock_at - now).total_seconds())
            return Response(
                {
                    "code": "ANSWER_LOCKED",
                    "detail": "答案尚未解锁",
                    "answer_unlock_at": unlock_at,
                    "server_now": now,
                    "remaining_seconds": remaining,
                },
                status=status.HTTP_409_CONFLICT,
            )
        items = paper.items.order_by("order")
        # 判分结果仅在解锁后返回；按当前用户取回其作答记录。
        user_answers = {}
        if request.user.is_authenticated:
            user_answers = {
                rec.question_id: rec
                for rec in AnswerRecord.objects.filter(paper=paper, user=request.user)
            }
        payload = []
        for item in items:
            rec = user_answers.get(item.question_id)
            payload.append(
                {
                    "order": item.order,
                    "question_id": item.question_id,
                    "answer": item.snapshot.get("answer", {}),
                    "explanation": item.snapshot.get("explanation", ""),
                    "user_answer": rec.answer if rec else None,
                    "is_correct": rec.is_correct if rec else None,
                    "submitted": rec is not None,
                }
            )
        return Response(
            {
                "code": "ANSWER_UNLOCKED",
                "paper_id": paper.pk,
                "paper_date": paper.paper_date,
                "answer_unlock_at": unlock_at,
                "server_now": now,
                "items": payload,
            }
        )


class PaperReportView(APIView):
    """6.9.56 试卷提交反馈报告（只读，仅当前登录用户）。

    聚合本人该试卷的完成情况、对错结果与需要补习的知识点。
    沿用 30 分钟答案安全边界：未解锁时只返回完成情况（result/tutoring 为 null），
    解锁后才返回逐题对错、标准答案、解析、正确率与补习知识点。
    重练卷/练习卷同样按归属隔离（不可见返回 404）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        paper = (
            _visible_papers_for_user(request.user)
            .select_related("subject")
            .filter(pk=pk)
            .first()
        )
        if paper is None:
            return Response(
                {"code": "PAPER_NOT_FOUND", "detail": "试卷不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(build_paper_report(request.user, paper))


class PaperSubmitView(APIView):
    """提交作答（登录用户）。只记录与判分，不返回对错，防止暴力试探答案。

    重复提交同一题走 update_or_create，保证「试卷+题目+用户」唯一，
    不产生不一致记录。提交时间不受 30 分钟解锁限制（可先答后解锁）。
    6.9.2-F：登录用户均可提交；作答记录始终绑定 request.user。
    6.9.36：只能向日常卷或自己的重练卷提交，杜绝跨用户写入错题池。
    6.9.46：填空/解答题接受 {"self_correct": true/false} 用户自评对错，无需填写答案文本。
    """

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, pk):
        paper = _visible_papers_for_user(request.user).filter(pk=pk).first()
        if paper is None:
            return Response(
                {"code": "PAPER_NOT_FOUND", "detail": "试卷不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        answers = request.data.get("answers")
        if not isinstance(answers, list) or not answers:
            raise ValidationError({"answers": "必须是非空列表"})

        valid_question_ids = set(paper.items.values_list("question_id", flat=True))
        items = list(paper.items.select_related("question").all())
        snapshots = {item.question_id: item.snapshot for item in items}
        questions_map = {item.question_id: item.question for item in items}
        saved = 0
        rejected = []
        for entry in answers:
            if not isinstance(entry, dict):
                rejected.append({"detail": "条目格式错误"})
                continue
            qid = entry.get("question_id")
            if qid not in valid_question_ids:
                rejected.append({"question_id": qid, "detail": "题目不属于该试卷"})
                continue
            user_answer = entry.get("answer")
            if not isinstance(user_answer, dict):
                rejected.append({"question_id": qid, "detail": "答案格式错误"})
                continue
            snapshot = snapshots[qid]
            is_correct, err = grade_answer(
                snapshot.get("question_type", ""),
                snapshot.get("answer", {}),
                user_answer,
            )
            if err:
                rejected.append({"question_id": qid, "detail": err})
                continue
            AnswerRecord.objects.update_or_create(
                paper=paper,
                question_id=qid,
                user=request.user,
                defaults={"answer": user_answer, "is_correct": is_correct},
            )
            # 6.9.26：判分后沉淀错题。日常卷与重练卷共用同一提交入口，
            # 错题来源不区分试卷类型；快照取题面当时的 snapshot。
            record_answer(
                request.user,
                questions_map[qid],
                is_correct,
                user_answer,
                snapshot=snapshot,
            )
            saved += 1
        return Response(
            {
                "code": "ANSWERS_SAVED",
                "paper_id": paper.pk,
                "saved": saved,
                "rejected": rejected,
                "detail": "作答已保存；对错将在答案解锁后显示",
                "answer_unlock_at": paper.answer_unlock_at,
            }
        )


class PaperStatusView(APIView):
    """生成状态与题库可用量（只读）。支持 ?date=YYYY-MM-DD。

    6.9.62：?brief=1 返回轻量模式（每日试卷页使用）：顶层字段不变，
    subjects 仅含是否已出卷（不跑逐学科整卷预演），口径见
    paper_service.get_generation_status_brief。
    """

    def get(self, request):
        target_date = _parse_date(request.query_params.get("date"))
        brief_raw = str(request.query_params.get("brief", "")).strip().lower()
        if brief_raw in ("1", "true", "yes", "on"):
            return Response(get_generation_status_brief(target_date))
        return Response(get_generation_status(target_date))


class PaperGenerateView(APIView):
    """触发生成试卷（幂等，仅管理员 + CSRF）。

    6.9.3-B：生成试卷属管理操作，普通登录用户返回 403；
    状态查询请使用开放的 PaperStatusView，本接口不改变抽题算法。

    - 已生成：返回 200 + created=false + 已有试卷数据，不重复插入；
    - 成功生成：返回 201 + created=true；
    - 题库不足：返回 409 + 结构化报告（可用数/缺少数/提示语）。
    """

    permission_classes = [IsAdminUser]

    def post(self, request):
        target_date = _parse_date(request.data.get("date"))

        # 6.9.12：可选 subject；不传则遍历所有学科（旧调用方式不变）
        subject_raw = request.data.get("subject")
        subject = None
        results = None
        if subject_raw not in (None, ""):
            try:
                subject = Subject.objects.get(pk=int(subject_raw))
            except (TypeError, ValueError):
                raise ValidationError({"subject": "学科 ID 必须为数字"})
            except Subject.DoesNotExist:
                raise ValidationError({"subject": "学科不存在"})

        try:
            if subject is not None:
                paper, created = get_or_create_daily_paper(
                    target_date=target_date, subject=subject
                )
            else:
                results = generate_all_subjects(target_date=target_date)
                created_entries = [
                    item for item in results if item["status"] == "created"
                ]
                existing_entries = [
                    item for item in results if item["status"] == "existing"
                ]
                if created_entries:
                    paper = DailyPaper.objects.get(
                        pk=created_entries[0]["paper_id"]
                    )
                    created = True
                elif existing_entries:
                    paper = DailyPaper.objects.get(
                        pk=existing_entries[0]["paper_id"]
                    )
                    created = False
                else:
                    paper, created = None, False
        except PaperGenerationError as exc:
            return Response(
                {
                    "code": exc.code,
                    "detail": exc.message,
                    "report": exc.report,
                },
                status=status.HTTP_409_CONFLICT,
            )
        except AlreadyGenerated as exc:
            return Response(
                {
                    "code": "ALREADY_GENERATED",
                    "detail": exc.__str__(),
                    "created": False,
                    "paper": DailyPaperSerializer(exc.paper).data,
                },
                status=status.HTTP_200_OK,
            )

        if paper is None:
            # 全部学科因题量不足被跳过：保持旧 409 结构，另附 subjects 明细
            overall = get_generation_status(target_date)
            return Response(
                {
                    "code": "INSUFFICIENT_QUESTIONS",
                    "detail": "题库不足或所有学科均未满足出卷条件，未生成试卷",
                    "report": {
                        "by_difficulty": overall["by_difficulty"],
                        "subjects": results or [],
                        "message": "全部学科跳过",
                    },
                    "subjects": results or [],
                },
                status=status.HTTP_409_CONFLICT,
            )

        payload = {
            "code": "GENERATED" if created else "ALREADY_GENERATED",
            "created": created,
            "paper": DailyPaperSerializer(paper).data,
        }
        if results is not None:
            payload["subjects"] = results
        return Response(
            payload,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class QuestionReportSubmitView(APIView):
    """提交题目报错（登录用户）。

    6.9.18：只记录，绝不修改题目字段。同一用户同一题重复提交返回 200 +
    code=REPORT_EXISTS，不报错；未登录 401。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        question = Question.objects.filter(pk=pk).first()
        if question is None:
            return Response(
                {"code": "QUESTION_NOT_FOUND", "detail": "题目不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = QuestionReportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        snapshot = build_report_question_snapshot(
            Question.objects.select_related("subject")
            .prefetch_related("options", "knowledge_points")
            .get(pk=question.pk)
        )

        existing = QuestionReport.objects.filter(
            question=question, user=request.user
        ).first()
        if existing is not None:
            return Response(
                {
                    "code": "REPORT_EXISTS",
                    "id": existing.pk,
                    "detail": "该题你已提交过反馈",
                }
            )

        try:
            with transaction.atomic():
                report = QuestionReport.objects.create(
                    question=question,
                    user=request.user,
                    reason_type=payload.get("reason_type", "other"),
                    detail=payload.get("detail", ""),
                    suggested_answer=payload.get("suggested_answer", ""),
                    question_snapshot=snapshot,
                )
        except IntegrityError:
            # 并发下唯一约束兜底：另一请求先落库，按已提交处理
            report = QuestionReport.objects.filter(
                question=question, user=request.user
            ).first()
            if report is not None:
                return Response(
                    {
                        "code": "REPORT_EXISTS",
                        "id": report.pk,
                        "detail": "该题你已提交过反馈",
                    }
                )
            raise

        return Response(
            {"code": "REPORT_OK", "id": report.pk},
            status=status.HTTP_201_CREATED,
        )


def _positive_int_param(params, key, default, max_value=None):
    raw = params.get(key)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({key: "必须为正整数"})
    if value < 1:
        raise ValidationError({key: "必须为正整数"})
    if max_value is not None and value > max_value:
        raise ValidationError({key: "不能超过 %d" % max_value})
    return value


def _paginate_queryset(request, queryset, serializer_class, default_page_size=20):
    page = _positive_int_param(request.query_params, "page", 1)
    page_size = _positive_int_param(
        request.query_params, "page_size", default_page_size, max_value=100
    )
    count = queryset.count()
    start = (page - 1) * page_size
    items = list(queryset[start:start + page_size])
    data = serializer_class(items, many=True).data
    total_pages = (count + page_size - 1) // page_size if count else 0
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "results": data,
    }


def _filter_reports(queryset, params, *, include_status=True):
    """反馈列表通用过滤：状态/类型/学科/题目ID/用户/提交日期。"""
    if include_status:
        status_value = params.get("status")
        if status_value not in (None, ""):
            stored = normalize_status_input(status_value)
            if stored is None:
                raise ValidationError(
                    {"status": "状态必须是 pending/processing/resolved/rejected（或旧值 new/fixed/ignored）"}
                )
            queryset = queryset.filter(status=stored)
    reason_value = params.get("reason_type")
    if reason_value not in (None, ""):
        if reason_value not in dict(QuestionReport.REASON_CHOICES):
            raise ValidationError({"reason_type": "未知的反馈类型"})
        queryset = queryset.filter(reason_type=reason_value)
    subject_value = params.get("subject")
    if subject_value not in (None, ""):
        if not str(subject_value).isdigit():
            raise ValidationError({"subject": "学科 ID 必须为数字"})
        queryset = queryset.filter(question__subject_id=int(subject_value))
    question_value = params.get("question_id")
    if question_value not in (None, ""):
        if not str(question_value).isdigit():
            raise ValidationError({"question_id": "题目 ID 必须为数字"})
        queryset = queryset.filter(question_id=int(question_value))
    user_value = params.get("user")
    if user_value not in (None, ""):
        user_value = str(user_value).strip()
        if user_value.isdigit():
            queryset = queryset.filter(
                Q(user_id=int(user_value)) | Q(user__username=user_value)
            )
        else:
            queryset = queryset.filter(user__username__icontains=user_value)
    date_from = _parse_date(params.get("date_from"))
    date_to = _parse_date(params.get("date_to"))
    if date_from is not None:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to is not None:
        queryset = queryset.filter(created_at__date__lte=date_to)
    return queryset


def _report_admin_queryset():
    return QuestionReport.objects.select_related(
        "question", "question__subject", "user", "handled_by"
    )


class QuestionReportListView(ListAPIView):
    """报错列表（仅管理员）。

    兼容旧契约：不带 page/page_size 时仍返回裸数组，旧过滤参数不变。
    6.9.42：带 page/page_size 时返回分页结构 {count,page,page_size,total_pages,results,summary}；
    新增 question_id / user / date_from / date_to 过滤；summary 按除状态外的当前过滤条件统计。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]
    serializer_class = QuestionReportSerializer

    def get_queryset(self):
        queryset = _report_admin_queryset().order_by("-created_at", "-id")
        return _filter_reports(queryset, self.request.query_params)

    def list(self, request, *args, **kwargs):
        params = request.query_params
        base = _report_admin_queryset()
        filtered = _filter_reports(base, params).order_by("-created_at", "-id")
        if "page" in params or "page_size" in params:
            payload = _paginate_queryset(request, filtered, QuestionReportSerializer)
            payload["summary"] = report_summary(_filter_reports(base, params, include_status=False))
            return Response(payload)
        return Response(QuestionReportSerializer(filtered, many=True).data)


class QuestionReportSummaryView(APIView):
    """管理员反馈数量汇总（支持除状态外的相同过滤条件）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request):
        queryset = _filter_reports(
            _report_admin_queryset(), request.query_params, include_status=False
        )
        return Response(report_summary(queryset))


class QuestionReportDetailView(APIView):
    """报错详情与处理（仅管理员）。

    GET 返回完整快照 + 全部处理历史（含内部备注）；
    PATCH 支持 status（工作流名或旧值）/ admin_reply / internal_note，仅内部处理。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def _get_report(self, pk):
        report = _report_admin_queryset().filter(pk=pk).first()
        if report is None:
            return None
        return report

    def get(self, request, pk):
        report = self._get_report(pk)
        if report is None:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(QuestionReportAdminDetailSerializer(report).data)

    def patch(self, request, pk):
        if self._get_report(pk) is None:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = QuestionReportStatusSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            apply_report_update(pk, request.user, serializer.validated_data)
        except FeedbackValidationError as exc:
            raise ValidationError(exc.errors)
        except QuestionReport.DoesNotExist:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        report = self._get_report(pk)
        return Response(QuestionReportAdminDetailSerializer(report).data)


class MyQuestionReportListView(APIView):
    """6.9.42 普通用户查看自己提交的反馈（仅本人，分页，绝不含内部备注）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        queryset = (
            QuestionReport.objects.filter(user=request.user)
            .select_related("question", "question__subject", "handled_by")
            .order_by("-created_at", "-id")
        )
        queryset = _filter_reports(queryset, request.query_params)
        payload = _paginate_queryset(
            request, queryset, MyQuestionReportListSerializer, default_page_size=10
        )
        return Response(payload)


class MyQuestionReportDetailView(APIView):
    """6.9.42 普通用户查看单条自己的反馈详情；他人反馈一律 404（不泄露存在性）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        report = (
            QuestionReport.objects.filter(pk=pk, user=request.user)
            .select_related("question", "question__subject", "handled_by")
            .first()
        )
        if report is None:
            return Response(
                {"code": "REPORT_NOT_FOUND", "detail": "反馈不存在或无权查看"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(MyQuestionReportDetailSerializer(report).data)


# ---------------------------------------------------------------------------
# 6.9.43 每日出卷规则管理 API（仅管理员；预览只读）
# ---------------------------------------------------------------------------


def _rule_queryset():
    return DailyPaperRule.objects.select_related(
        "subject", "created_by", "updated_by"
    )


class PaperRuleListCreateView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request):
        queryset = _rule_queryset().order_by("subject_id")
        subject_value = request.query_params.get("subject")
        if subject_value not in (None, ""):
            if not str(subject_value).isdigit():
                raise ValidationError({"subject": "学科 ID 必须为数字"})
            queryset = queryset.filter(subject_id=int(subject_value))
        return Response(PaperRuleSerializer(queryset, many=True).data)

    def post(self, request):
        try:
            rule = create_rule(request.user, request.data)
        except RuleValidationError as exc:
            raise ValidationError(exc.errors)
        except RuleConflictError as exc:
            return Response(
                {
                    "code": "RULE_EXISTS",
                    "detail": next(iter(exc.errors.values())),
                    "errors": exc.errors,
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            PaperRuleSerializer(rule).data, status=status.HTTP_201_CREATED
        )


class PaperRuleDetailView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def _get_rule(self, pk):
        return _rule_queryset().filter(pk=pk).first()

    def get(self, request, pk):
        rule = self._get_rule(pk)
        if rule is None:
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(PaperRuleSerializer(rule).data)

    def patch(self, request, pk):
        if self._get_rule(pk) is None:
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            rule, changed = update_rule(pk, request.user, request.data)
        except RuleNotFound:
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except RuleValidationError as exc:
            raise ValidationError(exc.errors)
        except RuleVersionConflict as exc:
            return Response(
                {
                    "code": "RULE_VERSION_CONFLICT",
                    "detail": next(iter(exc.errors.values())),
                    "errors": exc.errors,
                },
                status=status.HTTP_409_CONFLICT,
            )
        data = dict(PaperRuleSerializer(rule).data)
        data["updated"] = changed
        return Response(data)


class PaperRuleHistoryView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request, pk):
        if not DailyPaperRule.objects.filter(pk=pk).exists():
            return Response(
                {"code": "RULE_NOT_FOUND", "detail": "出卷规则不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        logs = (
            DailyPaperRuleLog.objects.filter(rule_id=pk)
            .select_related("operator")
            .order_by("-created_at", "-id")
        )
        return Response(PaperRuleLogSerializer(logs, many=True).data)


class PaperRulePreviewView(APIView):
    """规则只读预览：校验草稿配置并计算可用题量与缺口，不写任何业务表。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        try:
            subject = resolve_subject(data.get("subject"))
        except RuleValidationError as exc:
            raise ValidationError(exc.errors)
        cleaned, errors = validate_rule_config(data)
        if errors:
            raise ValidationError(errors)
        target_date = _parse_date(data.get("date"))
        return Response(preview_subject_rule(subject, cleaned, target_date))


# ---------------------------------------------------------------------------
# 6.9.25 网页导入 API（仅管理员；文件在内存解析，不落盘）
# ---------------------------------------------------------------------------


class ImportBatchListSerializer(serializers.ModelSerializer):
    """批次列表：不携带 report 明细，降低列表接口开销。"""

    subject_name = serializers.SerializerMethodField()
    uploaded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = ImportBatch
        fields = (
            "id",
            "file_name",
            "source_filename",
            "subject",
            "subject_name",
            "total_rows",
            "success_count",
            "duplicate_count",
            "failed_count",
            "status",
            "mode",
            "uploaded_by",
            "uploaded_by_name",
            "imported_at",
        )

    def get_subject_name(self, obj):
        return obj.subject.name if obj.subject_id else None

    def get_uploaded_by_name(self, obj):
        return obj.uploaded_by.username if obj.uploaded_by_id else None


class ImportBatchDetailSerializer(ImportBatchListSerializer):
    """批次详情：额外返回逐行失败原因（report.items）。"""

    class Meta(ImportBatchListSerializer.Meta):
        fields = ImportBatchListSerializer.Meta.fields + ("report",)


def _import_subject(request):
    """从表单字段解析学科；缺失/非法/不存在统一 400。"""
    raw = request.data.get("subject")
    if raw in (None, ""):
        raise ValidationError({"subject": "请选择学科"})
    try:
        return Subject.objects.get(pk=int(raw))
    except (TypeError, ValueError):
        raise ValidationError({"subject": "学科 ID 必须为数字"})
    except Subject.DoesNotExist:
        raise ValidationError({"subject": "学科不存在"})


def _import_upload(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise ValidationError({"file": "请选择上传文件"})
    return uploaded


def _audit_import(kind, request, filename, rows, result, http_status, subject=None):
    """导入审计：只写白名单字段，绝不写文件内容或凭据。"""
    write_event(
        kind,
        ip=client_ip(request),
        path=request.path,
        status=http_status,
        username=getattr(request.user, "username", "") or "",
        filename=str(filename or "")[:120],
        rows=rows,
        result=str(result)[:120],
        subject=subject.name if subject is not None else "",
    )


def _parse_import_request(request, subject):
    """公共前置：取出上传对象 → 内存解析 → 返回 (uploaded, rows) 或 Response 错误。"""
    uploaded = _import_upload(request)
    try:
        rows = parse_upload(
            uploaded.read(), uploaded.name, uploaded.content_type, subject.name
        )
    except ImportInputError as exc:
        return None, None, Response(
            {"code": "IMPORT_INVALID", "detail": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return uploaded, rows, None


class ImportPreviewView(APIView):
    """POST /api/imports/preview/：只校验不写库，返回逐行错误与统计。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def post(self, request):
        try:
            subject = _import_subject(request)
            uploaded, rows, error = _parse_import_request(request, subject)
        except ValidationError:
            # 学科/文件字段缺失也要留下审计痕迹（不记请求体内容）
            _audit_import(
                "import_preview", request, "", 0, "invalid",
                status.HTTP_400_BAD_REQUEST,
            )
            raise
        if error is not None:
            _audit_import(
                "import_preview", request, getattr(uploaded, "name", ""),
                0, "invalid", error.status_code, subject,
            )
            return error
        stats = preview_import(rows, subject, request.user)
        _audit_import(
            "import_preview", request, uploaded.name, stats["total"],
            f"ok={stats['ok']} duplicate={stats['duplicate']} invalid={stats['invalid']} "
            f"near={stats.get('near_duplicate', 0)}",
            status.HTTP_200_OK, subject,
        )
        return Response({"code": "PREVIEW_OK", **stats})


class ImportApplyView(APIView):
    """POST /api/imports/：正式导入（confirm=true）；GET：批次列表（分页）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]

    def get(self, request):
        try:
            page = max(1, int(request.query_params.get("page", 1)))
            page_size = min(100, max(1, int(request.query_params.get("page_size", 20))))
        except (TypeError, ValueError):
            raise ValidationError({"page": "page / page_size 必须为整数"})
        queryset = ImportBatch.objects.select_related(
            "subject", "uploaded_by"
        ).all()
        total = queryset.count()
        rows = queryset[(page - 1) * page_size:page * page_size]
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": ImportBatchListSerializer(rows, many=True).data,
        })

    def post(self, request):
        confirm = str(request.data.get("confirm", "")).strip().lower()
        if confirm not in ("true", "1", "yes"):
            return Response(
                {
                    "code": "CONFIRM_REQUIRED",
                    "detail": "正式导入必须携带 confirm=true（请先调用 preview）",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            subject = _import_subject(request)
            uploaded, rows, error = _parse_import_request(request, subject)
        except ValidationError:
            _audit_import(
                "import_apply", request, "", 0, "invalid",
                status.HTTP_400_BAD_REQUEST,
            )
            raise
        if error is not None:
            _audit_import(
                "import_apply", request, getattr(uploaded, "name", ""),
                0, "invalid", error.status_code, subject,
            )
            return error
        result = apply_import(
            rows, subject, request.user,
            source_filename=uploaded.name,
            batch_name=f"网页导入: {uploaded.name}",
        )
        _audit_import(
            "import_apply", request, uploaded.name, result["total"],
            f"success={result['success']} duplicate={result['duplicate']} "
            f"failed={result['failed']} near={result.get('near_duplicate', 0)} "
            f"batch={result['batch_id']}",
            status.HTTP_201_CREATED, subject,
        )
        return Response({"code": "IMPORT_OK", **result}, status=status.HTTP_201_CREATED)


class ImportDetailView(RetrieveAPIView):
    """GET /api/imports/{id}/：批次详情 + 逐行失败原因（仅管理员）。"""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAdminUser]
    serializer_class = ImportBatchDetailSerializer
    queryset = ImportBatch.objects.select_related("subject", "uploaded_by").all()


# ---------------------------------------------------------------------------
# 6.9.26 错题本 + 重练（登录用户；只读优先）
# ---------------------------------------------------------------------------


def _wrong_book_pagination(request):
    """解析错题列表分页参数，统一 400 错误。"""
    try:
        page = max(1, int(request.query_params.get("page", 1)))
        page_size = min(100, max(1, int(request.query_params.get("page_size", 20))))
    except (TypeError, ValueError):
        raise ValidationError({"page": "page / page_size 必须为整数"})
    return page, page_size


def _serialize_wrong_entry(entry):
    """错题详情序列化：题干快照、原答案、当时作答、解析、答错次数。"""
    snap = entry.snapshot or {}
    return {
        "id": entry.pk,
        "question_id": entry.question_id,
        "content": snap.get("content", ""),
        "question_type": snap.get("question_type", ""),
        "answer": snap.get("answer", {}),
        "explanation": snap.get("explanation", ""),
        "options": snap.get("options", []),
        "knowledge_points": snap.get("knowledge_points", []),
        "user_answer": entry.last_wrong_answer or {},
        "wrong_count": entry.wrong_count,
        "correct_streak": entry.correct_streak,
        "is_mastered": entry.mastered_at is not None,
        "last_wrong_at": entry.last_wrong_at,
        "mastered_at": entry.mastered_at,
    }


class WrongBookSummaryView(APIView):
    """GET /api/wrong-book/summary/：按知识点聚合当前用户错题。

    每个知识点返回错题数 / 未掌握数 / 已掌握数 / 最近错误时间（按知识点计数）；
    顶层 total/unmastered_total/mastered_total 按唯一错题记录统计（6.9.37）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        groups = aggregate_by_knowledge_point(request.user)
        # 6.9.37：汇总数字必须按 WrongQuestion 唯一记录统计。
        # groups 内的 total/unmastered/mastered 仍是按知识点计数（一题多知识点会重复），
        # 供按知识点重练使用，不能拿来当用户级错题总数。
        entries = WrongQuestion.objects.filter(user=request.user)
        unmastered_total = entries.filter(mastered_at__isnull=True).count()
        mastered_total = entries.filter(mastered_at__isnull=False).count()
        return Response(
            {
                "code": "WRONG_SUMMARY_OK",
                "total": unmastered_total + mastered_total,
                "unmastered_total": unmastered_total,
                "mastered_total": mastered_total,
                "groups": groups,
            }
        )


class WrongBookItemsView(APIView):
    """GET /api/wrong-book/items/：分页返回错题详情（只读）。

    查询参数：
      - knowledge_point_id：按知识点筛选；
      - include_mastered=1：包含已掌握（默认只返回未掌握）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        page, page_size = _wrong_book_pagination(request)
        kp_raw = request.query_params.get("knowledge_point_id")
        knowledge_point_id = None
        if kp_raw not in (None, ""):
            if not str(kp_raw).isdigit():
                raise ValidationError({"knowledge_point_id": "知识点 ID 必须为数字"})
            knowledge_point_id = int(kp_raw)
        include_mastered = str(request.query_params.get("include_mastered", "")).lower() in (
            "1", "true", "yes"
        )
        queryset = list_wrong_questions(
            request.user,
            knowledge_point_id=knowledge_point_id,
            include_mastered=include_mastered,
        )
        total = queryset.count()
        rows = queryset[(page - 1) * page_size:page * page_size]
        return Response(
            {
                "code": "WRONG_ITEMS_OK",
                "count": total,
                "page": page,
                "page_size": page_size,
                "results": [_serialize_wrong_entry(entry) for entry in rows],
            }
        )


class WrongBookRetestView(APIView):
    """POST /api/wrong-book/retest/：从错题池生成重练卷（幂等）。

    复用 paper_service.get_or_create_retest_paper：当天同筛选条件已有未提交
    重练卷则直接复用；返回结构与日常卷一致（DailyPaperSerializer），
    前端据此跳转同一答题页。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        kp_raw = request.data.get("knowledge_point_id")
        knowledge_point_id = None
        if kp_raw not in (None, ""):
            if not str(kp_raw).isdigit():
                raise ValidationError({"knowledge_point_id": "知识点 ID 必须为数字"})
            knowledge_point_id = int(kp_raw)
        try:
            limit = int(request.data.get("limit", 10))
        except (TypeError, ValueError):
            raise ValidationError({"limit": "题量必须为整数"})
        if limit < 1 or limit > 50:
            raise ValidationError({"limit": "题量须在 1-50 之间"})

        try:
            paper, created = get_or_create_retest_paper(
                request.user, knowledge_point_id=knowledge_point_id, limit=limit
            )
        except PaperGenerationError as exc:
            return Response(
                {"code": exc.code, "detail": exc.message},
                status=status.HTTP_409_CONFLICT,
            )
        # 不改动 DailyPaperSerializer，避免破坏 6.9.12「today?subject= 严格旧结构」
        # 约定；重练卷的来源标记在该 API 响应里单独给出。
        paper_payload = dict(DailyPaperSerializer(paper).data)
        paper_payload["source"] = paper.source
        return Response(
            {
                "code": "RETEST_CREATED" if created else "RETEST_REUSED",
                "created": created,
                "paper": paper_payload,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 6.9.52 专项练习：筛选/自选题组卷 + 逐题作答即时反馈
# ---------------------------------------------------------------------------


def _parse_int_list(value, field, max_items=None):
    """把请求体里的 ID/枚举数组校验成 int 列表（去重保序）。"""
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValidationError({field: "必须为数组"})
    out = []
    for raw in value:
        if isinstance(raw, bool) or not isinstance(raw, (int, str)):
            raise ValidationError({field: "元素必须为整数"})
        try:
            num = int(raw)
        except (TypeError, ValueError):
            raise ValidationError({field: "元素必须为整数"})
        if num < 1:
            raise ValidationError({field: "元素必须为正整数"})
        if num not in out:
            out.append(num)
    if max_items is not None and len(out) > max_items:
        raise ValidationError({field: "最多选择 %d 项" % max_items})
    return out


def _parse_choice_list(value, field, allowed):
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValidationError({field: "必须为数组"})
    out = []
    for raw in value:
        if raw not in allowed:
            raise ValidationError({field: "包含不支持的取值：%s" % raw})
        if raw not in out:
            out.append(raw)
    return out


def _optional_int(value, field):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValidationError({field: "必须为正整数"})
    try:
        num = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "必须为正整数"})
    if num < 1:
        raise ValidationError({field: "必须为正整数"})
    return num


class PracticeQuestionListView(APIView):
    """GET /api/practice/questions/：专项练习可选题（仅已发布 + 审核通过）。

    只返回题面（QuestionPublicSerializer，不含答案与解析），供「手动选题」页
    筛选勾选；普通登录用户即可访问（与题库只读口径一致）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        params = request.query_params
        subject_id = _optional_int(params.get("subject"), "subject")
        kp_id = _optional_int(params.get("knowledge_point"), "knowledge_point")
        qtype = params.get("question_type") or None
        if qtype is not None and qtype not in dict(Question.TYPE_CHOICES):
            raise ValidationError({"question_type": "不支持的题型"})
        difficulty = _optional_int(params.get("difficulty"), "difficulty")
        if difficulty is not None and difficulty not in (1, 2, 3):
            raise ValidationError({"difficulty": "难度须为 1-3"})
        search = (params.get("search") or "").strip() or None

        queryset = practice_candidate_queryset(
            subject_id=subject_id,
            knowledge_point_ids=[kp_id] if kp_id else None,
            question_types=[qtype] if qtype else None,
            difficulty=difficulty,
            search=search,
        ).prefetch_related("options", "knowledge_points")
        payload = _paginate_queryset(
            request, queryset, QuestionPublicSerializer, default_page_size=20
        )
        payload.update({"code": "PRACTICE_QUESTIONS_OK"})
        return Response(payload)


class PracticePaperView(APIView):
    """专项练习卷：GET 本人练习记录 / POST 组卷。

    POST 两种组卷方式：
      - 条件抽题：subject / knowledge_point_ids / question_types / difficulty /
        limit / search，从候选题中随机抽 min(limit, 候选数) 道；
      - 自选题目：question_ids（1-50 道，按传入顺序成卷）。
    生成的 DailyPaper：source=practice、owner=当前用户、答案即时可见
    （answer_unlock_at=生成时刻），逐题作答见 PracticeGradeView。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        limit = _positive_int_param(request.query_params, "limit", 20, max_value=50)
        papers = list(
            DailyPaper.objects.filter(
                owner=request.user, source=DailyPaper.SOURCE_PRACTICE
            )
            .select_related("subject")
            .order_by("-created_at")[:limit]
        )
        records_by_paper = {}
        if papers:
            for rec in AnswerRecord.objects.filter(
                paper_id__in=[p.pk for p in papers], user=request.user
            ).values("paper_id", "question_id", "is_correct"):
                records_by_paper.setdefault(rec["paper_id"], []).append(rec)
        results = []
        for paper in papers:
            records = records_by_paper.get(paper.pk, [])
            report = paper.selection_report or {}
            results.append(
                {
                    "id": paper.pk,
                    "created_at": paper.generated_at,
                    "paper_date": paper.paper_date,
                    "subject_id": paper.subject_id,
                    "subject_name": paper.subject.name if paper.subject_id else None,
                    "mode": report.get("mode", ""),
                    "question_count": paper.question_count,
                    "answered_count": len(records),
                    "correct_count": sum(1 for r in records if r["is_correct"]),
                }
            )
        return Response({"code": "PRACTICE_PAPERS_OK", "count": len(results), "results": results})

    def post(self, request):
        subject_id = _optional_int(request.data.get("subject"), "subject")
        if subject_id is not None and not Subject.objects.filter(pk=subject_id).exists():
            raise ValidationError({"subject": "学科不存在"})
        knowledge_point_ids = _parse_int_list(
            request.data.get("knowledge_point_ids"), "knowledge_point_ids", max_items=50
        )
        if knowledge_point_ids:
            existing = set(
                KnowledgePoint.objects.filter(pk__in=knowledge_point_ids).values_list(
                    "pk", flat=True
                )
            )
            missing = [k for k in knowledge_point_ids if k not in existing]
            if missing:
                raise ValidationError({"knowledge_point_ids": "知识点不存在"})
        question_types = _parse_choice_list(
            request.data.get("question_types"),
            "question_types",
            set(dict(Question.TYPE_CHOICES).keys()),
        )
        difficulty = _optional_int(request.data.get("difficulty"), "difficulty")
        if difficulty is not None and difficulty not in (1, 2, 3):
            raise ValidationError({"difficulty": "难度须为 1-3"})
        question_ids = _parse_int_list(
            request.data.get("question_ids"), "question_ids", max_items=PRACTICE_MAX_LIMIT
        )
        raw_limit = request.data.get("limit", PRACTICE_DEFAULT_LIMIT)
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            raise ValidationError({"limit": "题量必须为整数"})
        if limit < 1 or limit > PRACTICE_MAX_LIMIT:
            raise ValidationError({"limit": "题量须在 1-%d 之间" % PRACTICE_MAX_LIMIT})
        search = str(request.data.get("search") or "").strip() or None
        if len(search or "") > 100:
            raise ValidationError({"search": "关键词过长"})

        try:
            paper = create_practice_paper(
                request.user,
                subject_id=subject_id,
                knowledge_point_ids=knowledge_point_ids,
                question_types=question_types,
                difficulty=difficulty,
                limit=limit,
                question_ids=question_ids,
                search=search,
            )
        except PaperGenerationError as exc:
            return Response(
                {"code": exc.code, "detail": exc.message},
                status=status.HTTP_409_CONFLICT,
            )
        payload = dict(DailyPaperSerializer(paper).data)
        payload["source"] = paper.source
        return Response(
            {"code": "PRACTICE_CREATED", "paper": payload},
            status=status.HTTP_201_CREATED,
        )


class PracticeGradeView(APIView):
    """POST /api/practice/papers/<pk>/grade/：练习卷逐题提交并即时返回对错/解析。

    仅限本人（或管理员）的练习卷；请求体 {"question_id", "answer"}。
    复用 grade_answer 判分与 record_answer 错题沉淀（计入错题本与掌握度），
    并写入 AnswerRecord（与整卷提交同一张表），因此练习卷可随时恢复进度。
    对错与解析都直接返回，这是练习模式「边做边看」的明确设计。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, pk):
        paper = (
            _visible_papers_for_user(request.user)
            .filter(pk=pk, source=DailyPaper.SOURCE_PRACTICE)
            .first()
        )
        if paper is None:
            return Response(
                {"code": "PAPER_NOT_FOUND", "detail": "练习卷不存在"},
                status=status.HTTP_404_NOT_FOUND,
            )
        raw_qid = request.data.get("question_id")
        if isinstance(raw_qid, bool) or not str(raw_qid).isdigit():
            raise ValidationError({"question_id": "题目 ID 必须为正整数"})
        qid = int(raw_qid)
        item = paper.items.select_related("question").filter(question_id=qid).first()
        if item is None:
            raise ValidationError({"question_id": "题目不属于该练习卷"})
        user_answer = request.data.get("answer")
        if not isinstance(user_answer, dict):
            raise ValidationError({"answer": "答案格式错误"})
        snapshot = item.snapshot or {}
        is_correct, err = grade_answer(
            snapshot.get("question_type", ""), snapshot.get("answer", {}), user_answer
        )
        if err:
            raise ValidationError({"answer": err})
        AnswerRecord.objects.update_or_create(
            paper=paper,
            question_id=qid,
            user=request.user,
            defaults={"answer": user_answer, "is_correct": is_correct},
        )
        record_answer(
            request.user,
            item.question,
            is_correct,
            user_answer,
            snapshot=snapshot,
        )
        return Response(
            {
                "code": "PRACTICE_ANSWER_GRADED",
                "paper_id": paper.pk,
                "question_id": qid,
                "order": item.order,
                "question_type": snapshot.get("question_type", ""),
                "user_answer": user_answer,
                "is_correct": is_correct,
                "correct_answer": snapshot.get("answer", {}),
                "explanation": snapshot.get("explanation", ""),
            }
        )


# ---------------------------------------------------------------------------
# 6.9.53 学习统计：正确率趋势 / 薄弱知识点 / 错题重练进度（只读）
# ---------------------------------------------------------------------------


def _bounded_int_param(params, key, default, minimum, maximum):
    """读取并校验整数查询参数；缺省返回 default，越界/非法一律 400。"""
    raw = params.get(key)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({key: "必须为整数"})
    if value < minimum or value > maximum:
        raise ValidationError({key: "须在 %d-%d 之间" % (minimum, maximum)})
    return value


class LearningStatsView(APIView):
    """GET /api/stats/overview/：当前用户的学习统计总览（只读）。

    查询参数：
      - days：趋势天数，1-30，默认 14；
      - weak_limit：返回的薄弱知识点条数，1-20，默认 5。

    返回 overview（累计作答/正确率/连续学习天数）、range（区间汇总）、
    trend（逐日作答数与正确率，含无作答日期）、weak_points（按正确率升序的
    薄弱知识点）、review_progress（错题掌握与重练进度）。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        days = _bounded_int_param(
            request.query_params, "days", TREND_DEFAULT_DAYS, 1, TREND_MAX_DAYS
        )
        weak_limit = _bounded_int_param(
            request.query_params,
            "weak_limit",
            WEAK_DEFAULT_LIMIT,
            1,
            WEAK_MAX_LIMIT,
        )
        payload = build_learning_stats(
            request.user, days=days, weak_limit=weak_limit
        )
        payload["code"] = "LEARNING_STATS_OK"
        return Response(payload)


class DashboardSummaryView(APIView):
    """GET /api/dashboard/summary/：首页四卡片聚合（6.9.61，只读，登录用户）。

    一次请求替代首页旧的多请求聚合（全量题目列表 + 试卷列表 + 最多 30 次
    逐卷答案请求 + 状态 + 今日卷详情），口径见 dashboard_service 模块文档。
    返回：
      - counts：questions（题库总数）/ subjects（学科总数）；
      - mine：papers_considered（窗口内可见非练习卷数，最多 30）/ readable
        （其中已解锁可读卷数）/ answered / correct（当前用户作答数 / 答对数）；
      - today：has_paper / can_generate / subject_count / paper_id /
        question_count / answer_unlock_at。
    """

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        payload = build_dashboard_summary(request.user)
        payload["code"] = "DASHBOARD_SUMMARY_OK"
        return Response(payload)
