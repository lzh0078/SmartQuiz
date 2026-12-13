"""正式登录入口认证接口（6.9.3-B）。

只使用 Django 原生 Session + CSRF 能力，不引入新依赖、不改动用户模型、
不新增数据库字段与迁移。提供四个接口：

  GET  /api/auth/csrf/     初始化 csrftoken Cookie
  POST /api/auth/login/    用户名 + 密码登录，建立 Session
  POST /api/auth/logout/   退出，销毁 Session
  GET  /api/auth/me/       当前登录用户基本信息（未登录 401）

安全约束：
  - 登录/退出显式执行 Django CSRF 校验（DRF APIView 默认 csrf_exempt，
    因此必须手动调用 CsrfViewMiddleware.process_view）。
  - 登录失败统一返回同一错误，不区分「用户不存在/密码错误/账号禁用」。
  - 不返回密码、密码哈希、Session ID、CSRF Token 等敏感字段。
  - is_staff / is_superuser 仅用于前端展示，后端权限始终以 request.user 为准。
"""

import re
import secrets

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .audit_log import write_event
from .login_rate import client_ip
from .register_rate import check_and_record

_INVALID_CREDENTIALS = {
    "code": "INVALID_CREDENTIALS",
    "detail": "用户名或密码错误",
}


def _user_payload(user):
    """只输出安全字段；绝不返回密码/哈希/内部凭据。"""
    return {
        "id": user.pk,
        "username": user.username,
        "is_staff": bool(user.is_staff),
        "is_superuser": bool(user.is_superuser),
        "is_active": bool(user.is_active),
        "display_name": user.get_full_name() or user.username,
    }


def _enforce_csrf(django_request):
    """对 DRF 请求显式执行 Django CSRF 校验，失败抛 PermissionDenied(403)。"""
    middleware = CsrfViewMiddleware(lambda request: None)
    response = middleware.process_view(
        django_request, _enforce_csrf, (), {}
    )
    if response is not None:
        raise PermissionDenied("CSRF 校验失败")


class SessionAuthentication401(SessionAuthentication):
    """让未认证响应返回 401 而非 DRF 默认的 403，便于前端识别会话过期。"""

    def authenticate_header(self, request):
        return 'Session realm="SmartQuiz"'


@method_decorator(ensure_csrf_cookie, name="get")
class CsrfInitView(APIView):
    """GET：确保浏览器获得 csrftoken Cookie（Django ensure_csrf_cookie 机制）。"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        # 显式生成 token，保证首次访问（无 Cookie）也一定下发 csrftoken。
        get_token(request._request)
        return Response({"code": "CSRF_READY", "detail": "CSRF Cookie 已设置"})


class LoginView(APIView):
    """POST：用户名 + 密码登录并建立 Django Session。"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        _enforce_csrf(request._request)
        username = request.data.get("username")
        password = request.data.get("password")
        if (
            not isinstance(username, str)
            or not isinstance(password, str)
            or not username
            or not password
        ):
            return Response(_INVALID_CREDENTIALS, status=status.HTTP_400_BAD_REQUEST)

        user = authenticate(
            request=request._request, username=username, password=password
        )
        # 不区分用户不存在 / 密码错误 / 账号禁用，避免账号枚举。
        # 6.9.8 起应用层不计数、不锁 IP：审计由 LoginAuditMiddleware
        # 按响应状态统一写 login_fail / login_success（只记录、不拦截）。
        if user is None:
            return Response(_INVALID_CREDENTIALS, status=status.HTTP_400_BAD_REQUEST)
        if not user.is_active:
            return Response(_INVALID_CREDENTIALS, status=status.HTTP_400_BAD_REQUEST)

        login(request._request, user)
        return Response({"code": "LOGIN_OK", "user": _user_payload(user)})


class LogoutView(APIView):
    """POST：退出登录并销毁 Session。"""

    permission_classes = [IsAuthenticated]
    authentication_classes = [SessionAuthentication401]

    def post(self, request):
        _enforce_csrf(request._request)
        logout(request._request)
        return Response({"code": "LOGOUT_OK"})


class CurrentUserView(APIView):
    """GET：当前登录用户基本信息；未登录返回 401。"""

    permission_classes = [IsAuthenticated]
    authentication_classes = [SessionAuthentication401]

    def get(self, request):
        return Response({"code": "USER_OK", "user": _user_payload(request.user)})


# ---------------------------------------------------------------------------
# 6.9.25 用户自由注册（三档开关；默认 invite，安全优先于好用）
# ---------------------------------------------------------------------------

