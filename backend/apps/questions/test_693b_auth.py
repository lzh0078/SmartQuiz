"""6.9.3-B 专项测试：正式登录认证、管理权限矩阵、答案安全回归。

全部使用 Django 测试数据库（manage.py test 自动创建/销毁），不碰正式数据库。
测试账号只存在于隔离测试库，密码写入本文件仅用于测试，不属于任何真实账号。
"""

from datetime import date, timedelta
from unittest.mock import patch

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
    build_question_snapshot,
)

User = get_user_model()
PREFIX = "__TEST_693B_"
FIXED_DATE = date(2026, 8, 21)
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"
TEST_PASSWORD = "TestOnly_693b_pw!"


def make_client(enforce_csrf=False):
    return APIClient(enforce_csrf_checks=enforce_csrf)


def fetch_csrf(client):
    """GET csrf 初始化接口，返回 csrftoken Cookie 值。"""
    resp = client.get("/api/auth/csrf/")
    assert resp.status_code == 200, resp.data
    return client.cookies["csrftoken"].value


class AuthFlowTests(TestCase):
    """B阶段：CSRF 初始化、登录、me、退出、CSRF 强制、inactive 拦截。"""

    def setUp(self):
        self.admin = User.objects.create_user(
            username=f"{PREFIX}admin", password=TEST_PASSWORD,
            is_staff=True, is_superuser=True,
        )
        self.normal = User.objects.create_user(
            username=f"{PREFIX}normal", password=TEST_PASSWORD, is_staff=False,
        )
        self.inactive = User.objects.create_user(
            username=f"{PREFIX}inactive", password=TEST_PASSWORD, is_staff=False,
        )
        self.inactive.is_active = False
        self.inactive.save(update_fields=["is_active"])

    def test_01_csrf_init_returns_200_and_cookie(self):
        c = make_client(enforce_csrf=True)
        resp = c.get("/api/auth/csrf/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data.get("code"), "CSRF_READY")
        self.assertIn("csrftoken", c.cookies)
        # 不返回敏感字段
        for key in ("sessionid", "password", "csrf_token", "secret"):
            self.assertNotIn(key, str(resp.data).lower())

    def test_02_login_success_returns_safe_fields(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        resp = c.post(
            "/api/auth/login/",
            {"username": self.normal.username, "password": TEST_PASSWORD},
            format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        user = resp.data["user"]
        self.assertEqual(user["username"], self.normal.username)
        self.assertFalse(user["is_staff"])
        for key in ("password", "password_hash", "sessionid", "csrf_token"):
            self.assertNotIn(key, user)
        self.assertIn("sessionid", c.cookies)  # Session 已建立

    def test_03_wrong_password_fails(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        resp = c.post(
            "/api/auth/login/",
            {"username": self.normal.username, "password": "wrong-pass"},
            format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "INVALID_CREDENTIALS")

    def test_04_nonexistent_user_fails_same_message(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        resp = c.post(
            "/api/auth/login/",
            {"username": f"{PREFIX}no_such_user", "password": TEST_PASSWORD},
            format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "INVALID_CREDENTIALS")
        self.assertEqual(resp.data["detail"], "用户名或密码错误")

    def test_05_inactive_user_cannot_login(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        resp = c.post(
            "/api/auth/login/",
            {"username": self.inactive.username, "password": TEST_PASSWORD},
            format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "INVALID_CREDENTIALS")

    def test_06_me_after_login(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        c.post("/api/auth/login/",
               {"username": self.admin.username, "password": TEST_PASSWORD},
               format="json", HTTP_X_CSRFTOKEN=token)
        resp = c.get("/api/auth/me/")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data["user"]["is_staff"])
        self.assertTrue(resp.data["user"]["is_superuser"])

    def test_07_me_without_login_is_401(self):
        c = make_client()
        resp = c.get("/api/auth/me/")
        self.assertEqual(resp.status_code, 401)

    def test_08_logout_and_session_invalidated(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        c.post("/api/auth/login/",
               {"username": self.normal.username, "password": TEST_PASSWORD},
               format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(c.get("/api/auth/me/").status_code, 200)
        token2 = fetch_csrf(c)
        resp = c.post("/api/auth/logout/", {}, format="json", HTTP_X_CSRFTOKEN=token2)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["code"], "LOGOUT_OK")
        self.assertEqual(c.get("/api/auth/me/").status_code, 401)

    def test_09_login_without_csrf_rejected(self):
        c = make_client(enforce_csrf=True)
        resp = c.post(
            "/api/auth/login/",
            {"username": self.normal.username, "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)

    def test_10_logout_without_csrf_rejected(self):
        c = make_client(enforce_csrf=True)
        c.force_login(self.normal, backend=AUTH_BACKEND)
        resp = c.post("/api/auth/logout/", {}, format="json")
        self.assertEqual(resp.status_code, 403)
        # 会话仍然有效
        self.assertEqual(c.get("/api/auth/me/").status_code, 200)

    def test_11_login_cannot_escalate_staff_via_params(self):
        c = make_client(enforce_csrf=True)
        token = fetch_csrf(c)
        resp = c.post(
            "/api/auth/login/",
            {"username": self.normal.username, "password": TEST_PASSWORD,
             "is_staff": True, "is_superuser": True, "user_id": self.admin.pk},
            format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data["user"]["is_staff"])
        self.assertFalse(resp.data["user"]["is_superuser"])
        self.assertEqual(resp.data["user"]["id"], self.normal.pk)


class ManagementPermissionTests(TestCase):
    """C阶段：匿名/普通/管理员 对学科、知识点、题库、审核、生成的写权限。"""

    def setUp(self):
        self.client = make_client()
        self.subject = Subject.objects.create(name=f"{PREFIX}学科")
        self.question = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}题",
            question_type=Question.SINGLE, answer={"A": True},
            difficulty=1, status="published", review_status="needs_review",
        )
        self.admin = User.objects.create_user(
            username=f"{PREFIX}admin2", password=TEST_PASSWORD,
            is_staff=True, is_superuser=True,
        )
        self.normal = User.objects.create_user(
            username=f"{PREFIX}normal2", password=TEST_PASSWORD, is_staff=False,
        )

    def _as(self, user):
        c = make_client()
        if user:
            c.force_login(user, backend=AUTH_BACKEND)
        return c

    def test_subject_write(self):
        # 匿名 403
        self.assertEqual(self._as(None).post("/api/subjects/", {"name": f"{PREFIX}s_anon"}).status_code, 403)
        # 普通用户 403
        self.assertEqual(self._as(self.normal).post("/api/subjects/", {"name": f"{PREFIX}s_norm"}).status_code, 403)
        self.assertEqual(self._as(self.normal).patch(f"/api/subjects/{self.subject.pk}/", {"description": "x"}).status_code, 403)
        self.assertEqual(self._as(self.normal).delete(f"/api/subjects/{self.subject.pk}/").status_code, 403)
        # 管理员通过
        r = self._as(self.admin).post("/api/subjects/", {"name": f"{PREFIX}s_admin"})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self._as(self.admin).patch(f"/api/subjects/{self.subject.pk}/", {"description": "ok"}).status_code, 200)

    def test_knowledge_point_write(self):
        self.assertEqual(self._as(None).post("/api/knowledge-points/", {"subject": self.subject.pk, "name": f"{PREFIX}k_anon"}).status_code, 403)
        self.assertEqual(self._as(self.normal).post("/api/knowledge-points/", {"subject": self.subject.pk, "name": f"{PREFIX}k_norm"}).status_code, 403)
        r = self._as(self.admin).post("/api/knowledge-points/", {"subject": self.subject.pk, "name": f"{PREFIX}k_admin"})
        self.assertEqual(r.status_code, 201, r.data)

    def test_question_write(self):
        payload = {
            "subject": self.subject.pk, "content": f"{PREFIX}new_q",
            "question_type": Question.SINGLE, "answer": {"A": True}, "difficulty": 1,
        }
        self.assertEqual(self._as(None).post("/api/questions/", payload, format="json").status_code, 403)
        self.assertEqual(self._as(self.normal).post("/api/questions/", payload, format="json").status_code, 403)
        self.assertEqual(self._as(self.normal).patch(f"/api/questions/{self.question.pk}/", {"difficulty": 3}, format="json").status_code, 403)
        self.assertEqual(self._as(self.normal).delete(f"/api/questions/{self.question.pk}/").status_code, 403)
        r = self._as(self.admin).post("/api/questions/", payload, format="json")
        self.assertEqual(r.status_code, 201, r.data)

    def test_review_endpoint(self):
        self.assertEqual(self._as(None).post(f"/api/questions/{self.question.pk}/review/", {"review_status": "approved"}, format="json").status_code, 403)
        self.assertEqual(self._as(self.normal).post(f"/api/questions/{self.question.pk}/review/", {"review_status": "approved"}, format="json").status_code, 403)
        r = self._as(self.admin).post(f"/api/questions/{self.question.pk}/review/", {"review_status": "approved"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.question.refresh_from_db()
        self.assertEqual(self.question.review_status, "approved")

    def test_generate_endpoint(self):
        self.assertEqual(self._as(None).post("/api/papers/generate/", {}, format="json").status_code, 403)
        self.assertEqual(self._as(self.normal).post("/api/papers/generate/", {}, format="json").status_code, 403)
        # 管理员不是 403 即说明权限放行（可能因题库不足返回 409）
        r = self._as(self.admin).post("/api/papers/generate/", {}, format="json")
        self.assertNotEqual(r.status_code, 403)

    def test_normal_user_read_no_answer_leak(self):
        c = self._as(self.normal)
        for url in ("/api/questions/", f"/api/questions/{self.question.pk}/"):
            resp = c.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn("answer", str(resp.data).lower())
            self.assertNotIn("explanation", str(resp.data).lower())


class AnswerSafetyRegressionTests(TestCase):
    """F3：答案锁边界、staff 不豁免、跨用户隔离、幂等、题库脱敏。"""

    def setUp(self):
        self.subject = Subject.objects.create(name=f"{PREFIX}答题学科")
        self.q1 = Question.objects.create(
            subject=self.subject, content=f"{PREFIX}单选",
            question_type=Question.SINGLE, answer={"A": True},
            explanation="SECRET_EXPLAIN", difficulty=1,
            status="published", review_status="approved",
        )
        self.paper = DailyPaper.objects.create(
            paper_date=FIXED_DATE, question_count=1, status=DailyPaper.STATUS_READY,
        )
        self.generated = timezone.now().replace(microsecond=0) - timedelta(minutes=30)
        self.unlock_at = self.generated + timedelta(minutes=30)
        DailyPaper.objects.filter(pk=self.paper.pk).update(
            generated_at=self.generated, answer_unlock_at=self.unlock_at,
        )
        self.paper.refresh_from_db()
        PaperQuestion.objects.create(
            paper=self.paper, question=self.q1, order=1, difficulty=1,
            snapshot=build_question_snapshot(self.q1),
        )
        self.normal = User.objects.create_user(username=f"{PREFIX}ans_u", password=TEST_PASSWORD, is_staff=False)
        self.other = User.objects.create_user(username=f"{PREFIX}ans_other", password=TEST_PASSWORD, is_staff=False)
        self.staff = User.objects.create_user(username=f"{PREFIX}ans_staff", password=TEST_PASSWORD, is_staff=True)
        self.anchor = self.unlock_at  # 30:00 时点

    def _as(self, user):
        c = make_client()
        c.force_login(user, backend=AUTH_BACKEND)
        return c

    def _has_exact_key(self, obj, target):
        if isinstance(obj, dict):
            return target in obj or any(self._has_exact_key(v, target) for v in obj.values())
        if isinstance(obj, (list, tuple)):
            return any(self._has_exact_key(v, target) for v in obj)
        return False

    def test_2959_locked_3000_3001_unlocked(self):
        c = self._as(self.normal)
        with patch("apps.questions.views.timezone.now", return_value=self.anchor - timedelta(seconds=1)):
            r = c.get(f"/api/papers/{self.paper.pk}/answers/")
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.data["code"], "ANSWER_LOCKED")
            # 锁定响应不得出现携带标准答案/解析的字段（精确键匹配）
            self.assertFalse(self._has_exact_key(r.data, "items"))
            self.assertFalse(self._has_exact_key(r.data, "explanation"))
        for at in (self.anchor, self.anchor + timedelta(seconds=1)):
            with patch("apps.questions.views.timezone.now", return_value=at):
                r = c.get(f"/api/papers/{self.paper.pk}/answers/")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.data["code"], "ANSWER_UNLOCKED")

    def test_staff_cannot_bypass_lock(self):
        c = self._as(self.staff)
        with patch("apps.questions.views.timezone.now", return_value=self.anchor - timedelta(seconds=1)):
            r = c.get(f"/api/papers/{self.paper.pk}/answers/")
            self.assertEqual(r.status_code, 409)

    def test_submit_idempotent_and_bound_to_user(self):
        c = self._as(self.normal)
        payload = {"answers": [{"question_id": self.q1.pk, "answer": {"A": True}}]}
        r1 = c.post(f"/api/papers/{self.paper.pk}/submit/", payload, format="json")
        self.assertEqual(r1.status_code, 200)
        r2 = c.post(f"/api/papers/{self.paper.pk}/submit/", payload, format="json")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(AnswerRecord.objects.filter(paper=self.paper, user=self.normal).count(), 1)
        rec = AnswerRecord.objects.get(paper=self.paper, user=self.normal)
        self.assertTrue(rec.is_correct)

    def test_cross_user_grade_isolation(self):
        self._as(self.normal).post(
            f"/api/papers/{self.paper.pk}/submit/",
            {"answers": [{"question_id": self.q1.pk, "answer": {"A": True}}]},
            format="json",
        )
        # other 用户解锁后看不到 normal 的判分
        c = self._as(self.other)
        with patch("apps.questions.views.timezone.now", return_value=self.anchor):
            r = c.get(f"/api/papers/{self.paper.pk}/answers/")
        self.assertEqual(r.status_code, 200)
        item = r.data["items"][0]
        self.assertFalse(item["submitted"])
        self.assertIsNone(item["is_correct"])

    def test_submit_foreign_question_rejected(self):
        other_subject = Subject.objects.create(name=f"{PREFIX}他科")
        foreign = Question.objects.create(
            subject=other_subject, content=f"{PREFIX}外籍题",
            question_type=Question.SINGLE, answer={"A": True}, difficulty=1,
            status="published", review_status="approved",
        )
        c = self._as(self.normal)
        r = c.post(
            f"/api/papers/{self.paper.pk}/submit/",
            {"answers": [{"question_id": foreign.pk, "answer": {"A": True}}]},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["saved"], 0)
        self.assertTrue(any(x.get("detail") == "题目不属于该试卷" for x in r.data["rejected"]))
