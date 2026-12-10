"""6.9.7 管理面板安全审计日志页面（只读）。

用 admin.site.admin_view 复用 Admin 登录态，内部再判 is_superuser。
只读：不提供删除/清空按钮，清日志请走 SSH。
所有字段用 django.utils.html.escape 转义，禁止字符串拼接用户可控内容。
"""

from django.contrib import admin
from django.http import HttpResponse, HttpResponseForbidden
from django.utils.html import escape

from .audit_log import stats_24h, tail_events


def _security_logs_view(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden("403 Forbidden: superuser only")

    stats = stats_24h()
    events = tail_events(200)
    rows = []
    for event in events:
        rows.append(
            "<tr>"
            "<td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
            "</tr>".format(
                escape(str(event.get("ts", ""))),
                escape(str(event.get("kind", ""))),
                escape(str(event.get("ip", ""))),
                escape(str(event.get("path", ""))),
                escape(str(event.get("status", ""))),
            )
        )

    html = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>安全审计日志</title>
<style>
body{{font-family:system-ui,sans-serif;margin:24px;color:#333}}
h1{{font-size:22px;margin-bottom:8px}}
.summary{{background:#f5f5f5;padding:12px 16px;border-radius:6px;margin-bottom:16px}}
.summary span{{margin-right:24px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid #ddd;padding:6px 10px;text-align:left}}
th{{background:#417690;color:#fff}}
tr:nth-child(even){{background:#f9f9f9}}
a{{color:#417690}}
</style></head><body>
<h1>安全审计日志</h1>
<div class="summary">
<span>最近24小时总事件：{total}</span>
<span>失败：{fail}</span>
<span>被锁IP：{locked}</span>
<span>后台拦截：{blocked}</span>
</div>
<p><a href="/admin/">返回 Admin 首页</a></p>
<table>
<thead><tr><th>时间</th><th>事件类型</th><th>来源 IP</th><th>路径</th><th>状态码</th></tr></thead>
<tbody>{rows}</tbody>
</table>
</body></html>""".format(
        total=escape(str(stats["total"])),
        fail=escape(str(stats["fail"])),
        locked=escape(str(stats["locked"])),
        blocked=escape(str(stats["blocked"])),
        rows="".join(rows),
    )
    return HttpResponse(html, content_type="text/html; charset=utf-8")


security_logs_view = admin.site.admin_view(_security_logs_view)
