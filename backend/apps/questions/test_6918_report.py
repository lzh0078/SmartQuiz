"""6.9.18：题目报错反馈回归测试（12 项）。

测试库为 Django 独立测试库，不碰生产库；数据统一 __TEST_6918_ 前缀。
报错只记录，绝不修改题目；本测试同时验证 review_status 不被改动。
"""

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.questions.models import Question, QuestionReport, Subject
from django.test import TestCase

User = get_user_model()
PREFIX = "__TEST_6918_"


class QuestionReportTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")
        self.question = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}题干 √(1+x²) 求定义域",
            question_type=Question.SINGLE,
            answer={"A": True},
            difficulty=2,
            status="published",
            review_status="approved",
        )
        self.user = User.objects.create_user(
            username=f"{PREFIX}user", password="test-pass-6918"
        )
        self.admin = User.objects.create_user(
            username=f"{PREFIX}admin", password="test-pass-6918", is_staff=True
        )
        self.url = f"/api/questions/{self.question.pk}/report/"

    def _client(self, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user=user)
        return client

    # 1. 登录用户提交报错 → 201，库里有记录
    def test_01_submit_report_creates_record(self):
        client = self._client(self.user)
        resp = client.post(
            self.url,
            {"reason_type": "image", "detail": "根号显示成对号", "suggested_answer": "A"},
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["code"], "REPORT_OK")
        report = QuestionReport.objects.get(pk=resp.data["id"])
        self.assertEqual(report.question_id, self.question.pk)
        self.assertEqual(report.user_id, self.user.pk)
        self.assertEqual(report.reason_type, "image")
        self.assertEqual(report.detail, "根号显示成对号")
        self.assertEqual(report.status, "new")

    # 2. 同一用户同题再报 → REPORT_EXISTS，库里仍只有 1 条
    def test_02_duplicate_report_returns_exists(self):
        client = self._client(self.user)
        first = client.post(self.url, {"reason_type": "stem"}, format="json")
        second = client.post(self.url, {"reason_type": "answer"}, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["code"], "REPORT_EXISTS")
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertEqual(QuestionReport.objects.count(), 1)

    # 3. 未登录提交 → 401
    def test_03_anonymous_submit_returns_401(self):
        resp = self._client().post(self.url, {"reason_type": "stem"}, format="json")
        self.assertEqual(resp.status_code, 401, resp.data)

    # 4. 非法 reason_type → 400
    def test_04_invalid_reason_type_returns_400(self):
        client = self._client(self.user)
        resp = client.post(self.url, {"reason_type": "not-a-type"}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(QuestionReport.objects.count(), 0)

    # 5. 管理员 GET 列表 → 200，能按 status 过滤
    def test_05_admin_list_filters_by_status(self):
        Report = QuestionReport
        Report.objects.create(question=self.question, user=self.user, status="new")
        other = Question.objects.create(
            subject=self.subject,
            content=f"{PREFIX}第二题",
            question_type=Question.SINGLE,
            answer={"A": True},
        )
        Report.objects.create(question=other, user=self.admin, status="fixed")
        client = self._client(self.admin)
        resp = client.get("/api/question-reports/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(len(resp.data), 2)
        filtered = client.get("/api/question-reports/?status=new")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(len(filtered.data), 1)
        self.assertEqual(filtered.data[0]["status"], "new")

    # 6. 普通用户 GET 列表 → 403
    def test_06_non_admin_list_returns_403(self):
        resp = self._client(self.user).get("/api/question-reports/")
        self.assertEqual(resp.status_code, 403, resp.data)

    # 7. 管理员 PATCH status=fixed → handled_at/handled_by 自动写入
    def test_07_patch_status_writes_handler(self):
        report = QuestionReport.objects.create(question=self.question, user=self.user)
        self.assertIsNone(report.handled_at)
        client = self._client(self.admin)
        resp = client.patch(
            f"/api/question-reports/{report.pk}/",
            {"status": "fixed"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        report.refresh_from_db()
        self.assertEqual(report.status, "fixed")
        self.assertIsNotNone(report.handled_at)
        self.assertEqual(report.handled_by_id, self.admin.pk)

    # 8. 报错不影响题目 review_status / content / answer
    def test_08_report_does_not_modify_question(self):
        before = {
            "review_status": self.question.review_status,
            "content": self.question.content,
            "answer": dict(self.question.answer),
            "status": self.question.status,
        }
        self._client(self.user).post(
            self.url, {"reason_type": "answer", "suggested_answer": "B"}, format="json"
        )
        self.question.refresh_from_db()
        self.assertEqual(self.question.review_status, before["review_status"])
        self.assertEqual(self.question.content, before["content"])
        self.assertEqual(self.question.answer, before["answer"])
        self.assertEqual(self.question.status, before["status"])

    # 9. 不同用户可对同一题分别报错
    def test_09_different_users_can_report_same_question(self):
        first = self._client(self.user).post(self.url, {"reason_type": "stem"}, format="json")
        second = self._client(self.admin).post(
            self.url, {"reason_type": "answer"}, format="json"
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(QuestionReport.objects.count(), 2)

    # 10. 列表支持 reason_type / subject 过滤
    def test_10_list_filters_by_reason_and_subject(self):
        QuestionReport.objects.create(
            question=self.question, user=self.user, reason_type="image"
        )
        other = Question.objects.create(
            subject=Subject.objects.create(name=f"{PREFIX}其他学科"),
            content=f"{PREFIX}异学科题",
            question_type=Question.SINGLE,
            answer={"A": True},
        )
        QuestionReport.objects.create(
            question=other, user=self.admin, reason_type="answer"
        )
        client = self._client(self.admin)
        by_reason = client.get("/api/question-reports/?reason_type=image")
        self.assertEqual(len(by_reason.data), 1)
        self.assertEqual(by_reason.data[0]["reason_type"], "image")
        by_subject = client.get(f"/api/question-reports/?subject={self.subject.pk}")
        self.assertEqual(len(by_subject.data), 1)

    # 11. 题目不存在 → 404
    def test_11_missing_question_returns_404(self):
        resp = self._client(self.user).post(
            "/api/questions/9999999/report/", {"reason_type": "stem"}, format="json"
        )
        self.assertEqual(resp.status_code, 404, resp.data)

    # 12. 非 new 状态再次 PATCH 不覆盖 handled_at（幂等保护）
    def test_12_repatch_does_not_overwrite_handler(self):
        report = QuestionReport.objects.create(
            question=self.question, user=self.user, status="ignored"
        )
        from django.utils import timezone

        old_time = timezone.now()
        report.handled_at = old_time
        report.handled_by = self.user
        report.save(update_fields=["handled_at", "handled_by"])
        resp = self._client(self.admin).patch(
            f"/api/question-reports/{report.pk}/", {"status": "fixed"}, format="json"
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        report.refresh_from_db()
        self.assertEqual(report.handled_by_id, self.user.pk)
        self.assertEqual(report.handled_at, old_time)
