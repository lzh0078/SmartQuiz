"""6.9.8 登录审计中间件：只记录，不拦截。

2026-12-05 起取消应用层 IP 锁定：公网链路为「云 nginx → frp → 本机 8443」，
nginx 未传 X-Forwarded-For，Django 看到的公网来源 IP 全是 nginx 自身地址，
按 IP 锁定等价于「任何人输错 5 次，全家外网一起被锁」。因此本模块：

- 只对 POST /api/auth/login/ 与 POST /admin/login/ 写审计事件
  （login_success / login_fail）；
- 不计数、不锁 IP、不返回 429、绝不改变原响应；
- 真正的抗爆破交给 nginx limit_req（见 6.9.8 任务书 §7）。

IP 只取 REMOTE_ADDR，不信任 X-Forwarded-For。审计写失败由 audit_log.write_event
内部兜底，不影响登录流程。
"""

import logging

from django.conf import settings

from .audit_log import write_event

logger = logging.getLogger(__name__)

_TARGET_PATHS = frozenset({"/api/auth/login/", "/admin/login/"})


def enabled():
    """审计开关：生产 settings_prod 显式 True，缺配置回退 False。"""
    return bool(getattr(settings, "AUDIT_LOG_ENABLED", False))


def client_ip(request):
    """只取 REMOTE_ADDR，不信任 X-Forwarded-For。"""
    return request.META.get("REMOTE_ADDR", "") or ""


class LoginAuditMiddleware:
    """纯观测中间件：包住响应写审计事件，直接返回原响应，不做任何判断性拒绝。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method != "POST" or request.path not in _TARGET_PATHS:
            return self.get_response(request)

        ip = client_ip(request)
        response = self.get_response(request)

        if not enabled():
            return response

        status = getattr(response, "status_code", 0)
        # 成功判据按路径区分（实测差异）：
        #  - /api/auth/login/：成功 200；失败 400（含畸形请求、密码错、CSRF 失败）
        #  - /admin/login/   ：成功 302 跳转；失败是 200（Django 重渲染表单带错误提示）
        if request.path == "/admin/login/":
            succeeded = status in (301, 302, 303, 307, 308)
        else:
            succeeded = 200 <= status < 400

        kind = "login_success" if succeeded else "login_fail"
        try:
            write_event(kind, ip=ip, path=request.path, status=status)
        except Exception:
            logger.exception("audit write failed path=%s", request.path)
        return response
