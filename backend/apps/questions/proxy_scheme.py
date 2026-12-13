"""6.9.8-B 公网请求强制识别为 HTTPS（纯应用层，不改云上 nginx）。

背景：云上 nginx 未转发 X-Forwarded-Proto，Django 认为公网请求是明文 HTTP，
导致 CSRF 的 Origin/Referer 校验被整段跳过（实测伪造 Origin 登录返回 200）。

判据不用"来源 IP 是否内网"（公网源 IP 是池化地址、不可靠），而用 **Host**：
请求 Host 命中 `PUBLIC_HTTPS_HOSTS` 就说明它必然经过云上 nginx 的 TLS 终结，
因此标记 `HTTP_X_FORWARDED_PROTO=https`，让 SECURE_PROXY_SSL_HEADER 生效，
CSRF 校验随之恢复。

安全前提：Host 受 ALLOWED_HOSTS 约束，伪造 Host 会直接 400，客户端改不了
REMOTE_ADDR，因此这个标记无法被外部利用。

开关：settings_prod.FORCE_HTTPS_FOR_PUBLIC_HOSTS = True（缺配置回退 False）。
"""

import logging

from django.conf import settings

logger = logging.getLogger(__name__)


class PublicHttpsSchemeMiddleware:
    """把公网域名的请求标记为 HTTPS，使 CSRF 来源校验生效。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "FORCE_HTTPS_FOR_PUBLIC_HOSTS", False):
            return self.get_response(request)

        hosts = getattr(settings, "PUBLIC_HTTPS_HOSTS", ()) or ()
        if not hosts:
            return self.get_response(request)

        try:
            host = (request.get_host() or "").split(":")[0].strip().lower()
        except Exception:
            host = ""

        if host and host in {h.lower() for h in hosts}:
            # nginx 已终结 TLS；让 Django 的 SECURE_PROXY_SSL_HEADER 认到 https
            request.META["HTTP_X_FORWARDED_PROTO"] = "https"

        return self.get_response(request)
