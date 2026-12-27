"""每日试卷 / 作答 / 提交 / 状态 / 生成视图（6.9.63 自 views.py 拆出）。"""

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..answer_service import grade_answer
from ..auth_views import SessionAuthentication401
from ..models import AnswerRecord, DailyPaper, Subject
from ..paper_report_service import build_paper_report
from ..paper_service import (
    AlreadyGenerated,
    PaperGenerationError,
    generate_all_subjects,
    get_generation_status,
    get_generation_status_brief,
    get_or_create_daily_paper,
    visible_papers_for_user as _visible_papers_for_user,
)
from ..serializers import DailyPaperListSerializer, DailyPaperSerializer
from ..wrong_book_service import record_answer
from .common import _parse_date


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