_VALID_REGISTRATION_MODES = frozenset({"closed", "invite", "open"})
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")


def registration_config():
    """返回 (有效模式, 邀请码)。非法模式或缺邀请码一律退化为 closed。"""
    mode = str(getattr(settings, "SMARTQUIZ_REGISTRATION_MODE", "invite") or "invite")
    mode = mode.strip().lower()
    if mode not in _VALID_REGISTRATION_MODES:
        mode = "closed"
    invite_code = str(getattr(settings, "SMARTQUIZ_INVITE_CODE", "") or "")
    if mode == "invite" and not invite_code:
        mode = "closed"
    return mode, invite_code


def _register_audit(kind, request, mode, username, reason, http_status):
    """注册审计：只记 IP/模式/用户名/原因，绝不记密码或完整邀请码。"""
    write_event(
        kind,
        ip=client_ip(request),
        path=request.path,
        status=http_status,
        username=str(username or "")[:60],
        mode=mode,
        reason=str(reason)[:80],
    )


class RegistrationInfoView(APIView):
    """GET /api/auth/registration-info/：前端 UI 唯一依据，不暴露邀请码。"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        mode, _ = registration_config()
        return Response({
            "mode": mode,
            "need_invite": mode == "invite",
            "need_approval": mode == "open",
        })


class RegisterView(APIView):
    """POST /api/auth/register/：匿名可访问，但必须过 CSRF 且受独立限速。"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        mode, expected_invite = registration_config()
        ip = client_ip(request)

        try:
            _enforce_csrf(request._request)
        except PermissionDenied:
            _register_audit(
                "register_rejected", request, mode,
                request.data.get("username"), "csrf", status.HTTP_403_FORBIDDEN,
            )
            raise

        if not check_and_record(ip):
            _register_audit(
                "register_rejected", request, mode,
                request.data.get("username"), "rate_limited", status.HTTP_429_TOO_MANY_REQUESTS,
            )
            return Response(
                {"code": "REGISTER_RATE_LIMITED", "detail": "尝试过于频繁，请稍后再试"},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        username = request.data.get("username")
        password = request.data.get("password")
        invite_code = request.data.get("invite_code")

        if mode == "closed":
            _register_audit(
                "register_rejected", request, mode, username,
                "closed", status.HTTP_403_FORBIDDEN,
            )
            return Response(
                {"code": "REGISTER_CLOSED", "detail": "当前未开放注册"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if mode == "invite":
            # 常量时间比较，避免逐字符探测；不回显邀请码内容。
            supplied = invite_code if isinstance(invite_code, str) else ""
            if not secrets.compare_digest(supplied, expected_invite):
                _register_audit(
                    "register_rejected", request, mode, username,
                    "invite_invalid", status.HTTP_403_FORBIDDEN,
                )
                return Response(
                    {"code": "INVITE_INVALID", "detail": "邀请码无效"},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # 用户名不合法与已存在必须**同文案同状态码**，不可枚举。
        username_available = (
            isinstance(username, str)
            and bool(_USERNAME_RE.fullmatch(username))
            and not get_user_model().objects.filter(username__iexact=username).exists()
        )
        if not username_available:
            _register_audit(
                "register_rejected", request, mode, username,
                "username_unavailable", status.HTTP_400_BAD_REQUEST,
            )
            return Response(
                {"code": "REGISTER_INVALID", "detail": "用户名不可用"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(password, str) or not password:
            _register_audit(
                "register_rejected", request, mode, username,
                "password_invalid", status.HTTP_400_BAD_REQUEST,
            )
            return Response(
                {"code": "REGISTER_INVALID", "detail": "密码不能为空"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            validate_password(password, get_user_model()(username=username))
        except DjangoValidationError as exc:
            _register_audit(
                "register_rejected", request, mode, username,
                "password_weak", status.HTTP_400_BAD_REQUEST,
            )
            return Response(
                {"code": "REGISTER_INVALID", "detail": "；".join(exc.messages)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = get_user_model().objects.create_user(
            username=username,
            password=password,
            is_staff=False,
            is_superuser=False,
            # invite 模式即启用；open 模式必须管理员在 Admin 里启用。
            is_active=(mode == "invite"),
        )
        _register_audit(
            "register_ok", request, mode, username, "ok", status.HTTP_201_CREATED
        )
        return Response(
            {
                "code": "REGISTER_OK",
                "user": {"id": user.pk, "username": user.username},
            },
            status=status.HTTP_201_CREATED,
        )
