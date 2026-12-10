"""6.9.6 公网暴露治理：`/admin/` 仅允许内网访问。

公网访问经 nginx + frp 进来，REMOTE_ADDR 是真实公网 IP（uvicorn 已按
X-Forwarded-For 重写），因此会被 403 拦下；后台只在小局域网内可用。

刻意不把 127.0.0.1 列入白名单：隧道流量在缺少 X-Forwarded-For 时会退化成
127.0.0.1，放行它等于留下公网绕过口子。

开关：settings_prod.ADMIN_LAN_ONLY_ENABLED（缺配置按 False 回退）。
"""

import ipaddress
import logging

from django.conf import settings
from django.http import HttpResponse

from .audit_log import write_event

logger = logging.getLogger(__name__)

LAN_NETWORKS = tuple(getattr(settings, "ADMIN_LAN_NETWORKS", ("192.168.1.0/24",)))


def client_ip(request):
    return request.META.get("REMOTE_ADDR", "") or ""


def _in_lan(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for net in LAN_NETWORKS:
        try:
            if addr in ipaddress.ip_network(net):
                return True
        except ValueError:
            continue
    return False


class AdminLanOnlyMiddleware:
    """只拦截 `/admin/` 前缀，其余路径零开销放行。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "ADMIN_LAN_ONLY_ENABLED", False):
            return self.get_response(request)
        if not request.path.startswith("/admin/"):
            return self.get_response(request)
        ip = client_ip(request)
        if not _in_lan(ip):
            logger.warning("admin blocked non-lan ip=%s path=%s", ip, request.path)
            write_event("admin_blocked", ip=ip, path=request.path, status=403)
            return HttpResponse(
                "403 Forbidden: admin \u4ec5\u9650\u5185\u7f51\u8bbf\u95ee",
                status=403,
                content_type="text/plain; charset=utf-8",
            )
        return self.get_response(request)
