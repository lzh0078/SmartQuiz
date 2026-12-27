"""专项练习视图：筛选/自选题组卷与逐题作答即时反馈（6.9.63 自 views.py 拆出）。"""

from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..answer_service import grade_answer
from ..auth_views import SessionAuthentication401
from ..models import AnswerRecord, DailyPaper, KnowledgePoint, Question, Subject
from ..paper_service import (
    PRACTICE_DEFAULT_LIMIT,
    PRACTICE_MAX_LIMIT,
    PaperGenerationError,
    create_practice_paper,
    practice_candidate_queryset,
    visible_papers_for_user as _visible_papers_for_user,
)
from ..serializers import DailyPaperSerializer, QuestionPublicSerializer
from ..wrong_book_service import record_answer
from .common import (
    _optional_int,
    _paginate_queryset,
    _parse_choice_list,
    _parse_int_list,
    _positive_int_param,
)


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
