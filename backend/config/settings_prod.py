"""Production settings for SmartQuiz.

Everything deployment-specific comes from environment variables, so no host
name, IP address or absolute path is hard-coded in this repository.

Required:
    SMARTQUIZ_PROD_SECRET_KEY   Django SECRET_KEY (fail-fast if missing)

Optional (all have neutral defaults):
    SMARTQUIZ_ALLOWED_HOSTS             comma separated, default "127.0.0.1,localhost"
    SMARTQUIZ_CSRF_TRUSTED_ORIGINS      comma separated, default "https://127.0.0.1:8443"
    SMARTQUIZ_PUBLIC_HTTPS_HOSTS        hosts whose traffic is TLS-terminated by an
                                        upstream proxy; requests are forced to HTTPS
    SMARTQUIZ_ADMIN_LAN_ONLY            1 to restrict /admin/ to the LAN
    SMARTQUIZ_ADMIN_LAN_NETWORKS        CIDR list for /admin/ (default 192.168.1.0/24)
    SMARTQUIZ_DB_PATH                   SQLite file path (default <repo>/data/db.sqlite3)
"""
import os

from .settings import *  # noqa: F401,F403


def _csv(name, default=''):
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(',') if item.strip()]


# Fail fast: never fall back to a default secret in production.
SECRET_KEY = os.environ['SMARTQUIZ_PROD_SECRET_KEY']
DEBUG = False

ALLOWED_HOSTS = _csv('SMARTQUIZ_ALLOWED_HOSTS', '127.0.0.1,localhost')
CSRF_TRUSTED_ORIGINS = _csv('SMARTQUIZ_CSRF_TRUSTED_ORIGINS', 'https://127.0.0.1:8443')

ROOT_URLCONF = 'config.prod_urls'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.environ.get('SMARTQUIZ_DB_PATH', str(BASE_DIR.parent / 'data' / 'db.sqlite3')),
        # busy timeout: the cron paper generator and web requests share one SQLite file
        'OPTIONS': {'timeout': 20},
    }
}

# Static assets: WhiteNoise serves the built SPA from frontend_dist/
FRONTEND_DIST = BASE_DIR.parent / 'frontend_dist'
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR.parent / 'collected_static'
WHITENOISE_ROOT = FRONTEND_DIST

# Cookies / security headers (same-origin HTTPS)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# Behind a TLS-terminating reverse proxy
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# /admin/ can be restricted to the LAN (public traffic is rejected with 403)
ADMIN_LAN_ONLY_ENABLED = os.environ.get('SMARTQUIZ_ADMIN_LAN_ONLY', '0') == '1'
ADMIN_LAN_NETWORKS = tuple(_csv('SMARTQUIZ_ADMIN_LAN_NETWORKS', '192.168.1.0/24'))

# Hosts that always arrive through the TLS-terminating proxy
FORCE_HTTPS_FOR_PUBLIC_HOSTS = True
PUBLIC_HTTPS_HOSTS = _csv('SMARTQUIZ_PUBLIC_HTTPS_HOSTS')

# No HSTS / SSL redirect by default: this project is often served on a LAN with a
# private CA, where HSTS would lock the browser out.
SECURE_HSTS_SECONDS = 0
SECURE_SSL_REDIRECT = False

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'apps.questions.admin_lan_guard.AdminLanOnlyMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # Audit-only login logging: records success/failure, never locks an IP
    'apps.questions.login_rate.LoginAuditMiddleware',
]

AUDIT_LOG_ENABLED = os.environ.get('SMARTQUIZ_AUDIT_LOG', '1') == '1'
