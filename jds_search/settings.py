import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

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
# Tavily: 1,000 free searches a month without a credit card.
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
EXA_API_KEY = os.environ.get("EXA_API_KEY", "")
EXA_SEARCH_ENDPOINT = os.environ.get("EXA_SEARCH_ENDPOINT", "https://api.exa.ai/search")
WEB_SEARCH_TIMEOUT = int(os.environ.get("WEB_SEARCH_TIMEOUT", "8"))
WEB_SEARCH_CACHE_TTL = int(os.environ.get("WEB_SEARCH_CACHE_TTL", "21600"))

# Google: results on the search page (ID of a Programmable Search Engine, max. 50 domains)
# and the ownership code from Search Console.
GOOGLE_CSE_ID = os.environ.get("GOOGLE_CSE_ID", "").strip()
INSIGHTS_SITE_KEY = os.environ.get("INSIGHTS_SITE_KEY", "").strip()
GOOGLE_SITE_VERIFICATION = os.environ.get("GOOGLE_SITE_VERIFICATION", "").strip()
# Timetables in Maps: address of a MOTIS server, e.g. https://api.transitous.org. Transitous is free for
# open-source, non-commercial projects only; ask them first or run your own server. Empty: links to providers.
TRANSIT_API_URL = os.environ.get("TRANSIT_API_URL", "").strip().rstrip("/")

# Free hosted open-source models. A key is enough; JDAI tries them in this order,
# then the server in AI_BASE_URL (a remote one is tried first).
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_BASE_URL = os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_MODELS = os.environ.get("GROQ_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
OPENROUTER_BASE_URL = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODELS = os.environ.get(
    "OPENROUTER_MODELS", "google/gemma-4-31b-it:free,z-ai/glm-5.3:free,openrouter/free"
)

# JDAI: any open-source model behind an OpenAI-compatible API.
# Default is a local Ollama; Groq, OpenRouter, vLLM, LM Studio etc. work the same way.
AI_ENABLED = os.environ.get("AI_ENABLED", "True").lower() in ("true", "1", "yes")
AI_BASE_URL = (os.environ.get("AI_BASE_URL") or "http://127.0.0.1:11434/v1").rstrip("/")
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

# Confirming logins and password resets in the Joel Digitals app (SSO client in the admin of joel-digitals.de).
JOEL_DIGITALS_URL = os.environ.get("JOEL_DIGITALS_URL", "https://joel-digitals.de").rstrip("/")
JOEL_DIGITALS_CLIENT_ID = os.environ.get("JOEL_DIGITALS_CLIENT_ID", "").strip()
JOEL_DIGITALS_CLIENT_SECRET = os.environ.get("JOEL_DIGITALS_CLIENT_SECRET", "").strip()

# Shared secret for /mail/webhook/?secret=... (empty = webhook accepts every request).
MAIL_WEBHOOK_SECRET = os.environ.get("MAIL_WEBHOOK_SECRET", "")

def _pkce_required(client_id):
    from core.oauth import pkce_required  # needs the loaded apps

    return pkce_required(client_id)


# "Mit JDS anmelden" for other websites (core/oauth.py)
OAUTH2_PROVIDER = {
    "SCOPES": {
        "profile": "Deinen Benutzernamen und Anzeigenamen",
        "email": "Deine JDS-Mailadresse",
    },
    "DEFAULT_SCOPES": ["profile"],
    "PKCE_REQUIRED": _pkce_required,
    "ACCESS_TOKEN_EXPIRE_SECONDS": 3600,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 30 * 24 * 3600,
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 120,
    # Ask once, not on every login.
    "REQUEST_APPROVAL_PROMPT": "auto",
}

ALLOWED_HOSTS = ["localhost", "127.0.0.1", ".lvh.me", ".jds-search.de", "*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "oauth2_provider",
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

# Sign-in pages move to this subdomain (e.g. auth.jds-search.de). Needs the shared cookies, so DJANGO_DEBUG=False.
AUTH_HOST = "" if DEBUG else (
    os.environ.get("AUTH_HOST", "").strip().lower() or (f"auth.{BASE_DOMAIN}" if os.environ.get("RENDER") else ""))

# Tabs, app menu and tiles lead to these subdomains: names like "mail,maps", "*" for all, empty for none.
# Also needs the shared cookies, otherwise visitors would be signed out on the way.
SUBDOMAIN_LINKS = set() if DEBUG else {
    name.strip().lower() for name in os.environ.get("SUBDOMAIN_LINKS", "*").split(",") if name.strip()}

# Services that live on the main domain instead, names like "search,news". Only subdomains go through the Cloudflare
# worker, and its free plan ends at 100,000 requests a day.
MAIN_SERVICES = set() if DEBUG else {
    name.strip().lower() for name in os.environ.get("MAIN_SERVICES", "search").split(",") if name.strip()}

# The Cloudflare worker (cloudflare/seite/_worker.js) proves with this key that it names the real host and visitor.
JDS_PROXY_KEY = os.environ.get("JDS_PROXY_KEY", "").strip()

MIDDLEWARE = [
    "core.middleware.CrawlerMiddleware",
    "core.middleware.CloudflareMiddleware",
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
                "core.context_processors.seo",
                "core.context_processors.web_app",
                "core.context_processors.app_bar",
            ],
        },
    },
]

