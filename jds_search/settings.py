import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "jds-search-secret-key-change-in-production")

DEBUG = os.environ.get("DJANGO_DEBUG", "True").lower() in ("true", "1", "yes")

BASE_DOMAIN = os.environ.get("BASE_DOMAIN", "jds-search.de")

# Optional live web search. Without a key JDS keeps using its local index.
WEB_SEARCH_PROVIDER = os.environ.get("WEB_SEARCH_PROVIDER", "brave").lower()
BRAVE_SEARCH_API_KEY = os.environ.get("BRAVE_SEARCH_API_KEY", "")
BRAVE_SEARCH_ENDPOINT = os.environ.get(
    "BRAVE_SEARCH_ENDPOINT", "https://api.search.brave.com/res/v1/web/search"
)
BRAVE_SEARCH_COUNTRY = os.environ.get("BRAVE_SEARCH_COUNTRY", "DE")
BRAVE_SEARCH_LANG = os.environ.get("BRAVE_SEARCH_LANG", "de")
EXA_API_KEY = os.environ.get("EXA_API_KEY", "")
EXA_SEARCH_ENDPOINT = os.environ.get("EXA_SEARCH_ENDPOINT", "https://api.exa.ai/search")
WEB_SEARCH_TIMEOUT = int(os.environ.get("WEB_SEARCH_TIMEOUT", "8"))
WEB_SEARCH_CACHE_TTL = int(os.environ.get("WEB_SEARCH_CACHE_TTL", "600"))

# JDAI: any open-source model behind an OpenAI-compatible API.
# Default is a local Ollama; Groq, OpenRouter, vLLM, LM Studio etc. work the same way.
AI_ENABLED = os.environ.get("AI_ENABLED", "True").lower() in ("true", "1", "yes")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "qwen3.5:4b")
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "120"))
AI_MAX_TOKENS = int(os.environ.get("AI_MAX_TOKENS", "900"))
# "none" switches off the slow thinking phase in Ollama. Empty = do not send the option.
AI_REASONING_EFFORT = os.environ.get(
    "AI_REASONING_EFFORT", "none" if ":11434" in AI_BASE_URL else ""
)
AI_RATE_LIMIT_USER = int(os.environ.get("AI_RATE_LIMIT_USER", "120"))
AI_RATE_LIMIT_ANON = int(os.environ.get("AI_RATE_LIMIT_ANON", "30"))

# Without a payment provider, wallet top-ups are play money and only allowed in development.
DEMO_WALLET = os.environ.get("DEMO_WALLET", str(DEBUG)).lower() in ("true", "1", "yes")

# Shared secret for /mail/webhook/?secret=... (empty = webhook accepts every request).
MAIL_WEBHOOK_SECRET = os.environ.get("MAIL_WEBHOOK_SECRET", "")

ALLOWED_HOSTS = ["localhost", "127.0.0.1", ".lvh.me", ".jds-search.de", "*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "search",
    "jdai",
    "mail_app",
    "planner",
    "marketplace",
    "insights",
    "present",
    "notes",
    "api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "core.middleware.SubdomainRoutingMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "jds_search.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.jds_domain",
            ],
        },
    },
]

WSGI_APPLICATION = "jds_search.wsgi.application"

USE_SUPABASE = os.environ.get("USE_SUPABASE", "True").lower() in ("true", "1", "yes")

if USE_SUPABASE:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "postgres",
            "USER": "postgres.bdbhxdpvxevvlzsygabq",
            "PASSWORD": os.environ.get("SUPABASE_DB_PASSWORD", "J2E8L0JDS2025!"),
            "HOST": "aws-0-eu-west-1.pooler.supabase.com",
            "PORT": "6543",
            "OPTIONS": {"sslmode": "require"},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
        }
    }

AUTH_PASSWORD_VALIDATORS = []

# Email SMTP - Fur Entwicklung: Console-Backend, Produktion: SMTP
if DEBUG:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

EMAIL_HOST = os.environ.get("EMAIL_HOST", "smtp.forwardemail.net")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", 587))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@jds-search.de")

LANGUAGE_CODE = "de-de"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/search/"
LOGOUT_REDIRECT_URL = "/"

if not DEBUG:
    CSRF_COOKIE_DOMAIN = ".jds-search.de"
    SESSION_COOKIE_DOMAIN = ".jds-search.de"

CSRF_TRUSTED_ORIGINS = [
    "https://*.jds-search.de", "https://jds-search.de",
    "http://*.lvh.me", "http://lvh.me",
    "http://localhost:8000", "http://127.0.0.1:8000",
]

# Deliberately slow password hashing only costs time in test runs.
if sys.argv[1:2] == ["test"]:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
