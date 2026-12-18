"""6.9.42 用户反馈管理测试（隔离测试库，不碰正式库）。

覆盖：
  - 用户提交反馈（原类型 + 新增 suggestion）与题目快照、不修改题目；
  - 管理员列表（兼容裸数组 + 分页结构）、汇总、筛选；
  - 管理员处理流程（pending→processing→resolved/rejected）、公开处理意见、内部备注、历史审计；
  - 普通用户仅能查看本人反馈、他人反馈 404、内部备注与管理员接口隔离；
  - 迁移 0013→0014 往返后既有反馈数据保留。
"""

import json
from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.questions.models import (
    Question,
    QuestionOption,
    QuestionReport,
    QuestionReportLog,
    Subject,
)

User = get_user_model()
PREFIX = "__TEST_6942_"


class FeedbackManagementTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name=f"{PREFIX}数学")
        self.question = self.make_question(f"{PREFIX}题干1")
        self.question2 = self.make_question(f"{PREFIX}题干2")
        self.question3 = self.make_question(f"{PREFIX}题干3")
        self.user_a = User.objects.create_user(
            username=f"{PREFIX}alice", password="test-pass-6942"
        )
        self.user_b = User.objects.create_user(
            username=f"{PREFIX}bob", password="test-pass-6942"
        )
        self.admin = User.objects.create_user(
            username=f"{PREFIX}admin",
            password="test-pass-6942",
            is_staff=True,
        )
        self.admin2 = User.objects.create_user(
            username=f"{PREFIX}admin2",
            password="test-pass-6942",
            is_staff=True,
        )

    def make_question(self, content):
        question = Question.objects.create(
            subject=self.subject,
            content=content,
            question_type=Question.SINGLE,
            answer={"A": True},
            explanation=f"{PREFIX}解析",
            difficulty=2,
            status="published",
            review_status="approved",
        )
        QuestionOption.objects.create(
            question=question, label="A", content="选项甲", sort_order=1
        )
        QuestionOption.objects.create(
            question=question, label="B", content="选项乙", sort_order=2
        )
        return question

    def client_for(self, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user=user)
        return client

    def submit(self, user, question, **extra):
        payload = {"reason_type": "stem", "detail": "测试说明"}
        payload.update(extra)
        return self.client_for(user).post(
            f"/api/questions/{question.pk}/report/", payload, format="json"
        )

    def make_report(self, user=None, question=None, **kwargs):
        return QuestionReport.objects.create(
            question=question or self.question,
            user=user or self.user_a,
            **kwargs,
        )

    # 1. 提交反馈：写入题目快照、默认待处理、不修改题目内容
    def test_01_submit_creates_snapshot_without_touching_question(self):
        before = {
            "content": self.question.content,
            "answer": dict(self.question.answer),
            "review_status": self.question.review_status,
            "status": self.question.status,
            "updated_at": self.question.updated_at,
        }
        resp = self.client_for(self.user_a).post(
            f"/api/questions/{self.question.pk}/report/",
            {
                "reason_type": "suggestion",
                "detail": "建议增加解题步骤",
                "suggested_answer": "B",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        report = QuestionReport.objects.get(pk=resp.data["id"])
        self.assertEqual(report.status, "new")
        self.assertEqual(report.user_id, self.user_a.pk)
        self.assertEqual(report.question_id, self.question.pk)
        snapshot = report.question_snapshot
        self.assertEqual(snapshot["content"], self.question.content)
        self.assertEqual(snapshot["subject_name"], self.subject.name)
        self.assertEqual(snapshot["question_type"], "single")
        self.assertEqual(snapshot["answer"], {"A": True})
        self.assertEqual(len(snapshot["options"]), 2)
        self.question.refresh_from_db()
        self.assertEqual(self.question.content, before["content"])
        self.assertEqual(self.question.answer, before["answer"])
        self.assertEqual(self.question.review_status, before["review_status"])
        self.assertEqual(self.question.status, before["status"])
        self.assertEqual(self.question.updated_at, before["updated_at"])

    # 2. 支持全部反馈类型（含新增 suggestion），非法类型 400，重复提交幂等
    def test_02_reason_types_and_duplicate_submit(self):
        valid_types = [
            "stem",
            "option",
            "answer",
            "explanation",
            "image",
            "other",
            "suggestion",
        ]
        for index, reason in enumerate(valid_types):
            question = self.make_question(f"{PREFIX}类型题{index}")
            resp = self.submit(self.user_a, question, reason_type=reason)
            self.assertEqual(resp.status_code, 201, (reason, resp.data))
            self.assertEqual(resp.data["code"], "REPORT_OK")
        invalid_q = self.make_question(f"{PREFIX}非法类型题")
        bad = self.submit(self.user_a, invalid_q, reason_type="not-a-type")
        self.assertEqual(bad.status_code, 400, bad.data)
        first = self.submit(self.user_b, self.question, reason_type="answer")
        again = self.submit(self.user_b, self.question, reason_type="stem")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.data["code"], "REPORT_EXISTS")
        self.assertEqual(again.data["id"], first.data["id"])
        self.assertEqual(
            QuestionReport.objects.filter(
                question=self.question, user=self.user_b
            ).count(),
            1,
        )

    # 3. 管理员列表：无分页参数保持裸数组兼容；带分页返回结构化分页 + summary
    def test_03_admin_list_pagination_and_legacy_array(self):
        self.make_report(self.user_a, self.question)
        self.make_report(self.user_b, self.question)
        self.make_report(self.admin, self.question2, status="processing")
        client = self.client_for(self.admin)
        legacy = client.get("/api/question-reports/")
        self.assertEqual(legacy.status_code, 200)
        self.assertIsInstance(legacy.data, list)
        self.assertEqual(len(legacy.data), 3)

        page = client.get("/api/question-reports/?page=1&page_size=2")
        self.assertEqual(page.status_code, 200, page.data)
        self.assertEqual(page.data["count"], 3)
        self.assertEqual(page.data["page"], 1)
        self.assertEqual(page.data["page_size"], 2)
        self.assertEqual(page.data["total_pages"], 2)
        self.assertEqual(len(page.data["results"]), 2)
        self.assertEqual(
            page.data["summary"],
            {"total": 3, "pending": 2, "processing": 1, "resolved": 0, "rejected": 0},
        )
        second = client.get("/api/question-reports/?page=2&page_size=2")
        self.assertEqual(len(second.data["results"]), 1)
        self.assertIn("internal_note", page.data["results"][0])
        self.assertIn("handled_by_name", page.data["results"][0])

    # 4. 汇总接口：总数/待处理/处理中/已解决/已驳回
    def test_04_admin_summary_counts(self):
        self.make_report(self.user_a, self.question, status="new")
        self.make_report(self.user_b, self.question, status="processing")
        self.make_report(self.admin, self.question2, status="fixed")
        self.make_report(self.admin2, self.question3, status="ignored")
        resp = self.client_for(self.admin).get("/api/question-reports/summary/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            resp.data,
            {"total": 4, "pending": 1, "processing": 1, "resolved": 1, "rejected": 1},
        )

    # 5. 管理员筛选：状态（新旧别名）/类型/学科/题目ID/用户/日期；非法参数 400
    def test_05_admin_filters(self):
        r1 = self.make_report(self.user_a, self.question, status="new", reason_type="stem")
        r2 = self.make_report(
            self.user_b, self.question2, status="fixed", reason_type="answer"
        )
        other_subject = Subject.objects.create(name=f"{PREFIX}英语")
        q3 = Question.objects.create(
            subject=other_subject,
            content=f"{PREFIX}英语题",
            question_type=Question.SINGLE,
            answer={"A": True},
            status="published",
            review_status="approved",
        )
        r3 = self.make_report(self.admin, q3, status="ignored", reason_type="image")
        old = timezone.now() - timedelta(days=40)
        QuestionReport.objects.filter(pk=r1.pk).update(created_at=old)
        QuestionReport.objects.filter(pk=r2.pk).update(
            created_at=timezone.make_aware(datetime(2026, 12, 10, 10, 0))
        )
        QuestionReport.objects.filter(pk=r3.pk).update(
            created_at=timezone.make_aware(datetime(2026, 12, 15, 10, 0))
        )
        client = self.client_for(self.admin)

        def ids(query):
            resp = client.get("/api/question-reports/?" + query)
            self.assertEqual(resp.status_code, 200, (query, resp.data))
            return sorted(item["id"] for item in resp.data)

        self.assertEqual(ids("status=pending"), [r1.pk])
        self.assertEqual(ids("status=new"), [r1.pk])  # 旧值兼容
        self.assertEqual(ids("status=resolved"), [r2.pk])
        self.assertEqual(ids("status=rejected"), [r3.pk])
        self.assertEqual(ids("reason_type=answer"), [r2.pk])
        self.assertEqual(ids(f"subject={other_subject.pk}"), [r3.pk])
        self.assertEqual(ids(f"question_id={self.question2.pk}"), [r2.pk])
        self.assertEqual(ids("user=alice"), [r1.pk])
        self.assertEqual(ids(f"user={self.user_b.pk}"), [r2.pk])
        self.assertEqual(ids("date_from=2026-12-01&date_to=2026-12-12"), [r2.pk])
        self.assertEqual(ids("date_from=2026-12-11"), [r3.pk])

        # 汇总按除状态外的过滤条件统计
        summary = client.get("/api/question-reports/summary/?user=alice").data
        self.assertEqual(summary["total"], 1)
        self.assertEqual(summary["pending"], 1)

        for bad_query in (
            "status=unknown",
            "reason_type=unknown",
            "subject=abc",
            "question_id=abc",
            "date_from=2026/12/01",
        ):
            bad = client.get("/api/question-reports/?" + bad_query)
            self.assertEqual(bad.status_code, 400, (bad_query, bad.data))
        self.assertEqual(
            client.get("/api/question-reports/?page=0").status_code, 400
        )
        self.assertEqual(
            client.get("/api/question-reports/?page_size=101").status_code, 400
        )

    # 6. 权限边界：普通用户/匿名不能访问管理员接口
    def test_06_admin_endpoints_require_admin(self):
        report = self.make_report()
        normal = self.client_for(self.user_a)
        anon = self.client_for()
        url = f"/api/question-reports/{report.pk}/"
        self.assertEqual(normal.get("/api/question-reports/").status_code, 403)
        self.assertEqual(normal.get("/api/question-reports/summary/").status_code, 403)
        self.assertEqual(normal.get(url).status_code, 403)
        self.assertEqual(
            normal.patch(url, {"status": "resolved"}, format="json").status_code, 403
        )
        self.assertEqual(
            normal.patch(
                url, {"admin_reply": "越权"}, format="json"
            ).status_code,
            403,
        )
        self.assertEqual(anon.get("/api/question-reports/").status_code, 401)
        self.assertEqual(anon.get(url).status_code, 401)
        self.assertEqual(
            anon.patch(url, {"status": "resolved"}, format="json").status_code, 401
        )
        report.refresh_from_db()
        self.assertEqual(report.status, "new")
        self.assertEqual(report.admin_reply, "")
        self.assertFalse(QuestionReportLog.objects.exists())

    # 7. 管理员处理流程：状态流转 + 公开意见 + 历史记录完整
    def test_07_admin_process_flow_and_history(self):
        report = self.make_report(self.user_a, self.question)
        admin = self.client_for(self.admin)
        url = f"/api/question-reports/{report.pk}/"
        first = admin.patch(
            url,
            {"status": "processing", "admin_reply": "已受理，正在核实"},
            format="json",
        )
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["status"], "processing")
        self.assertEqual(first.data["workflow_status"], "processing")
        self.assertEqual(first.data["status_label"], "处理中")
        self.assertEqual(first.data["admin_reply"], "已受理，正在核实")
        report.refresh_from_db()
        self.assertEqual(report.status, "processing")
        self.assertEqual(report.handled_by_id, self.admin.pk)
        self.assertIsNone(report.handled_at)

        second = admin.patch(
            url,
            {"status": "resolved", "admin_reply": "题干已修正，感谢反馈"},
            format="json",
        )
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(second.data["workflow_status"], "resolved")
        self.assertEqual(second.data["status_label"], "已解决")
        self.assertIsNotNone(second.data["handled_at"])
        report.refresh_from_db()
        self.assertEqual(report.status, "fixed")
        self.assertEqual(report.admin_reply, "题干已修正，感谢反馈")
        self.assertEqual(report.handled_by_id, self.admin.pk)

        logs = list(report.logs.order_by("created_at", "id"))
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0].action, "status")
        self.assertEqual((logs[0].from_status, logs[0].to_status), ("pending", "processing"))
        self.assertEqual(logs[0].opinion, "已受理，正在核实")
        self.assertEqual(logs[0].operator_id, self.admin.pk)
        self.assertEqual((logs[1].from_status, logs[1].to_status), ("processing", "resolved"))
        self.assertEqual(logs[1].opinion, "题干已修正，感谢反馈")

    # 8. 旧落库值兼容：PATCH fixed/new/ignored 与工作流别名等价；rejected 映射 ignored
    def test_08_legacy_and_alias_status_mapping(self):
        report = self.make_report(self.user_a, self.question)
        admin = self.client_for(self.admin)
        url = f"/api/question-reports/{report.pk}/"
        resp = admin.patch(url, {"status": "fixed"}, format="json")
        self.assertEqual(resp.status_code, 200)
        report.refresh_from_db()
        self.assertEqual(report.status, "fixed")
        self.assertIsNotNone(report.handled_at)

        other = self.make_report(self.user_a, self.question2)
        rejected = admin.patch(
            f"/api/question-reports/{other.pk}/",
            {"status": "rejected", "admin_reply": "反馈内容与题目不符"},
            format="json",
        )
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assertEqual(rejected.data["status"], "ignored")
        self.assertEqual(rejected.data["workflow_status"], "rejected")
        other.refresh_from_db()
        self.assertEqual(other.status, "ignored")
        self.assertIsNotNone(other.handled_at)
        self.assertEqual(other.handled_by_id, self.admin.pk)
        log = other.logs.get()
        self.assertEqual(log.to_status, "rejected")
        self.assertEqual(log.opinion, "反馈内容与题目不符")

    # 9. 非法输入：未知状态/超长意见/不存在的反馈
    def test_09_invalid_updates_and_missing_ids(self):
        report = self.make_report(self.user_a, self.question)
        admin = self.client_for(self.admin)
        url = f"/api/question-reports/{report.pk}/"
        bad_status = admin.patch(url, {"status": "closed"}, format="json")
        self.assertEqual(bad_status.status_code, 400, bad_status.data)
        self.assertIn("status", bad_status.data)
        too_long = admin.patch(
            url, {"admin_reply": "长" * 1001}, format="json"
        )
        self.assertEqual(too_long.status_code, 400, too_long.data)
        self.assertIn("admin_reply", too_long.data)
        too_long_note = admin.patch(
            url, {"internal_note": "备" * 1001}, format="json"
        )
        self.assertEqual(too_long_note.status_code, 400, too_long_note.data)
        self.assertIn("internal_note", too_long_note.data)
        report.refresh_from_db()
        self.assertEqual(report.status, "new")
        self.assertEqual(report.admin_reply, "")

        self.assertEqual(
            admin.get("/api/question-reports/9999999/").status_code, 404
        )
        self.assertEqual(
            admin.patch(
                "/api/question-reports/9999999/", {"status": "resolved"}, format="json"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client_for(self.user_a)
            .get("/api/my/question-reports/9999999/")
            .status_code,
            404,
        )

    # 10. 普通用户仅能查看自己的反馈；A 访问 B 的反馈 404
    def test_10_user_ownership_isolation(self):
        a_report = self.make_report(self.user_a, self.question)
        b_report = self.make_report(self.user_b, self.question2)
        admin = self.client_for(self.admin)
        admin.patch(
            f"/api/question-reports/{a_report.pk}/",
            {
                "status": "resolved",
                "admin_reply": "A 的处理结果",
                "internal_note": "内部备注-仅管理员-A",
            },
            format="json",
        )
        admin.patch(
            f"/api/question-reports/{b_report.pk}/",
            {
                "status": "rejected",
                "admin_reply": "B 的处理结果",
                "internal_note": "内部备注-仅管理员-B",
            },
            format="json",
        )
        client_a = self.client_for(self.user_a)
        listing = client_a.get("/api/my/question-reports/")
        self.assertEqual(listing.status_code, 200, listing.data)
        self.assertEqual(listing.data["count"], 1)
        self.assertEqual(listing.data["results"][0]["id"], a_report.pk)
        self.assertNotIn("internal_note", listing.data["results"][0])

        own_detail = client_a.get(f"/api/my/question-reports/{a_report.pk}/")
        self.assertEqual(own_detail.status_code, 200, own_detail.data)
        self.assertEqual(own_detail.data["admin_reply"], "A 的处理结果")
        self.assertEqual(own_detail.data["workflow_status"], "resolved")
        self.assertEqual(own_detail.data["status_label"], "已解决")
        self.assertNotIn("internal_note", own_detail.data)
        self.assertNotIn("内部备注-仅管理员-A", json.dumps(own_detail.data, ensure_ascii=False))
        self.assertNotIn("answer", own_detail.data["question_snapshot"])
        self.assertNotIn("explanation", own_detail.data["question_snapshot"])

        cross = client_a.get(f"/api/my/question-reports/{b_report.pk}/")
        self.assertEqual(cross.status_code, 404, cross.data)
        self.assertEqual(cross.data["code"], "REPORT_NOT_FOUND")
        self.assertNotIn("B 的处理结果", json.dumps(cross.data, ensure_ascii=False))

        client_b = self.client_for(self.user_b)
        self.assertEqual(
            client_b.get(f"/api/my/question-reports/{b_report.pk}/").status_code, 200
        )
        self.assertEqual(
            self.client_for().get("/api/my/question-reports/").status_code, 401
        )

    # 11. 普通用户不能修改状态/回复（管理接口 403，my 接口无写方法）
    def test_11_user_cannot_modify_feedback_status(self):
        report = self.make_report(self.user_a, self.question)
        client_a = self.client_for(self.user_a)
        url = f"/api/question-reports/{report.pk}/"
        for payload in (
            {"status": "resolved"},
            {"admin_reply": "我自己回复"},
            {"internal_note": "x"},
        ):
            resp = client_a.patch(url, payload, format="json")
            self.assertEqual(resp.status_code, 403, (payload, resp.data))
        for method in ("patch", "put", "delete"):
            resp = getattr(client_a, method)(
                f"/api/my/question-reports/{report.pk}/",
                {"status": "resolved"},
                format="json",
            )
            self.assertIn(resp.status_code, (403, 404, 405), (method, resp.data))
        report.refresh_from_db()
        self.assertEqual(report.status, "new")
        self.assertEqual(report.admin_reply, "")
        self.assertEqual(report.internal_note, "")
        self.assertFalse(QuestionReportLog.objects.exists())

    # 12. 公开处理意见与历史对提交用户可见；不泄露内部备注/操作人账号
    def test_12_public_reply_and_history_for_owner(self):
        report = self.make_report(self.user_a, self.question)
        admin = self.client_for(self.admin)
        admin.patch(
            f"/api/question-reports/{report.pk}/",
            {"status": "processing", "admin_reply": "已受理", "internal_note": "内部-1"},
            format="json",
        )
        admin.patch(
            f"/api/question-reports/{report.pk}/",
            {"status": "resolved", "admin_reply": "已修正", "internal_note": "内部-2"},
            format="json",
        )
        detail = self.client_for(self.user_a).get(
            f"/api/my/question-reports/{report.pk}/"
        )
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data["admin_reply"], "已修正")
        self.assertEqual(detail.data["handled_by_name"], self.admin.username)
        self.assertIsNotNone(detail.data["handled_at"])
        logs = detail.data["logs"]
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0]["opinion"], "已受理")
        self.assertEqual(logs[1]["opinion"], "已修正")
        self.assertEqual(logs[1]["to_status_label"], "已解决")
        for log in logs:
            self.assertNotIn("internal_note", log)
            self.assertNotIn("operator_name", log)
        text = json.dumps(detail.data, ensure_ascii=False)
        self.assertNotIn("内部-1", text)
        self.assertNotIn("内部-2", text)

    # 13. 管理员详情：含完整题目快照（答案/解析/选项）、内部备注与含操作人的历史
    def test_13_admin_detail_exposes_snapshot_and_admin_logs(self):
        report = self.make_report(self.user_a, self.question)
        admin = self.client_for(self.admin)
        admin.patch(
            f"/api/question-reports/{report.pk}/",
            {"status": "processing", "admin_reply": "公开意见", "internal_note": "内部备注"},
            format="json",
        )
        detail = admin.get(f"/api/question-reports/{report.pk}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        snapshot = detail.data["question_snapshot"]
        self.assertEqual(snapshot["content"], self.question.content)
        self.assertEqual(snapshot["answer"], {"A": True})
        self.assertEqual(snapshot["explanation"], f"{PREFIX}解析")
        self.assertEqual(len(snapshot["options"]), 2)
        self.assertEqual(detail.data["internal_note"], "内部备注")
        self.assertEqual(detail.data["handled_by_name"], self.admin.username)
        logs = detail.data["logs"]
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["operator_name"], self.admin.username)
        self.assertEqual(logs[0]["internal_note"], "内部备注")
        self.assertEqual(logs[0]["from_status_label"], "待处理")
        self.assertEqual(logs[0]["to_status_label"], "处理中")

    # 14. 仅回复/仅备注/无变化：分别记录，重复相同内容不产生冗余历史
    def test_14_reply_note_only_and_idempotent_noop(self):
        report = self.make_report(self.user_a, self.question)
        admin = self.client_for(self.admin)
        url = f"/api/question-reports/{report.pk}/"
        reply_only = admin.patch(url, {"admin_reply": "补充公开回复"}, format="json")
        self.assertEqual(reply_only.status_code, 200, reply_only.data)
        report.refresh_from_db()
        self.assertEqual(report.status, "new")
        self.assertEqual(report.admin_reply, "补充公开回复")
        self.assertEqual(report.handled_by_id, self.admin.pk)
        log = report.logs.get()
        self.assertEqual(log.action, "reply")
        self.assertEqual((log.from_status, log.to_status), ("pending", "pending"))
        self.assertEqual(log.opinion, "补充公开回复")

        note_only = admin.patch(url, {"internal_note": "仅内部备注"}, format="json")
        self.assertEqual(note_only.status_code, 200)
        self.assertEqual(report.logs.count(), 2)
        self.assertEqual(report.logs.order_by("-id").first().action, "note")

        noop = admin.patch(url, {"admin_reply": "补充公开回复"}, format="json")
        self.assertEqual(noop.status_code, 200)
        empty = admin.patch(url, {}, format="json")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(report.logs.count(), 2)
        report.refresh_from_db()
        self.assertEqual(report.internal_note, "仅内部备注")
        self.assertEqual(report.admin_reply, "补充公开回复")

    # 15. 用户端分页与筛选（仅本人范围）
    def test_15_my_reports_pagination_and_filter(self):
        extra_questions = [self.make_question(f"{PREFIX}我的题{i}") for i in range(4)]
        reports = [self.make_report(self.user_a, self.question)]
        for index, question in enumerate(extra_questions):
            reports.append(
                self.make_report(
                    self.user_a,
                    question,
                    status="fixed" if index == 0 else "new",
                )
            )
        self.make_report(self.user_b, self.question2)
        client = self.client_for(self.user_a)
        page1 = client.get("/api/my/question-reports/?page=1&page_size=2")
        self.assertEqual(page1.status_code, 200, page1.data)
        self.assertEqual(page1.data["count"], 5)
        self.assertEqual(page1.data["total_pages"], 3)
        self.assertEqual(len(page1.data["results"]), 2)
        page3 = client.get("/api/my/question-reports/?page=3&page_size=2")
        self.assertEqual(len(page3.data["results"]), 1)
        filtered = client.get("/api/my/question-reports/?status=resolved")
        self.assertEqual(filtered.data["count"], 1)
        self.assertEqual(filtered.data["results"][0]["workflow_status"], "resolved")
        bad = client.get("/api/my/question-reports/?status=oops")
        self.assertEqual(bad.status_code, 400)
        bad_page = client.get("/api/my/question-reports/?page=abc")
        self.assertEqual(bad_page.status_code, 400)

    # 16. 不同管理员处理：每次记录实际操作人
    def test_16_history_records_actual_operator(self):
        report = self.make_report(self.user_a, self.question)
        self.client_for(self.admin).patch(
            f"/api/question-reports/{report.pk}/", {"status": "processing"}, format="json"
        )
        self.client_for(self.admin2).patch(
            f"/api/question-reports/{report.pk}/", {"status": "resolved"}, format="json"
        )
        logs = list(report.logs.order_by("created_at", "id"))
        self.assertEqual([log.operator_id for log in logs], [self.admin.pk, self.admin2.pk])
        report.refresh_from_db()
        self.assertEqual(report.handled_by_id, self.admin.pk)
        self.assertIsNotNone(report.handled_at)