WSGI_APPLICATION = "jds_search.wsgi.application"

USE_SUPABASE = os.environ.get("USE_SUPABASE", "True").lower() in ("true", "1", "yes")
if sys.argv[1:2] == ["test"]:
    USE_SUPABASE = False  # tests never touch the real database server

if USE_SUPABASE:
    # Format: postgresql://USER:PASSWORT@HOST:PORT/DATENBANK
    db_url = urlsplit(os.environ.get("DATABASE_URL", "").strip())
    if db_url.scheme not in ("postgres", "postgresql") or not (db_url.hostname and db_url.password):
        raise ImproperlyConfigured(
            "DATABASE_URL fehlt oder ist unvollständig. In .env oder bei Render setzen, "
            "oder USE_SUPABASE=False für die lokale SQLite-Datei."
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(db_url.path.lstrip("/")) or "postgres",
            "USER": unquote(db_url.username or ""),
            "PASSWORD": unquote(db_url.password),
            "HOST": db_url.hostname,
            "PORT": str(db_url.port or 5432),
            "OPTIONS": {"sslmode": "require"},
            # A new encrypted connection takes several round trips, so keep it for the next request.
            "CONN_MAX_AGE": int(os.environ.get("CONN_MAX_AGE", "600")),
            "CONN_HEALTH_CHECKS": True,
            # Supabase's pooler (port 6543) hands every transaction to a different session.
            "DISABLE_SERVER_SIDE_CURSORS": True,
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
PASSWORD_HASHERS = [
    "core.hashers.SteadyPBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

# Mail to other providers: by HTTPS with Resend (works everywhere) or by SMTP (Render blocks it on the free plan).
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
# SMTP2GO: free for 1000 mails a month and 200 a day, also by HTTPS. MAIL_SENDERS names who may send with it besides
# admins: user names, or "*" for everyone with a JDS address.
SMTP2GO_API_KEY = os.environ.get("SMTP2GO_API_KEY", "").strip()
MAIL_SENDERS = {name.strip().lower() for name in os.environ.get("MAIL_SENDERS", "").split(",") if name.strip()}
EMAIL_HOST = os.environ.get("EMAIL_HOST", "smtp.forwardemail.net")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", 587))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = f"django.core.mail.backends.{'smtp' if EMAIL_HOST_USER else 'console'}.EmailBackend"
# Mailboxes of other providers (mail_app/accounts.py). The key encrypts the stored access data; never change it later.
MAIL_ACCOUNT_KEY = os.environ.get("MAIL_ACCOUNT_KEY", "").strip()
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
# Render blocks SMTP on the free plan. Set MAIL_SMTP=True there after switching to a paid plan.
MAIL_SMTP = os.environ.get("MAIL_SMTP", str(not os.environ.get("RENDER"))).lower() in ("true", "1", "yes")
MAIL_DAILY_LIMIT = int(os.environ.get("MAIL_DAILY_LIMIT", 50))  # external mails per user
MAIL_SHARED_LIMIT = int(os.environ.get("MAIL_SHARED_LIMIT", 10))  # per day and user, if all share one SMTP2GO account
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@jds-search.de")

LANGUAGE_CODE = "de-de"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "core.static_storage.VersionedStaticFilesStorage"},
}
# Render sets both variables. Without them (development) browsers always ask for the current file.
STATIC_VERSION = os.environ.get("RENDER_GIT_COMMIT", "")[:8]
if os.environ.get("RENDER"):
    # Render sets this header itself, so visitors cannot forge it.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # One address for all subdomains: past the Cloudflare worker, and browsers load every file only once.
    STATIC_URL = f"https://{BASE_DOMAIN}/static/"
    WHITENOISE_AUTOREFRESH = False
    WHITENOISE_USE_FINDERS = True
    WHITENOISE_MAX_AGE = 86400 if STATIC_VERSION else 60

    def WHITENOISE_ADD_HEADERS_FUNCTION(headers, path, url):
        """Browsers show the stored file at once and look for a new one afterwards."""
        headers["Cache-Control"] = f"public, max-age={WHITENOISE_MAX_AGE}, stale-while-revalidate=2592000"


