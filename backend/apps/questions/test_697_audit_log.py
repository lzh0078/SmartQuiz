"""6.9.7 安全审计日志专项测试（独立文件，不并入现有用例）。

全部用临时目录做日志路径，不碰生产 logs/；不写正式库。
覆盖任务书 §4 的 7 项要求。
"""

import json
import os
from pathlib import Path

from django.conf import settings

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient

from .audit_log import stats_24h, tail_events, write_event

PREFIX = "__TEST_697_"
PASSWORD = "AuditOnly_8841_Zq!"
IP_LAN = "192.168.1.60"
IP_PUBLIC = "203.0.113.44"


def _post_login(username, password, ip):
    return APIClient().post(
        "/api/auth/login/",
        {"username": username, "password": password},
        format="json",
        REMOTE_ADDR=ip,
    )


class AuditLogTests(TestCase):
    def setUp(self):
        # LocMemCache 不随 TestCase 回滚，跨用例需清空，避免锁定态串味
        cache.clear()
        # 固定目录复用，只截断内容不删文件：本环境删除 API 被沙箱守卫拦截，
        # 随机 uuid 目录会累积成删不掉的残留（历史已产生 56 个）。
        base_tmp = Path(settings.BASE_DIR).parent / "_work" / "_test_tmp"
        self.tmp = str(base_tmp / "audit_697")
        os.makedirs(self.tmp, exist_ok=True)
        self.log_path = Path(self.tmp) / "auth_audit.jsonl"
        for p in (self.log_path, Path(str(self.log_path) + ".1")):
            if p.exists():
                p.write_bytes(b"")
        self.user = get_user_model().objects.create_user(
            username=f"{PREFIX}user", password=PASSWORD
        )
        self.staff = get_user_model().objects.create_user(
            username=f"{PREFIX}staff", password=PASSWORD, is_staff=True
        )
        self.superuser = get_user_model().objects.create_user(
            username=f"{PREFIX}root", password=PASSWORD,
            is_staff=True, is_superuser=True,
        )

    def tearDown(self):
        # 截断而非删除：固定目录复用，不产生新残留
        for p in (self.log_path, Path(str(self.log_path) + ".1")):
            if p.exists():
                p.write_bytes(b"")

    def _settings(self, **extra):
        base = {
            "AUDIT_LOG_ENABLED": True,
            "AUDIT_LOG_PATH": str(self.log_path),
            "ADMIN_LAN_ONLY_ENABLED": True,
        }
        base.update(extra)
        return override_settings(**base)

    # 1. write_event 写入 + tail_events 读回，字段完整、ts 可解析
    def test_01_write_and_read(self):
        with self._settings():
            write_event("probe", ip=IP_LAN, path="/probe", status=400)
            events = tail_events()
            self.assertEqual(len(events), 1)
            row = events[0]
            self.assertEqual(
                set(row.keys()), {"ts", "kind", "ip", "path", "status"}
            )
            self.assertEqual(row["kind"], "probe")
            self.assertEqual(row["ip"], IP_LAN)
            self.assertEqual(row["path"], "/probe")
            self.assertEqual(row["status"], 400)
            from datetime import datetime
            datetime.fromisoformat(row["ts"])  # 可解析即通过

    # 2. 超过 5 MB 触发轮转，且只保留 .1 一份
    def test_02_rotation(self):
        with self._settings():
            self.log_path.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
            write_event("after_rotate", ip=IP_LAN, path="/r", status=200)
            self.assertTrue(self.log_path.exists())
            self.assertTrue(Path(str(self.log_path) + ".1").exists())
            self.assertFalse(Path(str(self.log_path) + ".2").exists())
            events = tail_events()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["kind"], "after_rotate")

    # 3. 多次失败全部 400，且只写 login_fail，不再写 login_locked（6.9.8）
    def test_03_fail_only_no_locked(self):
        with self._settings():
            for _ in range(20):
                resp = _post_login(self.user.username, "wrong", IP_LAN)
                self.assertEqual(resp.status_code, 400)
            ok = _post_login(self.user.username, PASSWORD, IP_LAN)
            self.assertEqual(ok.status_code, 200)
            kinds = [e["kind"] for e in tail_events()]
            self.assertEqual(kinds.count("login_fail"), 20)
            self.assertEqual(kinds.count("login_success"), 1)
            self.assertNotIn("login_locked", kinds)

    # 4. 成功登录 → login_success
    def test_04_success_event(self):
        with self._settings():
            resp = _post_login(self.user.username, PASSWORD, IP_LAN)
            self.assertEqual(resp.status_code, 200)
            kinds = [e["kind"] for e in tail_events()]
            self.assertEqual(kinds.count("login_success"), 1)

    # 5. 非内网访问 /admin/xxx → admin_blocked
    def test_05_admin_blocked_event(self):
        with self._settings():
            resp = Client().get("/admin/login/", REMOTE_ADDR=IP_PUBLIC)
            self.assertEqual(resp.status_code, 403)
            events = tail_events()
            blocked = [e for e in events if e["kind"] == "admin_blocked"]
            self.assertEqual(len(blocked), 1)
            self.assertEqual(blocked[0]["ip"], IP_PUBLIC)

    # 6. /admin/security-logs/ 权限：superuser 200；普通 staff 403；匿名 302
    def test_06_view_permissions(self):
        with self._settings():
            # 页面前缀 /admin/ 受 AdminLanOnlyMiddleware 保护，须用内网 IP
            root = Client()
            root.force_login(self.superuser)
            self.assertEqual(
                root.get("/admin/security-logs/", REMOTE_ADDR=IP_LAN).status_code, 200
            )

            staff = Client()
            staff.force_login(self.staff)
            self.assertEqual(
                staff.get("/admin/security-logs/", REMOTE_ADDR=IP_LAN).status_code, 403
            )

            anon = Client()
            resp = anon.get("/admin/security-logs/", REMOTE_ADDR=IP_LAN)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin/login/", resp["Location"])

    # 7. 含 <script> 的字段写入后页面输出为转义后的 &lt;script&gt;
    def test_07_html_escape(self):
        with self._settings():
            write_event("probe", ip="<script>alert(1)</script>", path="/<script>", status=200)
            root = Client()
            root.force_login(self.superuser)
            html = root.get(
                "/admin/security-logs/", REMOTE_ADDR=IP_LAN
            ).content.decode("utf-8")
            self.assertIn("&lt;script&gt;", html)
            self.assertNotIn("<script>alert(1)</script>", html)

    # 补充：AUDIT_LOG_ENABLED=False 时 write_event 不写文件
    def test_08_switch_off_no_write(self):
        with self._settings(AUDIT_LOG_ENABLED=False):
            write_event("probe", ip=IP_LAN, path="/off", status=200)
            self.assertEqual(tail_events(), [])

    # 补充：页面源码不含密码/SECRET/SESSIONID/Cookie 等敏感字段
    def test_10_no_sensitive_leak(self):
        with self._settings():
            write_event("login_fail", ip=IP_LAN, path="/api/auth/login/", status=400)
            root = Client()
            root.force_login(self.superuser)
            html = root.get(
                "/admin/security-logs/", REMOTE_ADDR=IP_LAN
            ).content.decode("utf-8")
            for bad in ("SECRET_KEY", "SESSIONID", "csrftoken", PASSWORD):
                self.assertNotIn(bad, html)

    # 补充：stats_24h 汇总字段完整
    def test_09_stats_24h(self):
        with self._settings():
            write_event("login_fail", ip=IP_LAN, path="/api/auth/login/", status=400)
            write_event("login_fail", ip=IP_LAN, path="/api/auth/login/", status=400)
            write_event("admin_blocked", ip=IP_PUBLIC, path="/admin/x", status=403)
            stats = stats_24h()
            self.assertEqual(stats["total"], 3)
            self.assertEqual(stats["fail"], 2)
            self.assertEqual(stats["locked"], 0)
            self.assertEqual(stats["blocked"], 1)
