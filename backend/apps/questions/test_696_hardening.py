"""6.9.6 公网暴露治理测试：/admin/ 内网限制 + 6.9.8 登录后只审计不拦截。"""

import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from .admin_lan_guard import AdminLanOnlyMiddleware  # noqa: F401  (导入即注册路径校验)

PREFIX = "696_"
PASSWORD = "rightpass123"
FAILS = 20


class AdminLanOnlyTests(TestCase):
    @override_settings(ADMIN_LAN_ONLY_ENABLED=True)
    def test_admin_allowed_from_lan(self):
        resp = self.client.get("/admin/login/", REMOTE_ADDR="192.168.1.50")
        self.assertEqual(resp.status_code, 200)

    @override_settings(ADMIN_LAN_ONLY_ENABLED=True)
    def test_admin_blocked_from_public_ip(self):
        resp = self.client.get("/admin/login/", REMOTE_ADDR="203.0.113.9")
        self.assertEqual(resp.status_code, 403)

    @override_settings(ADMIN_LAN_ONLY_ENABLED=True)
    def test_admin_blocked_from_localhost_tunnel_fallback(self):
        # 隧道缺 X-Forwarded-For 时退化成 127.0.0.1，也必须被拒
        resp = self.client.get("/admin/login/", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(resp.status_code, 403)

    @override_settings(ADMIN_LAN_ONLY_ENABLED=True)
    def test_other_paths_unaffected(self):
        resp = self.client.get("/api/papers/status/", REMOTE_ADDR="203.0.113.9")
        self.assertEqual(resp.status_code, 200)

    @override_settings(ADMIN_LAN_ONLY_ENABLED=False)
    def test_switch_off_allows_public(self):
        resp = self.client.get("/admin/login/", REMOTE_ADDR="203.0.113.9")
        self.assertEqual(resp.status_code, 200)


class NoLockAuditTests(TestCase):
    """6.9.8：应用层不再锁 IP；下列用例固化"失败永远正常、从不 429"。"""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username=PREFIX + "user", password=PASSWORD
        )

    def tearDown(self):
        cache.clear()

    def _login(self, password, ip="192.168.1.77"):
        return self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": self.user.username, "password": password}),
            content_type="application/json",
            REMOTE_ADDR=ip,
        )

    def test_no_limit_before_max_failures(self):
        for _ in range(FAILS - 1):
            self.assertEqual(self._login("wrong").status_code, 400)

    def test_never_locked_after_many_failures(self):
        for _ in range(FAILS):
            self.assertEqual(self._login("wrong").status_code, 400)
        resp = self._login("wrong")
        self.assertEqual(resp.status_code, 400)
        # 不再有 429 / LOGIN_RATE_LIMITED / 锁定态
        self.assertNotIn("LOGIN_RATE_LIMITED", resp.content.decode("utf-8"))
        self.assertIsNone(cache.get("login_attempts:192.168.1.77"))

    def test_success_after_many_failures(self):
        for _ in range(FAILS):
            self._login("wrong")
        self.assertEqual(self._login(PASSWORD).status_code, 200)
        for _ in range(FAILS):
            self.assertEqual(self._login("wrong").status_code, 400)

    def test_other_ip_not_affected(self):
        for _ in range(FAILS):
            self._login("wrong", ip="192.168.1.77")
        self.assertEqual(self._login("wrong", ip="192.168.1.88").status_code, 400)
        self.assertEqual(self._login(PASSWORD, ip="192.168.1.88").status_code, 200)

    def test_malformed_requests_never_locked(self):
        # 畸形请求仍走正常失败响应；6.9.8 起不计数、不封禁
        for _ in range(FAILS):
            resp = self.client.post(
                "/api/auth/login/",
                data="not-a-json-body",
                content_type="application/json",
                REMOTE_ADDR="192.168.1.99",
            )
            self.assertNotEqual(resp.status_code, 200)
            self.assertNotEqual(resp.status_code, 429)
        resp = self.client.post(
            "/api/auth/login/",
            data="not-a-json-body",
            content_type="application/json",
            REMOTE_ADDR="192.168.1.99",
        )
        self.assertNotIn(resp.status_code, (200, 429))

    def test_default_behavior_never_limits(self):
        # 开关已删除：默认行为即为不限速（审计开关另由 6.9.7/6.9.8 测试覆盖）
        cache.clear()
        for _ in range(FAILS + 2):
            self.assertNotEqual(self._login("wrong").status_code, 429)
        self.assertEqual(self._login(PASSWORD).status_code, 200)