# Without this Django stays silent about crashes as soon as DEBUG is off.
if not DEBUG:
    LOGGING = {
        "version": 1, "disable_existing_loggers": False,
        "handlers": {"stderr": {"class": "logging.StreamHandler"}},
        "loggers": {"django.request": {"handlers": ["stderr"], "level": "ERROR", "propagate": False}},
    }

# The free plan of Render stops the server after 15 minutes without a visit; the next visitor waits almost a minute.
KEEP_AWAKE_URL = os.environ.get("RENDER_EXTERNAL_URL", "") if os.environ.get("KEEP_AWAKE", "True").lower() in ("true", "1", "yes") else ""

# Keep the data the search works on in memory (search/snapshot.py).
SEARCH_SNAPSHOTS = sys.argv[1:2] != ["test"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/search/"
LOGOUT_REDIRECT_URL = "/"

if not DEBUG:
    CSRF_COOKIE_DOMAIN = ".jds-search.de"
    SESSION_COOKIE_DOMAIN = ".jds-search.de"
else:
    # Browsers share cookies between all ports of localhost. Own names keep other
    # Django projects running there from logging JDS users out.
    SESSION_COOKIE_NAME = "jds_sessionid"
    CSRF_COOKIE_NAME = "jds_csrftoken"

# OpenStreetMap blocks map tiles without a referrer. Other sites only see the domain, not the page.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

CSRF_TRUSTED_ORIGINS = [
    "https://*.jds-search.de", "https://jds-search.de",
    "http://*.lvh.me", "http://lvh.me",
    "http://localhost:8000", "http://127.0.0.1:8000",
]

# Tests must not use real accounts, and slow password hashing only costs time there.
if sys.argv[1:2] == ["test"]:
    GROQ_API_KEY = OPENROUTER_API_KEY = TAVILY_API_KEY = BRAVE_SEARCH_API_KEY = EXA_API_KEY = ""
    JOEL_DIGITALS_CLIENT_ID = JOEL_DIGITALS_CLIENT_SECRET = ""
    SMTP2GO_API_KEY = RESEND_API_KEY = EMAIL_HOST_USER = MAIL_ACCOUNT_KEY = GOOGLE_CLIENT_ID = GOOGLE_CLIENT_SECRET = ""
    INSIGHTS_SITE_KEY = GOOGLE_CSE_ID = GOOGLE_SITE_VERIFICATION = ""
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
