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

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import PermissionDenied
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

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
