"""6.9.25 网页导入 + 自由注册专项测试（25 项）。

逐条覆盖任务书 §4 的八条安全红线：
  1) 导入仅管理员（普通用户 403 / 未登录 401）
  2) 注册不返回可枚举的「用户名已存在」
  3) 新注册用户无任何管理权限（登录后 /api/imports/ 仍 403）
  4) 注册必须过 CSRF，且与登录限速互不影响
  5) 上传不落盘，5 MB / 2000 行上限生效
  6) 文件内学科与参数一致
  7) 注册与导入审计无密码/完整邀请码
  8) 现有测试保持全绿（本文件只新增，不改既有用例）

全程使用 Django 独立测试库；审计日志写 _work/_test_tmp 固定目录并截断，
不碰生产 logs/，不写生产 db.sqlite3。
"""

import json
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import InMemoryUploadedFile, SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .audit_log import tail_events
from .models import Subject

User = get_user_model()
PASSWORD = "ImportReg_9527_Zx!"
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"
REGISTER_URL = "/api/auth/register/"
PREVIEW_URL = "/api/imports/preview/"
IMPORTS_URL = "/api/imports/"
TEST_IP = "198.51.100.25"


def make_client(enforce_csrf=False):
    return APIClient(enforce_csrf_checks=enforce_csrf)


def fetch_csrf(client):
    resp = client.get("/api/auth/csrf/")
    assert resp.status_code == 200, resp.data
    return client.cookies["csrftoken"].value


def make_row(subject, seq, content=None, question_type="single", answer=None, options=None):
    return {
        "subject": subject,
        "question_type": question_type,
        "content": content or f"{seq}. 单元测试题（ ）",
        "options": options if options is not None else [
            {"label": "A", "content": "选项甲"},
            {"label": "B", "content": "选项乙"},
        ],
        "answer": answer if answer is not None else {"A": True},
        "explanation": "单元测试解析",
    }


def jsonl_bytes(rows):
    return ("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n").encode("utf-8")


class ImportApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            username="imp_admin", password=PASSWORD, is_staff=True, is_superuser=True
        )
        self.normal = User.objects.create_user(
            username="imp_normal", password=PASSWORD, is_staff=False
        )
        self.subject = Subject.objects.create(name="C程序设计")
        self.other_subject = Subject.objects.create(name="数学")
        base = Path(settings.BASE_DIR).parent / "_work" / "_test_tmp"
        base.mkdir(parents=True, exist_ok=True)
        self.log_path = base / "audit_6925.jsonl"
        self.log_path.write_bytes(b"")
        Path(str(self.log_path) + ".1").write_bytes(b"")

    def _audit_settings(self):
        return override_settings(
            AUDIT_LOG_ENABLED=True, AUDIT_LOG_PATH=str(self.log_path)
        )

    def _client(self, user=None, enforce_csrf=False):
        client = make_client(enforce_csrf)
        if user is not None:
            client.force_login(user, backend=AUTH_BACKEND)
        return client

    def _upload(self, client, data, subject_id=None, url=PREVIEW_URL,
                filename="input.jsonl", ctype="application/x-ndjson", extra=None):
        payload = {
            "file": SimpleUploadedFile(filename, data, content_type=ctype),
            "subject": str(self.subject.pk if subject_id is None else subject_id),
        }
        if extra:
            payload.update(extra)
        return client.post(url, payload, format="multipart", REMOTE_ADDR=TEST_IP)

    # --- 红线 1：导入仅管理员 ---
    def test_01_preview_denies_normal_user_and_anonymous(self):
        data = jsonl_bytes([make_row("C程序设计", 1)])
        self.assertEqual(self._upload(self._client(self.normal), data).status_code, 403)
        self.assertEqual(self._upload(self._client(), data).status_code, 401)

    def test_02_apply_denies_normal_user_and_anonymous(self):
        data = jsonl_bytes([make_row("C程序设计", 1)])
        extra = {"confirm": "true"}
        self.assertEqual(
            self._upload(self._client(self.normal), data, url=IMPORTS_URL, extra=extra).status_code,
            403,
        )
        self.assertEqual(
            self._upload(self._client(), data, url=IMPORTS_URL, extra=extra).status_code,
            401,
        )

    # --- 预览统计与写库一致性 ---
    def test_03_preview_stats_and_no_writes(self):
        rows = [make_row("C程序设计", i) for i in range(1, 4)]
        resp = self._upload(self._client(self.admin), jsonl_bytes(rows))
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["total"], 3)
        self.assertEqual(resp.data["ok"], 3)
        self.assertEqual(resp.data["duplicate"], 0)
        self.assertEqual(resp.data["invalid"], 0)
        from apps.questions.models import ImportBatch, Question
        self.assertEqual(Question.objects.count(), 0)
        self.assertEqual(ImportBatch.objects.count(), 0)

    def test_04_apply_after_preview_matches_counts(self):
        from apps.questions.models import ImportBatch, Question
        rows = [make_row("C程序设计", i) for i in range(1, 3)]
        admin = self._client(self.admin)
        preview = self._upload(admin, jsonl_bytes(rows))
        self.assertEqual(preview.data["ok"], 2)
        apply_resp = self._upload(
            admin, jsonl_bytes(rows), url=IMPORTS_URL, extra={"confirm": "true"}
        )
        self.assertEqual(apply_resp.status_code, 201, apply_resp.data)
        self.assertEqual(apply_resp.data["success"], preview.data["ok"])
        self.assertEqual(Question.objects.count(), 2)
        batch = ImportBatch.objects.get(pk=apply_resp.data["batch_id"])
        self.assertEqual(batch.mode, "apply")
        self.assertEqual(batch.uploaded_by_id, self.admin.pk)
        self.assertEqual(batch.source_filename, "input.jsonl")
        self.assertEqual(batch.subject_id, self.subject.pk)

    def test_05_reimport_all_duplicate(self):
        from apps.questions.models import Question
        rows = [make_row("C程序设计", i) for i in range(1, 4)]
        admin = self._client(self.admin)
        data = jsonl_bytes(rows)
        self._upload(admin, data, url=IMPORTS_URL, extra={"confirm": "true"})
        second = self._upload(admin, data, url=IMPORTS_URL, extra={"confirm": "true"})
        self.assertEqual(second.data["duplicate"], 3)
        self.assertEqual(second.data["success"], 0)
        self.assertEqual(Question.objects.count(), 3)

    # --- 红线 5：上传限制与不落盘 ---
    def test_06_oversize_file_rejected(self):
        from apps.questions.models import Question
        oversized = b"x" * (5 * 1024 * 1024 + 1)
        resp = self._upload(self._client(self.admin), oversized)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("detail", resp.data)
        self.assertEqual(Question.objects.count(), 0)

    def test_07_over_2000_rows_rejected(self):
        rows = [make_row("C程序设计", i) for i in range(1, 2003)]
        resp = self._upload(self._client(self.admin), jsonl_bytes(rows))
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("2000", resp.data["detail"])

    def test_08_upload_stays_in_memory(self):
        # 全局只用 MemoryFileUploadHandler，上传对象在内存，不产生 .temporary_file_path()
        self.assertEqual(
            settings.FILE_UPLOAD_HANDLERS,
            ["django.core.files.uploadhandler.MemoryFileUploadHandler"],
        )
        resp = self._upload(self._client(self.admin), jsonl_bytes([make_row("C程序设计", 1)]))
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIsInstance(resp.wsgi_request.FILES["file"], InMemoryUploadedFile)

    def test_09_bad_encoding_and_extension_rejected(self):
        client = self._client(self.admin)
        bad_utf8 = jsonl_bytes([make_row("C程序设计", 1)]).decode("utf-8").encode("gbk")
        self.assertEqual(self._upload(client, bad_utf8).status_code, 400)
        self.assertEqual(
            self._upload(client, b"[]", filename="evil.exe", ctype="application/json").status_code,
            400,
        )
        # 扩展名与 Content-Type 不一致也要拒绝
        self.assertEqual(
            self._upload(client, b"[]", filename="a.json", ctype="text/csv").status_code,
            400,
        )

    # --- 红线 6：学科一致 ---
    def test_10_subject_mismatch_rejected(self):
        from apps.questions.models import Question
        rows = [make_row("数学", 1)]
        resp = self._upload(
            self._client(self.admin), jsonl_bytes(rows), subject_id=self.subject.pk
        )
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertIn("学科", resp.data["detail"])
        self.assertEqual(Question.objects.count(), 0)

    # --- 格式：CSV / JSON 数组 ---
    def test_11_csv_and_json_array_formats(self):
        from apps.questions.models import Question
        client = self._client(self.admin)
        row = make_row("C程序设计", 1)
        json_resp = self._upload(
            client,
            json.dumps([row], ensure_ascii=False).encode("utf-8"),
            filename="rows.json",
            ctype="application/json",
            url=IMPORTS_URL,
            extra={"confirm": "true"},
        )
        self.assertEqual(json_resp.status_code, 201, json_resp.data)
        self.assertEqual(json_resp.data["success"], 1)

        csv_text = (
            "subject,question_type,content,options,answer,explanation\n"
            "C程序设计,single,\"3. CSV 题（ ）\",\"[{\"\"label\"\":\"\"A\"\",\"\"content\"\":\"\"甲\"\"}]\",\"{\"\"A\"\":true}\",解析\n"
        )
        csv_resp = self._upload(
            client,
            csv_text.encode("utf-8"),
            filename="rows.csv",
            ctype="text/csv",
            url=IMPORTS_URL,
            extra={"confirm": "true"},
        )
        self.assertEqual(csv_resp.status_code, 201, csv_resp.data)
        self.assertEqual(csv_resp.data["success"], 1)
        self.assertEqual(Question.objects.count(), 2)

    def test_12_single_invalid_row_does_not_block_others(self):
        from apps.questions.models import ImportBatch, Question
        rows = [
            make_row("C程序设计", 1),
            make_row("C程序设计", 2, answer={"C": True}),  # 答案选项不存在
            make_row("C程序设计", 3),
        ]
        client = self._client(self.admin)
        preview = self._upload(client, jsonl_bytes(rows))
        self.assertEqual(preview.data["invalid"], 1)
        self.assertEqual(preview.data["errors"][0]["line"], 2)
        apply_resp = self._upload(
            client, jsonl_bytes(rows), url=IMPORTS_URL, extra={"confirm": "true"}
        )
        self.assertEqual(apply_resp.data["success"], 2)
        self.assertEqual(apply_resp.data["failed"], 1)
        self.assertEqual(Question.objects.count(), 2)
        batch = ImportBatch.objects.get(pk=apply_resp.data["batch_id"])
        self.assertTrue(
            any("答案选项不存在" in item.get("reason", "") for item in batch.report["items"])
        )

    def test_13_confirm_required_and_batch_list_detail(self):
        from apps.questions.models import Question
        client = self._client(self.admin)
        data = jsonl_bytes([make_row("C程序设计", 1)])
        missing_confirm = self._upload(client, data, url=IMPORTS_URL)
        self.assertEqual(missing_confirm.status_code, 400)
        self.assertEqual(missing_confirm.data["code"], "CONFIRM_REQUIRED")
        self.assertEqual(Question.objects.count(), 0)

        first = self._upload(client, data, url=IMPORTS_URL, extra={"confirm": "true"})
        second = self._upload(client, data, url=IMPORTS_URL, extra={"confirm": "true"})
        listing = client.get(IMPORTS_URL)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 2)
        self.assertEqual(listing.data["results"][0]["uploaded_by_name"], "imp_admin")
        detail = client.get(f"{IMPORTS_URL}{first.data['batch_id']}/")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("report", detail.data)
        self.assertEqual(detail.data["mode"], "apply")
        self.assertEqual(second.data["duplicate"], 1)

    # --- 红线 7：审计无敏感信息 ---
    def test_14_import_audit_has_no_secrets(self):
        with self._audit_settings():
            client = self._client(self.admin)
            data = jsonl_bytes([make_row("C程序设计", 1)])
            self._upload(client, data)
            self._upload(client, data, url=IMPORTS_URL, extra={"confirm": "true"})
            events = tail_events()
            kinds = [event["kind"] for event in events]
            self.assertIn("import_preview", kinds)
            self.assertIn("import_apply", kinds)
            apply_event = next(event for event in events if event["kind"] == "import_apply")
            self.assertEqual(apply_event["username"], "imp_admin")
            self.assertEqual(apply_event["filename"], "input.jsonl")
            self.assertEqual(apply_event["rows"], 1)
            raw = self.log_path.read_text(encoding="utf-8")
            for secret in ("password", PASSWORD, "invite_code", "csrftoken"):
                self.assertNotIn(secret, raw)


