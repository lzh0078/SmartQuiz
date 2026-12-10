"""6.9.25 注册接口独立限速：每 IP 10 次/小时（滑动窗口）。

只用于 POST /api/auth/register/：
  - 与登录限速完全隔离（本系统登录限速已交给 nginx，应用层不计数）；
  - 用 Django cache 存时间戳列表，不写数据库、不写文件；
  - IP 只取 REMOTE_ADDR，不信任 X-Forwarded-For（与登录审计口径一致）。
"""

import logging
import time

from django.core.cache import cache

logger = logging.getLogger(__name__)

CACHE_PREFIX = "smartquiz:register_rate:"
WINDOW_SECONDS = 60 * 60
MAX_ATTEMPTS = 10


def client_ip(request):
    """只取 REMOTE_ADDR；空 IP 统一归并到 unknown，避免绕过计数。"""
    return request.META.get("REMOTE_ADDR", "") or "unknown"


def _key(ip):
    return CACHE_PREFIX + str(ip)[:128]


def _recent(key, now):
    try:
        hits = cache.get(key) or []
    except Exception:
        logger.exception("register rate cache read failed")
        return []
    if not isinstance(hits, list):
        return []
    return [float(item) for item in hits if isinstance(item, (int, float)) and now - float(item) < WINDOW_SECONDS]


def check_and_record(ip):
    """返回 True 表示允许本次请求；第 11 次起返回 False。"""
    key = _key(ip)
    now = time.time()
    hits = _recent(key, now)
    if len(hits) >= MAX_ATTEMPTS:
        return False
    hits.append(now)
    try:
        cache.set(key, hits, WINDOW_SECONDS)
    except Exception:
        # 缓存不可用时 Fail-open：不因限速组件故障阻断正常注册。
        logger.exception("register rate cache write failed")
    return True


def reset_for_tests(ip):
    """测试辅助：清空指定 IP 的计数（不用于生产接口）。"""
    try:
        cache.delete(_key(ip))
    except Exception:
        logger.exception("register rate cache delete failed")
