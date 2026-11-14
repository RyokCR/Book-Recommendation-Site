import os
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent

# Local development: KEY=value lines from .env.local (git-ignored). Real env vars win.
_env_file = BASE_DIR / ".env.local"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _key, _sep, _value = _line.strip().partition("=")
        if _sep and not _key.startswith("#"):
            os.environ.setdefault(_key.strip(), _value.strip().strip("\"'"))

DEBUG = os.environ.get("DEBUG") == "1"
SECRET_KEY = os.environ.get("SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY must be set (or DEBUG=1 for local development)")

ALLOWED_HOSTS = [".onrender.com", "localhost", "127.0.0.1", *filter(None, os.environ.get("ALLOWED_HOSTS", "").split(","))]

INSTALLED_APPS = [
    "django.contrib.postgres",
    "django.contrib.staticfiles",
    "books",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

# Supabase: use the pooler URL (transaction mode, port 6543) with ?sslmode=require.
# Local default: the Docker pgvector container from the README.
_db = urlparse(os.environ.get("DATABASE_URL", "postgres://postgres:postgres@localhost:5432/books"))
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _db.path.lstrip("/"),
        "USER": _db.username,
        "PASSWORD": _db.password,
        "HOST": _db.hostname,
        "PORT": _db.port or 5432,
        "OPTIONS": dict(parse_qsl(_db.query)),
        "CONN_MAX_AGE": 60,  # reuse connections across requests; saves a TLS handshake to Supabase
        "CONN_HEALTH_CHECKS": True,
        "DISABLE_SERVER_SIDE_CURSORS": True,  # required by the pooler's transaction mode
    }
}

RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", 10))  # per IP, recommendation requests (NFR-4)

# LLM explanations (system-design §5). Any OpenAI-compatible chat completions endpoint works (NFR-10).
# The account ID in the default URL isn't secret; the API key is (env only, NFR-5).
LLM_BASE_URL = os.environ.get(
    "LLM_BASE_URL", "https://api.cloudflare.com/client/v4/accounts/bc67718b86189a383136775291e9dcd3/ai/v1"
)
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "@cf/openai/gpt-oss-120b")
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", 15))
LLM_DAILY_NEURON_QUOTA = int(os.environ.get("LLM_DAILY_NEURON_QUOTA", 9000))  # per UTC day; free plan: 10,000 (§5.1)
PROMPT_VERSION = "v1"  # AI-4: bump when explain.SYSTEM_PROMPT or the BOOK DATA format changes

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # filled by collectstatic in the Render build, served by WhiteNoise
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # The manifest only exists after collectstatic, so local runs and tests use plain storage.
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    CSRF_COOKIE_SECURE = True
