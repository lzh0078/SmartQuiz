"""6.9.8-B 公网请求强制 HTTPS 识别。

要点（源码级）：Django 5.2 的 CsrfViewMiddleware
  - 只要请求带 Origin 头 → 无条件校验（csrf.py:436）
  - 没有 Origin 头时，`elif request.is_secure()` → 才做 Referer 兜底（csrf.py:441）

公网链路上 Origin 会被中间层丢掉，而公网请求在 Django 眼里是 HTTP，
因此 Referer 兜底整段失效 —— 这才是真实缺口，本中间件修复的就是它。

测试必须先取到合法 CSRF token，否则 403 来自 token 缺失，无法隔离变量。
"""

import json

from django.test import Client, RequestFactory, TestCase, override_settings

from .proxy_scheme import PublicHttpsSchemeMiddleware

PUBLIC_HOST = "smartquiz.gutongzexin.top"
LAN_HOST = "192.168.1.200:8443"
EVIL = "https://evil.example.com"


def _run_middleware(host, enabled=True, hosts=None):
    rf = RequestFactory()
    request = rf.get("/api/auth/login/", HTTP_HOST=host)
    seen = {}

    def get_response(req):
        seen["proto"] = req.META.get("HTTP_X_FORWARDED_PROTO")
        return None

    with override_settings(
        ALLOWED_HOSTS=["*"],
        FORCE_HTTPS_FOR_PUBLIC_HOSTS=enabled,
        PUBLIC_HTTPS_HOSTS=hosts if hosts is not None else [PUBLIC_HOST],
    ):
        PublicHttpsSchemeMiddleware(get_response)(request)
    return seen.get("proto")


class MiddlewareUnitTests(TestCase):
    def test_public_host_marked_https(self):
        self.assertEqual(_run_middleware(PUBLIC_HOST), "https")

    def test_public_host_with_port_marked_https(self):
        self.assertEqual(_run_middleware(PUBLIC_HOST + ":443"), "https")

    def test_lan_host_not_marked(self):
        self.assertIsNone(_run_middleware(LAN_HOST))

    def test_switch_off_not_marked(self):
        self.assertIsNone(_run_middleware(PUBLIC_HOST, enabled=False))

    def test_empty_host_list_not_marked(self):
        self.assertIsNone(_run_middleware(PUBLIC_HOST, hosts=[]))


@override_settings(
    ALLOWED_HOSTS=["*"],
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    FORCE_HTTPS_FOR_PUBLIC_HOSTS=True,
    PUBLIC_HTTPS_HOSTS=[PUBLIC_HOST],
)
class CsrfFallbackTests(TestCase):
    """核心回归：公网 Host + 无 Origin 头时，Referer 兜底必须生效。"""

    def _post(self, host, origin=None, referer=None):
        c = Client(enforce_csrf_checks=True)
        # 先取合法 token，确保 403 只可能来自 Origin/Referer 判定
        c.get("/api/auth/csrf/", HTTP_HOST=host)
        token = c.cookies["csrftoken"].value
        extra = {"HTTP_HOST": host, "HTTP_X_CSRFTOKEN": token}
        if origin is not None:
            extra["HTTP_ORIGIN"] = origin
        if referer is not None:
            extra["HTTP_REFERER"] = referer
        return c.post(
            "/api/auth/login/",
            data=json.dumps({"username": "nobody", "password": "wrong"}),
            content_type="application/json",
            **extra,
        )

    def test_no_origin_forged_referer_rejected(self):
        """Origin 被中间层丢掉时，伪造 Referer 应被拦住（B 的价值所在）。"""
        resp = self._post(PUBLIC_HOST, referer=EVIL + "/")
        self.assertEqual(resp.status_code, 403)

    def test_no_origin_good_referer_allowed(self):
        """同一条件下，正常来源必须能登录（凭证错 → 400，说明已过 CSRF）。"""
        resp = self._post(PUBLIC_HOST, referer="https://%s/" % PUBLIC_HOST)
        self.assertEqual(resp.status_code, 400)

    @override_settings(FORCE_HTTPS_FOR_PUBLIC_HOSTS=False)
    def test_without_middleware_forged_referer_passes(self):
        """关闭后：请求被当作 HTTP，Referer 兜底跳过 → 到达视图（凭证错 400）。"""
        resp = self._post(PUBLIC_HOST, referer=EVIL + "/")
        self.assertEqual(resp.status_code, 400)

    def test_origin_present_is_always_checked(self):
        """带 Origin 时 Django 无条件校验（与是否 HTTPS 无关）。"""
        resp = self._post(PUBLIC_HOST, origin=EVIL, referer=EVIL + "/")
        self.assertEqual(resp.status_code, 403)

    def test_lan_host_unaffected_by_whitelist(self):
        self.assertIsNone(_run_middleware(LAN_HOST))
