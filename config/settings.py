"""Django settings for the سوق (Souq) marketplace scaffold.

Local development only: SQLite, DEBUG on, a throwaway SECRET_KEY.
Read the README before running this anywhere real.
"""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import os

from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "django-insecure-dev-only-change-me-before-any-real-deployment"
DEBUG = True
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "market",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# SQLite on purpose so the project runs without PostGIS.
# Swapping in PostGIS later only touches this block (see README).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_USER_MODEL = "market.User"

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Cairo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Business rules (EGP). Change them here, not in the code. ---
PLATFORM_FEE_EGP = Decimal("5.00")     # per order, not per store
DELIVERY_FEE_EGP = Decimal("30.00")    # per order, one rider can collect from up to 3 stores
MAX_STORES_PER_ORDER = 3
STORE_ACCEPT_TIMEOUT_MINUTES = 15      # store must accept its sub-order within this window

# --- Rider dispatch ---
# Offers go out one rider at a time, best ranked first. A rider has this long to
# answer before the trip moves on to the next one; when the list runs out the
# same riders are asked again after the pause, so an order is never left
# without a rider by accident.
RIDER_OFFER_TIMEOUT_SECONDS = 120       # two minutes to accept or decline
RIDER_OFFER_RETRY_SECONDS = 300         # pause before asking the same riders again
#: what an unrated rider is treated as while ranking (so a new rider is not last)
DEFAULT_RIDER_RATING = Decimal("4.00")

# --- Payouts ---
# The weekly job only *prepares* the payout list: a wallet under this amount
# waits for the next week instead of generating a transfer worth less than the
# effort of making it. Paying is still a human step (see README).
SETTLEMENT_MINIMUM_EGP = Decimal("50.00")

# The platform's own account. All buyer money lands here first and is split internally.
PLATFORM_PHONE = "+201000000000"
PLATFORM_DISPLAY_NAME = "سوق"

# --- Auth ---
# JWT (SimpleJWT) is the default: the client is a Flutter app, so a short-lived
# access token plus a long-lived refresh token fits, and validating a request
# costs no database hit. SessionAuthentication stays on so the browsable API and
# the admin keep working in a browser.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Closed by default: every view must opt in to being public.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "DEFAULT_PAGINATION_CLASS": None,
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": False,
    "BLACKLIST_AFTER_ROTATION": False,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# --- Phone login ---
# Development sends no SMS at all: the console backend prints the code to the
# runserver output. Point this at a real backend (market/sms.py) before launch.
SMS_BACKEND = "market.sms.ConsoleSMSBackend"
SMS_BRAND_NAME = "Souq"

OTP_CODE_LENGTH = 6
OTP_TTL_SECONDS = 300            # a code lives 5 minutes
OTP_MAX_ATTEMPTS = 5             # wrong guesses before the code is burned
OTP_RESEND_COOLDOWN_SECONDS = 60  # one code per minute per phone
OTP_MAX_PER_WINDOW = 5           # ... and at most 5 per window per phone
OTP_WINDOW_MINUTES = 60
OTP_AUTO_CREATE_USERS = True     # first successful login creates a buyer account

# --- Payments ---
# Online payment is the only path by default. Cash on delivery stays in the
# code for a pilot, but has to be switched on deliberately.
DEFAULT_PAYMENT_METHOD = "card"
ALLOW_CASH_ON_DELIVERY = False

# --- Payment gateway ---
# "fake" runs the whole flow with no account and no network, "manual" is an
# admin marking an order paid by hand, "paymob" is the real one and refuses to
# work until the four keys below are filled in.
PAYMENT_PROVIDER = "fake"
FAKE_PAYMENT_SECRET = "dev-fake-secret-change-me"
PAYMOB_API_KEY = ""
PAYMOB_INTEGRATION_ID = ""
PAYMOB_IFRAME_ID = ""
PAYMOB_HMAC_SECRET = ""
#: the public base the gateway should call back on, e.g. https://souq.example
PAYMENT_WEBHOOK_BASE_URL = ""

# --- Verification documents ---
# A seller or a rider uploads one document (a police clearance, a commercial
# register). It is written to a directory outside the web root and outside
# MEDIA_ROOT, has no public URL, and is only readable through an admin-only
# endpoint. Seven days after the account is verified the file is deleted by
# `python manage.py purge_verification_documents`; the row keeps the metadata.
# Nothing runs that command automatically: schedule it (cron, systemd timer).
VERIFICATION_DOCS_ROOT = BASE_DIR / "private_verification_docs"
VERIFICATION_DOCUMENT_MAX_BYTES = 5 * 1024 * 1024
VERIFICATION_DOCUMENT_RETENTION_DAYS = 7
# Rider photos are private too: shown to the buyer and the seller of a live
# order through an authenticated endpoint, never as a public URL.
RIDER_PHOTOS_ROOT = BASE_DIR / "private_rider_photos"
RIDER_PHOTO_MAX_BYTES = 3 * 1024 * 1024

# --- Background jobs (Celery + Redis) ---
# The worker runs the jobs, beat decides when. Both read this file, so the
# schedule lives with the rest of the business rules and not in a crontab
# somebody has to remember on the server.
#
#   celery -A config worker -l info
#   celery -A config beat -l info
#
# Redis is the broker and the result store; nothing else is needed. Point these
# at a real Redis with the environment when it is not on localhost.
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", CELERY_BROKER_URL)
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TIME_LIMIT = 60 * 5
CELERY_TASK_SOFT_TIME_LIMIT = 60 * 4
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_DEFAULT_QUEUE = "souq"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
#: tests and one-off runs can set CELERY_TASK_ALWAYS_EAGER=1 to run in-process
CELERY_TASK_ALWAYS_EAGER = os.environ.get("CELERY_TASK_ALWAYS_EAGER", "") == "1"
CELERY_TASK_EAGER_PROPAGATES = True

CELERY_BEAT_SCHEDULE = {
    # an offer only lives two minutes, so this is the heartbeat of dispatch
    "dispatch-riders": {
        "task": "market.dispatch_riders",
        "schedule": 60.0,
    },
    # a store has 15 minutes to accept; this refunds the slices that did not
    "expire-sub-orders": {
        "task": "market.expire_sub_orders",
        "schedule": 60.0,
    },
    "purge-otps": {
        "task": "market.purge_otps",
        "schedule": crontab(hour=3, minute=15),
    },
    "purge-verification-documents": {
        "task": "market.purge_verification_documents",
        "schedule": crontab(hour=3, minute=30),
    },
    # the weekly payout list, Friday morning before the weekend
    "prepare-settlements": {
        "task": "market.prepare_settlements",
        "schedule": crontab(day_of_week=5, hour=2, minute=0),
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "[{asctime}] {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "loggers": {"market": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}