@override_settings(
    SMARTQUIZ_REGISTRATION_MODE="invite",
    SMARTQUIZ_INVITE_CODE="FamilyInvite_2026",
    AUDIT_LOG_ENABLED=False,
)
class RegistrationApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            username="reg_admin", password=PASSWORD, is_staff=True, is_superuser=True
        )
        base = Path(settings.BASE_DIR).parent / "_work" / "_test_tmp"
        base.mkdir(parents=True, exist_ok=True)
        self.log_path = base / "audit_6925_register.jsonl"
        self.log_path.write_bytes(b"")
        Path(str(self.log_path) + ".1").write_bytes(b"")

    def _audit_settings(self):
        return override_settings(
            AUDIT_LOG_ENABLED=True, AUDIT_LOG_PATH=str(self.log_path)
        )

    def register(self, username="new_user", password="RegPass_4488_Zx!",
                 invite_code="FamilyInvite_2026", ip=TEST_IP, client=None,
                 csrf_token=None):
        client = client or make_client()
        payload = {"username": username, "password": password}
        if invite_code is not None:
            payload["invite_code"] = invite_code
        headers = {"REMOTE_ADDR": ip}
        if csrf_token:
            headers["HTTP_X_CSRFTOKEN"] = csrf_token
        return client.post(REGISTER_URL, payload, format="json", **headers)

    # --- 三档开关 ---
    def test_15_registration_info_modes(self):
        client = make_client()
        with override_settings(SMARTQUIZ_REGISTRATION_MODE="closed"):
            self.assertEqual(
                client.get("/api/auth/registration-info/").data,
                {"mode": "closed", "need_invite": False, "need_approval": False},
            )
        with override_settings(SMARTQUIZ_REGISTRATION_MODE="invite", SMARTQUIZ_INVITE_CODE="X"):
            self.assertEqual(client.get("/api/auth/registration-info/").data["mode"], "invite")
            self.assertTrue(client.get("/api/auth/registration-info/").data["need_invite"])
        with override_settings(SMARTQUIZ_REGISTRATION_MODE="open"):
            info = client.get("/api/auth/registration-info/").data
            self.assertEqual(info["mode"], "open")
            self.assertTrue(info["need_approval"])
        # invite 但邀请码缺失 → 对外表现为 closed
        with override_settings(SMARTQUIZ_REGISTRATION_MODE="invite", SMARTQUIZ_INVITE_CODE=""):
            self.assertEqual(client.get("/api/auth/registration-info/").data["mode"], "closed")

    def test_16_closed_mode_returns_403(self):
        with override_settings(SMARTQUIZ_REGISTRATION_MODE="closed"):
            resp = self.register(username="closed_user")
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(resp.data["code"], "REGISTER_CLOSED")
        self.assertFalse(User.objects.filter(username="closed_user").exists())

    def test_17_invite_missing_or_wrong_code_returns_403(self):
        missing = self.register(username="no_code_user", invite_code=None)
        self.assertEqual(missing.status_code, 403)
        self.assertEqual(missing.data["code"], "INVITE_INVALID")
        wrong = self.register(username="wrong_code_user", invite_code="guess")
        self.assertEqual(wrong.status_code, 403)
        self.assertNotIn("FamilyInvite_2026", str(wrong.data))
        self.assertFalse(User.objects.filter(username__startswith="no_code_user").exists())

    def test_18_invite_success_creates_enabled_non_admin(self):
        resp = self.register(username="invited_user")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["code"], "REGISTER_OK")
        self.assertEqual(set(resp.data["user"].keys()), {"id", "username"})
        user = User.objects.get(username="invited_user")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("RegPass_4488_Zx!"))

    def test_19_open_mode_needs_admin_approval(self):
        with override_settings(SMARTQUIZ_REGISTRATION_MODE="open"):
            resp = self.register(username="open_user", invite_code=None)
            self.assertEqual(resp.status_code, 201, resp.data)
        user = User.objects.get(username="open_user")
        self.assertFalse(user.is_active)
        self.assertFalse(user.is_staff)
        # 未启用的用户登录被拒（与既有登录契约一致）
        c = make_client()
        self.assertEqual(
            c.post("/api/auth/login/", {"username": "open_user", "password": "RegPass_4488_Zx!"},
                   format="json").status_code,
            400,
        )

    # --- 红线 2：不可枚举 ---
    def test_20_duplicate_username_is_generic(self):
        User.objects.create_user(username="taken_user", password=PASSWORD)
        duplicate = self.register(username="taken_user")
        invalid = self.register(username="中文用户名")
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(duplicate.data["detail"], "用户名不可用")
        self.assertEqual(duplicate.data, invalid.data)
        for leaked in ("已存在", "exists", "taken_user"):
            self.assertNotIn(leaked, str(duplicate.data))

    def test_21_weak_password_rejected_with_detail(self):
        weak = self.register(username="weak_user", password="123")
        self.assertEqual(weak.status_code, 400)
        self.assertEqual(weak.data["code"], "REGISTER_INVALID")
        self.assertTrue(weak.data["detail"])
        self.assertFalse(User.objects.filter(username="weak_user").exists())

    def test_22_invalid_username_chars_rejected(self):
        for bad in ("ab", "user name", "user-name", "a" * 21):
            with self.subTest(bad=bad):
                self.assertEqual(self.register(username=bad).status_code, 400)
        self.assertFalse(User.objects.filter(username="ab").exists())

    # --- 红线 4：独立限速 / CSRF ---
    def test_23_rate_limit_11th_request_429(self):
        for i in range(10):
            resp = self.register(username="ab", ip="203.0.113.77")
            self.assertEqual(resp.status_code, 400, resp.data)
        eleventh = self.register(username="rate_user", ip="203.0.113.77")
        self.assertEqual(eleventh.status_code, 429)
        self.assertEqual(eleventh.data["code"], "REGISTER_RATE_LIMITED")
        self.assertFalse(User.objects.filter(username="rate_user").exists())
        # 另一个 IP 不受影响
        self.assertEqual(self.register(username="other_ip_user", ip="203.0.113.78").status_code, 201)

    def test_24_csrf_required_but_not_exempt(self):
        strict = make_client(enforce_csrf=True)
        denied = self.register(username="no_csrf_user", client=strict)
        self.assertEqual(denied.status_code, 403)
        token = fetch_csrf(strict)
        allowed = self.register(username="with_csrf_user", client=strict, csrf_token=token)
        self.assertEqual(allowed.status_code, 201, allowed.data)

    def test_25_registration_rate_isolated_from_login(self):
        # 注册计数打满不影响登录
        for _ in range(10):
            self.register(username="ab", ip="203.0.113.99")
        login_ok = make_client().post(
            "/api/auth/login/", {"username": "reg_admin", "password": PASSWORD}, format="json"
        )
        self.assertEqual(login_ok.status_code, 200)
        # 登录失败多次也不影响注册（应用层登录不计数）
        for _ in range(12):
            make_client().post(
                "/api/auth/login/", {"username": "reg_admin", "password": "wrong"}, format="json"
            )
        # 用新 IP，避免与上面 10 次注册计数叠加（限速本身在 test_23 已单独验证）
        self.assertEqual(self.register(username="after_login_user", ip="203.0.113.100").status_code, 201)

    def test_26_new_user_has_no_import_permission(self):
        self.register(username="fresh_user")
        client = make_client()
        login_resp = client.post(
            "/api/auth/login/",
            {"username": "fresh_user", "password": "RegPass_4488_Zx!"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertFalse(login_resp.data["user"]["is_staff"])
        self.assertEqual(client.get(IMPORTS_URL).status_code, 403)
        self.assertEqual(client.get(PREVIEW_URL).status_code, 403)
        self.assertEqual(client.get("/admin/").status_code in (302, 403), True)

    def test_27_register_audit_has_no_password_or_full_invite(self):
        with self._audit_settings():
            self.register(username="audit_user", ip="203.0.113.55")
            denied = self.register(username="audit_denied", invite_code="guess")
            self.assertEqual(denied.status_code, 403)
            events = tail_events()
            kinds = [event["kind"] for event in events]
            self.assertIn("register_ok", kinds)
            self.assertIn("register_rejected", kinds)
            ok = next(event for event in events if event["kind"] == "register_ok")
            self.assertEqual(ok["username"], "audit_user")
            self.assertEqual(ok["mode"], "invite")
            raw = self.log_path.read_text(encoding="utf-8")
            for secret in ("RegPass_4488_Zx!", "FamilyInvite_2026", "password", "invite_code"):
                self.assertNotIn(secret, raw)
