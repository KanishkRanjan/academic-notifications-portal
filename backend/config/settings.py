import os
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR.parent / ".env", override=False)
DEBUG = os.environ.get("DEBUG", "0") == "1"
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    raise RuntimeError("Set SECRET_KEY; development scripts generate a local key.")
ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "portal",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "portal.middleware.PrivateCacheMiddleware",
    "portal.limits.LimitMiddleware",
    "portal.middleware.MessageSizeMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
u = urlparse(os.environ.get("DATABASE_URL", "postgresql://localhost:55482/academic_portal"))
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": u.path.lstrip("/"),
        "USER": u.username or "",
        "PASSWORD": u.password or "",
        "HOST": u.hostname or "localhost",
        "PORT": u.port or 5432,
        # A thread keeps its connection, and asks whether it still works before using it again.
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            **{
                k: v[-1]
                for k, v in parse_qs(u.query).items()
                if k in {"sslmode", "sslrootcert", "connect_timeout"}
            },
            # Compiling a long query before running it took a report from 0.06 to 4 seconds on the demo server.
            "options": "-c jit=off",
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR.parent / ".runtime" / "static"
UPLOAD_S3_BUCKET = os.environ.get("UPLOAD_S3_BUCKET", "")
UPLOAD_S3_REGION = os.environ.get("UPLOAD_S3_REGION") or os.environ.get("AWS_DEFAULT_REGION") or None
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_TRUSTED_ORIGINS = os.environ.get(
    "CSRF_TRUSTED_ORIGINS", "http://localhost:3100,http://127.0.0.1:3100"
).split(",")
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "SAMEORIGIN"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "portal.api_errors.exception_handler",
}
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.filebased.EmailBackend")
EMAIL_FILE_PATH = BASE_DIR.parent / ".runtime" / "mail"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "1025"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = 15  # seconds, or a mail server that says nothing would hold up every other job
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "0") == "1"
EMAIL_SES_REGION = os.environ.get("EMAIL_SES_REGION") or UPLOAD_S3_REGION
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "Campus <portal@example.invalid>")
MEET_CLIENT_ID = os.environ.get("MEET_CLIENT_ID", "")
MEET_CLIENT_SECRET = os.environ.get("MEET_CLIENT_SECRET", "")
MEET_TOKEN_KEY = os.environ.get("MEET_TOKEN_KEY", "")
MEET_REDIRECT_URI = os.environ.get("MEET_REDIRECT_URI", "")
UPLOAD_SCAN_COMMAND = os.environ.get("UPLOAD_SCAN_COMMAND", "")
# The largest message, refused before it is read: from a visitor, from someone signed in, and with files.
MESSAGE_LIMITS = {"visitor": 64 * 1024, "signed_in": 2 * 1024 * 1024, "files": 22 * 1024 * 1024}
DATA_UPLOAD_MAX_MEMORY_SIZE = MESSAGE_LIMITS["signed_in"]
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
FILE_UPLOAD_TEMP_DIR = os.environ.get("TMPDIR", str(BASE_DIR.parent / ".runtime" / "tmp"))

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "0") == "1"
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Academic date ranges follow the college calendar, independently of UTC storage.
ACADEMIC_TIME_ZONE = os.environ.get("ACADEMIC_TIME_ZONE", "Asia/Kolkata")
# Google Calendar sync (docs/CALENDAR.md). Off unless all three are set.
GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE = os.environ.get("GOOGLE_CALENDAR_SERVICE_ACCOUNT_FILE", "")
GOOGLE_CALENDAR_OWNER = os.environ.get("GOOGLE_CALENDAR_OWNER", "")
GOOGLE_CALENDAR_DOMAIN = os.environ.get("GOOGLE_CALENDAR_DOMAIN", "")

# Phone notifications (docs/OPERATIONS.md). Off unless both are set.
PUSH_PRIVATE_KEY = os.environ.get("PUSH_PRIVATE_KEY", "")
PUSH_CONTACT = os.environ.get("PUSH_CONTACT", "")

# Recovery links use configuration, never the incoming Host header.
ACCOUNT_PUBLIC_ORIGIN = os.environ.get("ACCOUNT_PUBLIC_ORIGIN", "http://127.0.0.1:3100")
PASSWORD_RESET_TIMEOUT = int(os.environ.get("PASSWORD_RESET_TIMEOUT", "3600"))
ACCOUNT_RESET_IP_LIMIT = int(os.environ.get("ACCOUNT_RESET_IP_LIMIT", "100"))
ACCOUNT_RESET_EMAIL_LIMIT = int(os.environ.get("ACCOUNT_RESET_EMAIL_LIMIT", "3"))
ACCOUNT_LOGIN_IP_LIMIT = int(os.environ.get("ACCOUNT_LOGIN_IP_LIMIT", "200"))
ACCOUNT_LOGIN_USER_LIMIT = int(os.environ.get("ACCOUNT_LOGIN_USER_LIMIT", "10"))
ACCOUNT_LOGIN_NAME_LIMIT = int(os.environ.get("ACCOUNT_LOGIN_NAME_LIMIT", "50"))
ACCOUNT_RESET_LINK_LIMIT = int(os.environ.get("ACCOUNT_RESET_LINK_LIMIT", "200"))
# Requests a minute, for each person or, for visitors and Google sign-in, for each address. A quarter of
# them may come at once, but always ten. Each worker counts by itself. 0 turns one off. See portal/limits.py.
REQUEST_LIMITS = {
    kind: int(os.environ.get(f"LIMIT_{kind.upper()}", a_minute))
    for kind, a_minute in {
        "read": 240,
        "save": 60,
        "download": 10,
        "visitor": 3000,
        "google": 600,
    }.items()
}
# How long the lists that everybody reads are kept in memory, see portal/shared.py. 0 turns it off.
SHARED_SECONDS = int(os.environ.get("SHARED_SECONDS", "15"))
TEST_RUNNER = "config.testing.Runner"
# Only behind a gateway that replaces X-Client-Address, such as deploy/Caddyfile.
TRUST_CLIENT_ADDRESS = os.environ.get("TRUST_CLIENT_ADDRESS", "0") == "1"

ANONYMOUS_VIEWS_ENABLED = os.environ.get("ANONYMOUS_VIEWS_ENABLED", "1") == "1"

MEET_ALLOWED_DOMAIN = os.environ.get("MEET_ALLOWED_DOMAIN", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "google_callback": {"()": "portal.logging.GoogleCallbackFilter"},
        "live": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "formatters": {"crash": {"()": "portal.logging.CrashFormatter"}},
    "handlers": {
        "portal_console": {"class": "logging.StreamHandler", "filters": ["google_callback"]},
        "crash": {
            "class": "logging.StreamHandler",
            "level": "ERROR",
            "filters": ["live"],
            "formatter": "crash",
        },
    },
    "loggers": {
        "django.server": {"handlers": ["portal_console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["crash"]},
        "portal.limits": {"handlers": ["portal_console"], "level": "WARNING", "propagate": False},
    },
}

UPLOAD_SCAN_TIMEOUT = int(os.environ.get("UPLOAD_SCAN_TIMEOUT", "60"))

GOOGLE_SIGNIN_CLIENT_ID = os.environ.get("GOOGLE_SIGNIN_CLIENT_ID", "")
GOOGLE_SIGNIN_CLIENT_SECRET = os.environ.get("GOOGLE_SIGNIN_CLIENT_SECRET", "")
GOOGLE_SIGNIN_REDIRECT_URI = os.environ.get("GOOGLE_SIGNIN_REDIRECT_URI", "")
