"""Production ASGI entry point with pre-flight assertions.

The assertions run *before* Django is imported and fail fast (exit code 2)
instead of silently degrading:

- ``DJANGO_SETTINGS_MODULE`` must be exactly ``config.settings_prod``;
- ``DEBUG`` must be ``False``;
- the SQLite file must live under ``SMARTQUIZ_ROOT`` (guards against pointing a
  production process at a scratch database).

``SMARTQUIZ_ROOT`` defaults to the repository root (two levels above this file).
"""
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get('SMARTQUIZ_ROOT', Path(__file__).resolve().parents[2])).resolve()
EXPECTED_SETTINGS = 'config.settings_prod'
EXPECTED_DB = ROOT / 'data' / 'db.sqlite3'

# --- assertions before any Django import ---
_mod = os.environ.get('DJANGO_SETTINGS_MODULE')
if _mod != EXPECTED_SETTINGS:
    sys.stderr.write('BLOCKED unexpected DJANGO_SETTINGS_MODULE: %r\n' % _mod)
    raise SystemExit(2)

sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT))

from django.conf import settings  # noqa: E402
from django.core.asgi import get_asgi_application  # noqa: E402

if settings.DEBUG is not False:
    sys.stderr.write('BLOCKED DEBUG is not False\n')
    raise SystemExit(2)

_real_db = Path(settings.DATABASES['default']['NAME']).resolve()
if not str(_real_db).startswith(str(ROOT)):
    sys.stderr.write('BLOCKED database outside SMARTQUIZ_ROOT: %s\n' % _real_db)
    raise SystemExit(2)

application = get_asgi_application()
