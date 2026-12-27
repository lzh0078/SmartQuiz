"""6.9.62：慢请求日志中间件（只读观测，不改变响应）。

超过阈值的请求写一条 WARNING 到 ``smartquiz.slow`` logger：
    slow request GET /api/papers/status/ status=200 duration_ms=831.5 user_id=3

- 阈值：``settings.SLOW_REQUEST_LOG_MS``（默认 500 ms），可用环境变量
  ``SMARTQUIZ_SLOW_REQUEST_MS`` 覆盖；<=0 时每个请求都记录（测试用）。
- 跳过 /static/、/assets/ 静态资源（WhiteNoise 在同一请求链路内直接返回）。
- 任何异常（包括取 user 失败）都不会影响正常响应。
"""

import logging
import os
import time

from django.conf import settings

logger = logging.getLogger("smartquiz.slow")

DEFAULT_THRESHOLD_MS = 500
SKIP_PREFIXES = ("/static/", "/assets/")


def _threshold_ms():
    configured = getattr(settings, "SLOW_REQUEST_LOG_MS", None)
    if configured is None:
        configured = os.environ.get("SMARTQUIZ_SLOW_REQUEST_MS", DEFAULT_THRESHOLD_MS)
    try:
        return int(configured)
    except (TypeError, ValueError):
        return DEFAULT_THRESHOLD_MS


def _user_id(request):
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return getattr(user, "pk", None)


class SlowRequestLogMiddleware:
    """记录超过阈值的慢请求（放在 MIDDLEWARE 最外层以覆盖完整链路耗时）。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        response = self.get_response(request)
        try:
            elapsed_ms = (time.perf_counter() - started) * 1000
            path = getattr(request, "path", "") or ""
            if elapsed_ms >= _threshold_ms() and not path.startswith(SKIP_PREFIXES):
                logger.warning(
                    "slow request %s %s status=%s duration_ms=%.1f user_id=%s",
                    getattr(request, "method", "-"),
                    path,
                    getattr(response, "status_code", "-"),
                    elapsed_ms,
                    _user_id(request),
                )
        except Exception:  # pragma: no cover - 观测绝不干扰业务响应
            pass
        return response
