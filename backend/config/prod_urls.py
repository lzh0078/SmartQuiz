"""正式生产 URL 配置：admin + api + SPA fallback。

SPA fallback 必须排除 api/ / admin/ / static/，避免把 API 404 或静态资源吞成 index.html。
index.html 缺失时返回 500 并写 readable 日志，不静默返回空白页。
"""
import logging
from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, HttpResponseServerError
from django.urls import include, path, re_path

from apps.questions.admin_views import security_logs_view

logger = logging.getLogger(__name__)

urlpatterns = [
    # 6.9.7 安全日志页面必须在 admin.site.urls 之前（更具体路径优先）
    path('admin/security-logs/', security_logs_view),
    path('admin/', admin.site.urls),
    path('api/', include('apps.questions.urls')),
]

_DIST = Path(settings.FRONTEND_DIST)


def _spa_fallback(request):
    index = _DIST / 'index.html'
    if not index.is_file():
        logger.error('SPA index.html missing at %s; refusing to serve blank page', index)
        return HttpResponseServerError(
            'SPA index.html is missing; check frontend_dist deployment.',
            content_type='text/plain; charset=utf-8',
        )
    return FileResponse(index.open('rb'), content_type='text/html')


urlpatterns += [re_path(r'^(?!api/|admin/|static/).*$', _spa_fallback)]
