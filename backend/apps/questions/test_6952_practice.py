"""6.9.52 专项练习：筛选/自选题组卷 + 逐题作答即时反馈测试。

覆盖：
  - 条件抽题组卷（学科/知识点/题型/难度/题量/关键词），题目必须已发布+审核通过；
  - 自选题目组卷（顺序保持、不可用题目拒绝、超上限拒绝）；
  - 练习卷立即解锁（/api/papers/<id>/answers/ 直接可读，详情仍脱敏）；
  - 逐题判分接口：返回对错/正确答案/解析、写入 AnswerRecord、沉淀错题本；
  - 自评题型（fill/short_answer）逐题判分；
  - 权限隔离：他人练习卷详情/答案/判分均 404，匿名 401；
  - 练习卷不混入 /api/papers/ 历史列表；练习记录列表带答题进度；
  - /api/practice/questions/ 只返回脱敏题面且支持筛选分页。
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.questions.models import (
    AnswerRecord,
    DailyPaper,
    PaperQuestion,
    Question,
    Subject,
    WrongQuestion,
    build_question_snapshot,
)

User = get_user_model()


class PracticeTestBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="practice_user", password="pw12345")
        self.other = User.objects.create_user(username="practice_other", password="pw12345")
        self.admin = User.objects.create_user(
            username="practice_admin", password="pw12345", is_staff=True
        )
        self.math = Subject.objects.create(name="数学")
        self.c_subject = Subject.objects.create(name="C程序设计")
        self.kp_deriv = self.math.knowledge_points.create(name="导数与微分")
        self.kp_limit = self.math.knowledge_points.create(name="极限与连续")
        self.kp_c = self.c_subject.knowledge_points.create(name="数组")

        self.q_single = self._question(
            self.math, "single", "1+1=?", {"A": True}, "基础加法", 1, [self.kp_limit]
        )
        self.q_multiple = self._question(
            self.math, "multiple", "下列哪些是偶数", {"A": True, "C": True}, "偶数是 2 的倍数",
            2, [self.kp_deriv],
            options=[("A", "2"), ("B", "3"), ("C", "4"), ("D", "5")],
        )
        self.q_fill = self._question(
            self.math, "fill", "∫2x dx = ____", {"text": "x²+C"}, "幂函数积分", 3, [self.kp_deriv]
        )
        self.q_c = self._question(
            self.c_subject, "single", "int a[3]; sizeof(a)=?", {"A": True}, "数组占 12 字节", 2, [self.kp_c]
        )
        self.q_draft = self._question(
            self.math, "single", "未审核题", {"A": True}, "", 1, [self.kp_limit],
            status="published", review_status="needs_review",
        )
        self.client = APIClient()

    def _question(
        self, subject, qtype, content, answer, explanation, difficulty, kps,
        status="published", review_status="approved", options=None,
    ):
        question = Question.objects.create(
            subject=subject, content=content, question_type=qtype, answer=answer,
            explanation=explanation, difficulty=difficulty,
            status=status, review_status=review_status,
        )
        question.knowledge_points.set(kps)
        if options is None:
            options = [("A", "1"), ("B", "2"), ("C", "3"), ("D", "4")] if qtype in (
                "single", "multiple"
            ) else []
        for index, (label, text) in enumerate(options):
            question.options.create(label=label, content=text, sort_order=index)
        return question

    def _create_practice(self, client=None, **payload):
        client = client or self.client
        return client.post("/api/practice/papers/", payload, format="json")


class PracticeCreateTests(PracticeTestBase):
    def test_01_create_by_filter_only_approved(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(subject=self.math.pk, limit=10)
        self.assertEqual(resp.status_code, 201, resp.content)
        data = resp.json()
        self.assertEqual(data["code"], "PRACTICE_CREATED")
        paper_payload = data["paper"]
        self.assertEqual(paper_payload["source"], "practice")
        paper = DailyPaper.objects.get(pk=paper_payload["id"])
        self.assertEqual(paper.source, DailyPaper.SOURCE_PRACTICE)
        self.assertEqual(paper.owner, self.user)
        # 3 道数学 approved 题；未审核题与跨学科题不得进入
        self.assertEqual(paper.question_count, 3)
        qids = set(paper.items.values_list("question_id", flat=True))
        self.assertEqual(qids, {self.q_single.pk, self.q_multiple.pk, self.q_fill.pk})
        self.assertNotIn(self.q_draft.pk, qids)
        self.assertNotIn(self.q_c.pk, qids)
        # 记录组卷方式
        self.assertEqual(paper.selection_report.get("kind"), "practice")
        self.assertEqual(paper.selection_report.get("mode"), "filter")
        # 首次抽取后随机题序与数量符合 limit
        self.assertLessEqual(paper.question_count, 10)
        # 题目顺序字段连续且快照含答案（内部存储），对外脱敏
        orders = list(paper.items.order_by("order").values_list("order", flat=True))
        self.assertEqual(orders, list(range(len(orders))))
        self.assertTrue(all(item.snapshot.get("answer") for item in paper.items.all()))

    def test_02_limit_capped_by_candidates(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(subject=self.math.pk, limit=50)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["paper"]["question_count"], 3)

    def test_03_filter_by_knowledge_point_and_type(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(
            subject=self.math.pk, knowledge_point_ids=[self.kp_deriv.pk],
            question_types=["multiple"], limit=10,
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        paper = DailyPaper.objects.get(pk=resp.json()["paper"]["id"])
        self.assertEqual(
            list(paper.items.values_list("question_id", flat=True)), [self.q_multiple.pk]
        )

    def test_04_filter_by_difficulty_and_search(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(subject=self.math.pk, difficulty=3, limit=10)
        self.assertEqual(resp.status_code, 201)
        paper = DailyPaper.objects.get(pk=resp.json()["paper"]["id"])
        self.assertEqual(list(paper.items.values_list("question_id", flat=True)), [self.q_fill.pk])
        resp2 = self._create_practice(subject=self.math.pk, search="偶数", limit=10)
        self.assertEqual(resp2.status_code, 201)
        paper2 = DailyPaper.objects.get(pk=resp2.json()["paper"]["id"])
        self.assertEqual(
            list(paper2.items.values_list("question_id", flat=True)), [self.q_multiple.pk]
        )

    def test_05_no_candidates_returns_409(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(subject=self.math.pk, search="不存在的关键词xyz")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["code"], "NO_CANDIDATES")

    def test_06_manual_question_ids_keeps_order(self):
        self.client.force_authenticate(self.user)
        ids = [self.q_fill.pk, self.q_c.pk, self.q_single.pk]
        resp = self._create_practice(question_ids=ids)
        self.assertEqual(resp.status_code, 201, resp.content)
        paper = DailyPaper.objects.get(pk=resp.json()["paper"]["id"])
        self.assertEqual(
            list(paper.items.order_by("order").values_list("question_id", flat=True)), ids
        )
        self.assertEqual(paper.question_count, 3)
        self.assertIsNone(paper.subject_id)  # 跨学科自选 -> subject 为空
        self.assertEqual(paper.selection_report.get("mode"), "manual")

    def test_07_manual_same_subject_sets_subject(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(question_ids=[self.q_single.pk, self.q_fill.pk])
        self.assertEqual(resp.status_code, 201)
        paper = DailyPaper.objects.get(pk=resp.json()["paper"]["id"])
        self.assertEqual(paper.subject_id, self.math.pk)

    def test_08_manual_rejects_unavailable_and_missing(self):
        self.client.force_authenticate(self.user)
        resp = self._create_practice(question_ids=[self.q_draft.pk])
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["code"], "QUESTIONS_UNAVAILABLE")
        resp2 = self._create_practice(question_ids=[99999999])
        self.assertEqual(resp2.status_code, 409)
        self.assertEqual(resp2.json()["code"], "QUESTIONS_CHANGED")

    def test_09_limit_and_ids_validation(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self._create_practice(subject=self.math.pk, limit=0).status_code, 400)
        self.assertEqual(self._create_practice(subject=self.math.pk, limit=51).status_code, 400)
        self.assertEqual(self._create_practice(question_ids="abc").status_code, 400)
        self.assertEqual(
            self._create_practice(subject=self.math.pk, question_types=["essay"]).status_code, 400
        )
        self.assertEqual(
            self._create_practice(subject=self.math.pk, knowledge_point_ids=[99999999]).status_code,
            400,
        )
        self.assertEqual(self._create_practice(subject=99999999).status_code, 400)

    def test_10_anonymous_cannot_create(self):
        resp = self._create_practice(subject=self.math.pk)
        self.assertEqual(resp.status_code, 401)


class PracticeAnswerTests(PracticeTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user)
        resp = self._create_practice(question_ids=[self.q_single.pk, self.q_multiple.pk])
        self.assertEqual(resp.status_code, 201, resp.content)
        self.paper_id = resp.json()["paper"]["id"]

    def test_11_detail_is_sanitized_but_answers_immediately_unlocked(self):
        detail = self.client.get(f"/api/papers/{self.paper_id}/")
        self.assertEqual(detail.status_code, 200)
        items = detail.json()["items"]
        self.assertTrue(items)
        for item in items:
            self.assertNotIn("answer", item["snapshot"])
            self.assertNotIn("explanation", item["snapshot"])
        answers = self.client.get(f"/api/papers/{self.paper_id}/answers/")
        self.assertEqual(answers.status_code, 200, answers.content)
        payload = answers.json()
        self.assertEqual(payload["code"], "ANSWER_UNLOCKED")
        self.assertEqual(len(payload["items"]), 2)
        target = next(i for i in payload["items"] if i["question_id"] == self.q_single.pk)
        self.assertEqual(target["answer"], {"A": True})
        self.assertTrue(target["explanation"])
        self.assertFalse(target["submitted"])

    def test_12_grade_wrong_returns_answer_and_records_wrong_book(self):
        resp = self.client.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_single.pk, "answer": {"B": True}},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertEqual(data["code"], "PRACTICE_ANSWER_GRADED")
        self.assertFalse(data["is_correct"])
        self.assertEqual(data["correct_answer"], {"A": True})
        self.assertEqual(data["explanation"], "基础加法")
        self.assertEqual(data["question_type"], "single")
        record = AnswerRecord.objects.get(
            paper_id=self.paper_id, question_id=self.q_single.pk, user=self.user
        )
        self.assertFalse(record.is_correct)
        self.assertEqual(record.answer, {"B": True})
        entry = WrongQuestion.objects.get(user=self.user, question=self.q_single)
        self.assertEqual(entry.wrong_count, 1)
        self.assertIsNone(entry.mastered_at)

    def test_13_grade_correct_multiple_and_streak_mastery(self):
        # 答错一次 → 沉淀错题
        self.client.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_multiple.pk, "answer": {"A": True}},
            format="json",
        )
        self.client.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_multiple.pk, "answer": {"A": True, "C": True}},
            format="json",
        )
        entry = WrongQuestion.objects.get(user=self.user, question=self.q_multiple)
        self.assertEqual(entry.correct_streak, 1)
        self.assertIsNone(entry.mastered_at)
        # 再建两份练习卷并答对同一题 → 连续答对 2 次达到掌握
        for _ in range(2):
            created = self._create_practice(question_ids=[self.q_multiple.pk])
            pid = created.json()["paper"]["id"]
            resp = self.client.post(
                f"/api/practice/papers/{pid}/grade/",
                {"question_id": self.q_multiple.pk, "answer": {"A": True, "C": True}},
                format="json",
            )
            self.assertTrue(resp.json()["is_correct"])
            entry.refresh_from_db()
        self.assertIsNotNone(entry.mastered_at)
        self.assertEqual(entry.correct_streak, 3)

    def test_14_grade_self_judged_fill(self):
        created = self._create_practice(question_ids=[self.q_fill.pk])
        pid = created.json()["paper"]["id"]
        resp = self.client.post(
            f"/api/practice/papers/{pid}/grade/",
            {"question_id": self.q_fill.pk, "answer": {"self_correct": True}},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.json()["is_correct"])
        self.assertEqual(resp.json()["correct_answer"], {"text": "x²+C"})
        # 自评错误 → 进错题本
        resp2 = self.client.post(
            f"/api/practice/papers/{pid}/grade/",
            {"question_id": self.q_fill.pk, "answer": {"self_correct": False}},
            format="json",
        )
        self.assertFalse(resp2.json()["is_correct"])
        self.assertTrue(
            WrongQuestion.objects.filter(user=self.user, question=self.q_fill).exists()
        )

    def test_15_grade_validation_errors(self):
        base = f"/api/practice/papers/{self.paper_id}/grade/"
        resp = self.client.post(base, {"question_id": self.q_single.pk, "answer": {}}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(base, {"question_id": self.q_fill.pk, "answer": {"A": True}}, format="json")
        self.assertEqual(resp.status_code, 400)  # 题目不属于该卷
        resp = self.client.post(base, {"question_id": "x", "answer": {"A": True}}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(base, {"question_id": self.q_single.pk, "answer": "A"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_16_progress_restore_via_answers_endpoint(self):
        self.client.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_single.pk, "answer": {"A": True}},
            format="json",
        )
        answers = self.client.get(f"/api/papers/{self.paper_id}/answers/").json()
        target = next(i for i in answers["items"] if i["question_id"] == self.q_single.pk)
        self.assertTrue(target["submitted"])
        self.assertTrue(target["is_correct"])
        self.assertEqual(target["user_answer"], {"A": True})

    def test_17_practice_paper_not_in_history_list_and_listed_in_practice_records(self):
        history = self.client.get("/api/papers/")
        self.assertEqual(history.status_code, 200)
        rows = history.json()
        rows = rows.get("results", rows) if isinstance(rows, dict) else rows
        self.assertNotIn(self.paper_id, [row["id"] for row in rows])
        records = self.client.get("/api/practice/papers/")
        self.assertEqual(records.status_code, 200)
        payload = records.json()
        self.assertEqual(payload["code"], "PRACTICE_PAPERS_OK")
        row = next(r for r in payload["results"] if r["id"] == self.paper_id)
        self.assertEqual(row["question_count"], 2)
        self.assertEqual(row["answered_count"], 0)
        self.assertEqual(row["mode"], "manual")
        self.client.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_single.pk, "answer": {"A": True}},
            format="json",
        )
        payload2 = self.client.get("/api/practice/papers/").json()
        row2 = next(r for r in payload2["results"] if r["id"] == self.paper_id)
        self.assertEqual(row2["answered_count"], 1)
        self.assertEqual(row2["correct_count"], 1)


class PracticeIsolationTests(PracticeTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.user)
        resp = self._create_practice(question_ids=[self.q_single.pk])
        self.paper_id = resp.json()["paper"]["id"]

    def test_18_other_user_cannot_access_or_grade(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f"/api/papers/{self.paper_id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/papers/{self.paper_id}/answers/").status_code, 404)
        resp = self.client.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_single.pk, "answer": {"A": True}},
            format="json",
        )
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(AnswerRecord.objects.filter(paper_id=self.paper_id).exists())
        # 他人练习记录里看不到这份卷
        rows = self.client.get("/api/practice/papers/").json()["results"]
        self.assertNotIn(self.paper_id, [r["id"] for r in rows])

    def test_19_daily_paper_cannot_be_graded_through_practice_endpoint(self):
        daily = DailyPaper.objects.create(
            paper_date=timezone.localdate(), subject=self.math, source=DailyPaper.SOURCE_DAILY
        )
        PaperQuestion.objects.create(
            paper=daily, question=self.q_single, order=0,
            snapshot=build_question_snapshot(self.q_single),
        )
        self.client.force_authenticate(self.user)
        resp = self.client.post(
            f"/api/practice/papers/{daily.pk}/grade/",
            {"question_id": self.q_single.pk, "answer": {"A": True}},
            format="json",
        )
        self.assertEqual(resp.status_code, 404)

    def test_20_anonymous_rejected(self):
        anon = APIClient()
        self.assertEqual(anon.get("/api/practice/papers/").status_code, 401)
        self.assertEqual(anon.get("/api/practice/questions/").status_code, 401)
        resp = anon.post(
            f"/api/practice/papers/{self.paper_id}/grade/",
            {"question_id": self.q_single.pk, "answer": {"A": True}},
            format="json",
        )
        self.assertEqual(resp.status_code, 401)


class PracticeQuestionListTests(PracticeTestBase):
    def test_21_list_only_approved_and_sanitized(self):
        self.client.force_authenticate(self.user)
        resp = self.client.get("/api/practice/questions/")
        self.assertEqual(resp.status_code, 200, resp.content)
        payload = resp.json()
        self.assertEqual(payload["code"], "PRACTICE_QUESTIONS_OK")
        ids = {row["id"] for row in payload["results"]}
        self.assertEqual(ids, {self.q_single.pk, self.q_multiple.pk, self.q_fill.pk, self.q_c.pk})
        self.assertNotIn(self.q_draft.pk, ids)
        for row in payload["results"]:
            self.assertNotIn("answer", row)
            self.assertNotIn("explanation", row)
            self.assertIn("content", row)
        self.assertEqual(payload["count"], 4)

    def test_22_list_filters_and_pagination(self):
        self.client.force_authenticate(self.user)
        by_subject = self.client.get("/api/practice/questions/", {"subject": self.math.pk}).json()
        self.assertEqual(by_subject["count"], 3)
        by_kp = self.client.get(
            "/api/practice/questions/", {"knowledge_point": self.kp_deriv.pk}
        ).json()
        self.assertEqual({r["id"] for r in by_kp["results"]}, {self.q_multiple.pk, self.q_fill.pk})
        by_type = self.client.get("/api/practice/questions/", {"question_type": "fill"}).json()
        self.assertEqual({r["id"] for r in by_type["results"]}, {self.q_fill.pk})
        by_diff = self.client.get("/api/practice/questions/", {"difficulty": 3}).json()
        self.assertEqual({r["id"] for r in by_diff["results"]}, {self.q_fill.pk})
        by_search = self.client.get("/api/practice/questions/", {"search": "sizeof"}).json()
        self.assertEqual({r["id"] for r in by_search["results"]}, {self.q_c.pk})
        page = self.client.get("/api/practice/questions/", {"page": 1, "page_size": 2}).json()
        self.assertEqual(page["count"], 4)
        self.assertEqual(len(page["results"]), 2)
        self.assertEqual(page["total_pages"], 2)
        self.assertEqual(
            self.client.get("/api/practice/questions/", {"question_type": "essay"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/api/practice/questions/", {"difficulty": 9}).status_code, 400
        )
