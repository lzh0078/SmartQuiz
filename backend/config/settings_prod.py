"""SmartQuiz 正式生产 settings（继承 config.settings，覆盖生产项）。

护栏原则：
- SECRET_KEY 从环境变量 fail-fast，缺失即 KeyError，绝不兜底默认值。
- 不开 HSTS / SSL_REDIRECT（私有 CA + 手机局域网场景，HSTS 会把自己锁死）。
- 数据库路径由 SMARTQUIZ_DB_PATH 指定（默认 <仓库根>/data/db.sqlite3）。
"""
import os

from .settings import *  # noqa: F401,F403

# 生产安全：缺环境变量直接 KeyError，fail-fast
SECRET_KEY = os.environ['SMARTQUIZ_PROD_SECRET_KEY']
DEBUG = False

ALLOWED_HOSTS = [h.strip() for h in os.environ.get(
    'SMARTQUIZ_ALLOWED_HOSTS', '127.0.0.1,localhost').split(',') if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get(
    'SMARTQUIZ_CSRF_TRUSTED_ORIGINS', 'https://127.0.0.1:8443').split(',') if o.strip()]

ROOT_URLCONF = 'config.prod_urls'

# 数据库：正式库在 data/ 下（本阶段只配置路径，不创建库、不迁移）
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR.parent / 'data' / 'db.sqlite3',
        # busy timeout：cron 生成试卷与 Web 请求并发时避免 SQLite database is locked
        'OPTIONS': {'timeout': 20},
    }
}

# 静态资源：WhiteNoise 托管 SPA 静态文件
FRONTEND_DIST = BASE_DIR.parent / 'frontend_dist'
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR.parent / 'collected_static'
WHITENOISE_ROOT = FRONTEND_DIST

# 安全 Cookie（同源 HTTPS）
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# 反向代理（云上 nginx 终止 TLS 后转发到 8443）：让 Django 识别原始 https
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# 6.9.6 安全开关（缺配置时代码按 False 回退，此处显式开启）
ADMIN_LAN_ONLY_ENABLED = os.environ.get('SMARTQUIZ_ADMIN_LAN_ONLY', '0') == '1'
ADMIN_LAN_NETWORKS = tuple(n.strip() for n in os.environ.get(
    'SMARTQUIZ_ADMIN_LAN_NETWORKS', '192.168.1.0/24').split(',') if n.strip())

# 6.9.8-B：这些 Host 的请求必定经过云上 nginx 的 TLS 终结，强制按 HTTPS 处理
FORCE_HTTPS_FOR_PUBLIC_HOSTS = True
PUBLIC_HTTPS_HOSTS = [h.strip() for h in os.environ.get(
    'SMARTQUIZ_PUBLIC_HTTPS_HOSTS', '').split(',') if h.strip()]

# 明确不开 HSTS / SSL_REDIRECT（私有 CA 场景）
SECURE_HSTS_SECONDS = 0
SECURE_SSL_REDIRECT = False

# 中间件顺序：Security → WhiteNoise → 其余保持原序（C4 已验证）
MIDDLEWARE = [
    # 6.9.62 慢请求观测：最外层记录完整耗时（阈值见 settings.SLOW_REQUEST_LOG_MS）
    'apps.questions.slow_request.SlowRequestLogMiddleware',
    'django.middleware.security.SecurityMiddleware',
    # 6.9.6 公网暴露治理：/admin/ 仅内网可达（登录审计见 apps.questions.login_rate）
    'apps.questions.admin_lan_guard.AdminLanOnlyMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # 6.9.8 登录审计：只记录 login_success/login_fail，不计数、不锁 IP、不返回 429
    'apps.questions.login_rate.LoginAuditMiddleware',
]

# 6.9.8 应用层已取消 IP 锁定；抗爆破由 nginx limit_req 承担（见 6.9.8 任务书 §7）

# 6.9.7 安全审计日志：生产显式开启（写 logs/auth_audit.jsonl，600 权限）
AUDIT_LOG_ENABLED = os.environ.get('SMARTQUIZ_AUDIT_LOG', '1') == '1'

# 6.9.25 注册三档开关（默认 invite；open 注册后 is_active=False 需管理员启用）
# 邀请码缺失时代码自动退化为 closed，不会把邀请码回显给前端。
SMARTQUIZ_REGISTRATION_MODE = os.environ.get('SMARTQUIZ_REGISTRATION_MODE', 'invite')
SMARTQUIZ_INVITE_CODE = os.environ.get('SMARTQUIZ_INVITE_CODE', '')
