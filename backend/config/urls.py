"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path

from apps.questions.admin_views import security_logs_view

urlpatterns = [
    # 6.9.7 安全日志页面必须在 admin.site.urls 之前（更具体路径优先）
    path('admin/security-logs/', security_logs_view),
    path('admin/', admin.site.urls),
    path('api/', include('apps.questions.urls')),
]