class FeedbackMigrationTests(TransactionTestCase):
    """迁移 0013 → 0014 → 回滚 → 再升级：既有反馈数据与旧状态必须保留。"""

    def test_migration_0014_roundtrip_keeps_legacy_reports(self):
        subject = Subject.objects.create(name=f"{PREFIX}迁移学科")
        question = Question.objects.create(
            subject=subject,
            content=f"{PREFIX}迁移题",
            question_type=Question.SINGLE,
            answer={"A": True},
            status="published",
            review_status="approved",
        )
        user = User.objects.create_user(
            username=f"{PREFIX}miguser", password="test-pass-6942"
        )
        new_report = QuestionReport.objects.create(
            question=question, user=user, reason_type="stem", status="new"
        )
        question2 = Question.objects.create(
            subject=subject,
            content=f"{PREFIX}迁移题2",
            question_type=Question.SINGLE,
            answer={"B": True},
            status="published",
            review_status="approved",
        )
        old_fixed = QuestionReport.objects.create(
            question=question2,
            user=user,
            reason_type="answer",
            status="fixed",
            admin_reply="旧修复说明",
            internal_note="旧内部备注",
        )
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([("questions", "0013_wrong_question_retest")])
            executor.loader.build_graph()
            executor.migrate([("questions", "0014_feedback_management_and_paper_rules")])
        finally:
            executor.loader.build_graph()
            executor.migrate(executor.loader.graph.leaf_nodes("questions"))

        new_after = QuestionReport.objects.get(pk=new_report.pk)
        self.assertEqual(new_after.status, "new")
        self.assertEqual(new_after.admin_reply, "")
        self.assertEqual(new_after.internal_note, "")
        self.assertEqual(new_after.question_snapshot, {})
        self.assertIsNone(new_after.updated_at)

        # 回滚到 0013 会删除 6.9.42 新增列，再升级按默认值重建；
        # 既有字段（状态/类型/题目/用户等）必须原样保留，旧状态 fixed/ignored 不丢。
        fixed_after = QuestionReport.objects.get(pk=old_fixed.pk)
        self.assertEqual(fixed_after.status, "fixed")
        self.assertEqual(fixed_after.reason_type, "answer")
        self.assertEqual(fixed_after.question_id, question2.pk)
        self.assertEqual(fixed_after.user_id, user.pk)
        self.assertEqual(fixed_after.admin_reply, "")
        self.assertEqual(fixed_after.internal_note, "")
        self.assertEqual(fixed_after.question_snapshot, {})
        self.assertEqual(QuestionReportLog.objects.count(), 0)
        # 迁移后的库仍可正常写新字段
        fixed_after.question_snapshot = {"content": question.content}
        fixed_after.save()
        fixed_after.refresh_from_db()
        self.assertEqual(fixed_after.question_snapshot["content"], question.content)
