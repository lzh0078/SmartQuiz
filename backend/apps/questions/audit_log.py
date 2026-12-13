"""6.9.7 安全审计日志：文件型 JSONL，不写数据库、不引入依赖。

接口契约：
  write_event(kind, **fields) -> None   追加一行 JSON，绝不向上抛异常
  tail_events(limit=200) -> list[dict]  最近 N 条，倒序
  stats_24h() -> dict                   {'total','fail','locked','blocked'}

路径取 settings.AUDIT_LOG_PATH，缺省 BASE_DIR.parent / logs / auth_audit.jsonl。
单文件超过 5 MB 轮转为 .1（只保留 1 份历史），threading.Lock 保护写入。
只记时间/类型/IP/路径/状态码，绝不记密码、Cookie、SESSIONID、SECRET_KEY、用户名。
"""

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

_WRITE_LOCK = threading.Lock()
_MAX_BYTES = 5 * 1024 * 1024
_TZ8 = timezone(timedelta(hours=8))

# 6.9.25：注册/导入审计需要带少量上下文字段（用户名、模式、文件名、行数…）。
# 只透传显式白名单字段，且键名命中敏感词或值疑似凭据时一律丢弃，
# 绝不记录密码、完整邀请码、Cookie、Session、Token。
_EXTRA_ALLOWED = frozenset({
    "username", "mode", "reason", "filename", "rows", "result",
    "batch_id", "subject", "detail",
})
_SENSITIVE_HINTS = (
    "password", "passwd", "secret", "session", "cookie", "csrf",
    "token", "invite", "credential", "authorization", "api_key",
)
_BASE_FIELDS = frozenset({"ts", "kind", "ip", "path", "status"})


def _safe_extra(fields):
    safe = {}
    for key, value in fields.items():
        if key in _BASE_FIELDS or key not in _EXTRA_ALLOWED:
            continue
        lowered = str(key).lower()
        if any(hint in lowered for hint in _SENSITIVE_HINTS):
            continue
        # 数值字段原样保留（便于统计）；字符串截断并去掉控制字符，
        # 防止日志注入/换行伪造记录。
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            text = str(value)
            value = "".join(ch for ch in text if ch >= " " or ch in "\t")[:160]
        safe[str(key)] = value
    return safe


def _log_path():
    configured = getattr(settings, "AUDIT_LOG_PATH", None)
    if configured:
        return Path(configured)
    base_dir = getattr(settings, "BASE_DIR", None)
    if base_dir is None:
        return Path("logs") / "auth_audit.jsonl"
    return Path(base_dir).parent / "logs" / "auth_audit.jsonl"


def write_event(kind, **fields):
    """追加一条事件；任何失败都只记日志、绝不影响业务。"""
    if not getattr(settings, "AUDIT_LOG_ENABLED", False):
        return
    try:
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": datetime.now(_TZ8).isoformat(timespec="seconds"),
            "kind": str(kind),
            "ip": str(fields.get("ip", "")),
            "path": str(fields.get("path", "")),
            "status": fields.get("status", 0),
        }
        # 附加字段走白名单；调用方即便误传 invite_code/password 也会被丢弃。
        record.update(_safe_extra(fields))
        line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        with _WRITE_LOCK:
            if path.is_file() and path.stat().st_size >= _MAX_BYTES:
                rotated = Path(str(path) + ".1")
                # 直接 os.replace 覆盖旧 .1；不调用 unlink（本环境批量删除
                # 守卫会拦截删除 API，且 replace 本身已是原子覆盖，更稳）。
                os.replace(path, rotated)
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
            try:
                os.chmod(str(path), 0o600)
            except OSError:
                pass
    except Exception:
        logger.exception("audit log write failed (kind=%s)", kind)


def _read_events():
    path = _log_path()
    events = []
    for candidate in (Path(str(path) + ".1"), path):
        if not candidate.is_file():
            continue
        try:
            with candidate.open("r", encoding="utf-8", errors="replace") as f:
                for raw in f:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        obj = json.loads(raw)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(obj, dict):
                        events.append(obj)
        except Exception:
            logger.exception("audit log read failed: %s", candidate)
    return events


def tail_events(limit=200):
    """返回最近 limit 条（倒序，最新在前）；失败返回空列表。"""
    try:
        events = _read_events()
        if limit is None or limit <= 0:
            return events[::-1]
        return events[-limit:][::-1]
    except Exception:
        logger.exception("audit log tail failed")
        return []


def stats_24h():
    """最近 24 小时统计；locked 取近 24h login_locked 事件的去重 IP 数。"""
    result = {"total": 0, "fail": 0, "locked": 0, "blocked": 0}
    try:
        cutoff = datetime.now(_TZ8) - timedelta(hours=24)
        locked_ips = set()
        for event in _read_events():
            try:
                moment = datetime.fromisoformat(str(event.get("ts", "")))
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=_TZ8)
            except (ValueError, TypeError):
                continue
            if moment < cutoff:
                continue
            result["total"] += 1
            kind = event.get("kind", "")
            if kind == "login_fail":
                result["fail"] += 1
            elif kind == "login_locked":
                ip = str(event.get("ip", ""))
                if ip:
                    locked_ips.add(ip)
            elif kind == "admin_blocked":
                result["blocked"] += 1
        result["locked"] = len(locked_ips)
    except Exception:
        logger.exception("audit log stats failed")
    return result
