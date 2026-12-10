"""6.9.8 登录审计专项测试：只审计、不拦截。

全部使用 Django 测试数据库，不碰正式库。临时日志目录建在工作区内
_work/_test_tmp/（系统 TEMP 在本环境不可写，且批量删除被沙箱 hook 拦截，
因此清理改为逐文件 unlink + 删空目录）。

覆盖任务书 §4：
  ① 连续 30 次失败全部 400，从不出现 429
  ② 上述失败后正确密码立即 200
  ③ admin 多次失败也从不 429，正确密码立即可登录
  ④ login_fail / login_success 审计事件照常写入
  ⑤ 审计文件不出现 login_locked
  ⑥ 审计开关 False 时登录行为不变
  ⑦ 不同 IP 互不影响
  ⑧ /admin/ 内网限制不变（公网 403、内网 200）
"""

from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient

from .audit_log import tail_events

PREFIX = "__TEST_698_"
PASSWORD = "AuditOnly_6821_Tf!"
IP_LAN = "192.168.1.60"
IP_PUBLIC = "203.0.113.61"
IP_OTHER = "203.0.113.62"

User = get_user_model()


def _api_login(ip, username, password):
    return APIClient().post(
        "/api/auth/login/",
        {"username": username, "password": password},
        format="json",
        REMOTE_ADDR=ip,
    )


def _admin_login(ip, username, password):
    return Client().post(
        "/admin/login/",
        {"username": username, "password": password},
        REMOTE_ADDR=ip,
    )


class LoginAuditOnlyTests(TestCase):
    def setUp(self):
        cache.clear()
        # 固定目录复用，只截断内容不删文件：本环境删除 API 被沙箱守卫拦截，
        # 随机 uuid 目录会累积成删不掉的残留（历史已产生 56 个）。
        base_tmp = Path(settings.BASE_DIR).parent / "_work" / "_test_tmp"
        self.tmp = base_tmp / "audit_698"
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.log_path = self.tmp / "auth_audit.jsonl"
        for p in (self.log_path, Path(str(self.log_path) + ".1")):
            if p.exists():
                p.write_bytes(b"")
        self.user = User.objects.create_user(
            username=PREFIX + "user", password=PASSWORD
        )
        self.staff = User.objects.create_user(
            username=PREFIX + "staff", password=PASSWORD, is_staff=True
        )

    def tearDown(self):
        cache.clear()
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

    # ① 连续 30 次失败全部 400，从不出现 429，且 cache 无 login_attempts 键
    def test_01_thirty_failures_never_429(self):
        with self._settings():
            for i in range(30):
                resp = _api_login(IP_PUBLIC, self.user.username, "wrong-" + str(i))
                self.assertEqual(resp.status_code, 400, resp.content)
            self.assertIsNone(cache.get("login_attempts:" + IP_PUBLIC))

    # ② 任意多次失败后正确密码立即 200
    def test_02_success_after_many_failures(self):
        with self._settings():
            for i in range(30):
                self.assertEqual(
                    _api_login(IP_PUBLIC, self.user.username, "w-" + str(i)).status_code,
                    400,
                )
            ok = _api_login(IP_PUBLIC, self.user.username, PASSWORD)
            self.assertEqual(ok.status_code, 200, ok.content)
            self.assertEqual(ok.json()["code"], "LOGIN_OK")

    # ③ admin 多次失败也从不 429，正确密码立即可登录（302）
    def test_03_admin_never_locked(self):
        with self._settings():
            for i in range(20):
                resp = _admin_login(IP_LAN, self.staff.username, "wrong-" + str(i))
                self.assertNotEqual(resp.status_code, 429)
                self.assertEqual(resp.status_code, 200)
            ok = _admin_login(IP_LAN, self.staff.username, PASSWORD)
            self.assertEqual(ok.status_code, 302, ok.content[:200])

    # ④ 审计事件照常写入：30 条 login_fail + 1 条 login_success
    def test_04_audit_events_written(self):
        with self._settings():
            for i in range(30):
                _api_login(IP_PUBLIC, self.user.username, "wrong-" + str(i))
            _api_login(IP_PUBLIC, self.user.username, PASSWORD)
            kinds = [e["kind"] for e in tail_events()]
            self.assertEqual(kinds.count("login_fail"), 30)
            self.assertEqual(kinds.count("login_success"), 1)

    # ⑤ 审计文件不出现 login_locked（本版本不再写该 kind）
    def test_05_no_locked_event(self):
        with self._settings():
            for i in range(25):
                _api_login(IP_PUBLIC, self.user.username, "wrong-" + str(i))
            for i in range(8):
                _admin_login(IP_LAN, self.staff.username, "wrong-" + str(i))
            kinds = [e["kind"] for e in tail_events()]
            self.assertNotIn("login_locked", kinds)
            self.assertTrue(self.log_path.exists())

    # ⑥ 审计开关 False 时登录行为不变（不再有独立的限速开关）
    def test_06_audit_disabled_behavior_unchanged(self):
        with self._settings(AUDIT_LOG_ENABLED=False):
            for i in range(10):
                self.assertEqual(
                    _api_login(IP_PUBLIC, self.user.username, "wrong-" + str(i)).status_code,
                    400,
                )
            self.assertEqual(
                _api_login(IP_PUBLIC, self.user.username, PASSWORD).status_code, 200
            )
            self.assertEqual(tail_events(), [])

    # ⑦ 不同 IP 互不影响：两者都能失败后成功
    def test_07_different_ips_independent(self):
        with self._settings():
            for ip in (IP_PUBLIC, IP_OTHER):
                for i in range(8):
                    self.assertEqual(
                        _api_login(ip, self.user.username, "w-" + str(i)).status_code, 400
                    )
                self.assertEqual(
                    _api_login(ip, self.user.username, PASSWORD).status_code, 200
                )

    # ⑧ /admin/ 内网限制不变：公网 403，内网 200
    def test_08_admin_lan_guard_unchanged(self):
        with self._settings():
            self.assertEqual(
                Client().get("/admin/login/", REMOTE_ADDR=IP_PUBLIC).status_code, 403
            )
            self.assertEqual(
                Client().get("/admin/login/", REMOTE_ADDR=IP_LAN).status_code, 200
            )
