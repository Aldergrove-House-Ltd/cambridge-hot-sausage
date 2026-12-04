from pathlib import Path

from decouple import config, Csv

BASE_DIR = Path(__file__).resolve().parent.parent

# ── Security ────────────────────────────────────────────────────

SECRET_KEY = config("SECRET_KEY")
DEBUG = config("DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="", cast=Csv())

# ── Apps ────────────────────────────────────────────────────────

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "storages",
    "rest_framework",
    "django_filters",
    "corsheaders",
    "mptt",
    # Local
    "shop.apps.ShopConfig",
    "orders.apps.OrdersConfig",
    "contact.apps.ContactConfig",
    "newsletter.apps.NewsletterConfig",
    "events.apps.EventsConfig",
    "authentication.apps.AuthenticationConfig",
    "reviews.apps.ReviewsConfig",
    "gallery.apps.GalleryConfig",
]

# ── Middleware ───────────────────────────────────────────────────

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# ── URL / WSGI ──────────────────────────────────────────────────

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# ── Templates ───────────────────────────────────────────────────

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
            ],
        },
    },
]

# ── Database ────────────────────────────────────────────────────
# SQLite for dev, PostgreSQL for prod.

_database_url = config("DATABASE_URL", default="")

if _database_url:
    # Production: parse DATABASE_URL for PostgreSQL
    import re

    _m = re.match(
        r"postgres(?:ql)?://(?P<user>[^:]+):(?P<pass>[^@]+)@(?P<host>[^:]+):(?P<port>\d+)/(?P<name>.+)",
        _database_url,
    )
    if not _m:
        raise ValueError("DATABASE_URL must be postgres://user:pass@host:port/dbname")

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _m.group("name"),
            "USER": _m.group("user"),
            "PASSWORD": _m.group("pass"),
            "HOST": _m.group("host"),
            "PORT": _m.group("port"),
            "CONN_MAX_AGE": 600,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {"connect_timeout": 5},
        }
    }
else:
    _sqlite_path = config("SQLITE_PATH", default="")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": _sqlite_path if _sqlite_path else BASE_DIR / "db.sqlite3",
            "OPTIONS": {
                # gunicorn runs several workers against one SQLite file, and
                # SQLite ignores SELECT ... FOR UPDATE. BEGIN IMMEDIATE takes
                # the write lock when a transaction starts, so stock and slot
                # checks inside transaction.atomic() cannot interleave.
                "transaction_mode": "IMMEDIATE",
                # Wait for the lock instead of failing with "database is locked".
                "timeout": 20,
                # WAL lets readers carry on while a writer holds the lock.
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            },
        }
    }

# ── Cache ───────────────────────────────────────────────────────
# LocMemCache for dev, Redis for prod.

_redis_url = config("REDIS_URL", default="")

if _redis_url:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": _redis_url,
            "OPTIONS": {
                "CLIENT_CLASS": "django_redis.client.DefaultClient",
            },
            "KEY_PREFIX": "chs",
            "TIMEOUT": 60 * 15,  # 15 minutes default
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "chs-dev",
            "TIMEOUT": 60 * 15,
        }
    }

# ── Password validation ────────────────────────────────────────

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ── Internationalization ────────────────────────────────────────

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ── Static & Media ──────────────────────────────────────────────

STATIC_URL = "static/"
STATIC_ROOT = config("STATIC_ROOT", default=str(BASE_DIR / "staticfiles"))

MEDIA_URL = "media/"
MEDIA_ROOT = config("MEDIA_ROOT", default=str(BASE_DIR / "media"))

# ── Storages ────────────────────────────────────────────────────
# Static: whitenoise with compressed manifest storage (prod-safe, cache-busting).
# Default (media): local FileSystemStorage; swapped to S3 if BUCKET_ENDPOINT is set.

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

_bucket_endpoint = config("BUCKET_ENDPOINT", default="")

if _bucket_endpoint:
    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
        "OPTIONS": {
            "endpoint_url": _bucket_endpoint,
            "access_key": config("BUCKET_ACCESS_KEY"),
            "secret_key": config("BUCKET_SECRET_KEY"),
            "bucket_name": config("BUCKET_NAME"),
            "default_acl": "private",
            "querystring_auth": True,
            "querystring_expire": 3600,
            "file_overwrite": False,
        },
    }

# ── Default primary key ────────────────────────────────────────

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── CORS ────────────────────────────────────────────────────────

CORS_ALLOWED_ORIGINS = config("CORS_ALLOWED_ORIGINS", default="", cast=Csv())
CORS_ALLOW_CREDENTIALS = True

if any(o.strip() == "*" for o in CORS_ALLOWED_ORIGINS):
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured(
        "CORS_ALLOWED_ORIGINS cannot contain '*' while CORS_ALLOW_CREDENTIALS=True."
    )

# ── Django REST Framework ───────────────────────────────────────

REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 24,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    # The anon throttle exempts server-side rendering requests that carry
    # INTERNAL_API_TOKEN (see config/throttling.py): every SSR fetch comes
    # from the one Next.js server address and would otherwise share a
    # single anonymous bucket for all visitors.
    "DEFAULT_THROTTLE_CLASSES": [
        "config.throttling.AnonThrottle",
        "config.throttling.UserThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": config("THROTTLE_ANON", default="60/minute"),
        "user": config("THROTTLE_USER", default="120/minute"),
        "google_reviews": config("THROTTLE_GOOGLE_REVIEWS", default="30/minute"),
        # Public write endpoints.
        "contact": config("THROTTLE_CONTACT", default="10/hour"),
        "newsletter": config("THROTTLE_NEWSLETTER", default="20/hour"),
        "product_review": config("THROTTLE_PRODUCT_REVIEW", default="10/hour"),
        "checkout": config("THROTTLE_CHECKOUT", default="30/hour"),
        "events_hold": config("THROTTLE_EVENTS_HOLD", default="5/minute"),
        "events_book": config("THROTTLE_EVENTS_BOOK", default="20/hour"),
        "events_price": config("THROTTLE_EVENTS_PRICE", default="30/minute"),
        # Staff login, per client address and per username.
        "login": config("THROTTLE_LOGIN", default="5/minute"),
        "login_username": config("THROTTLE_LOGIN_USERNAME", default="10/minute"),
    },
    # Client address used by every throttle. DRF reads the last
    # NUM_PROXIES entries of X-Forwarded-For; when it is unset it keys on
    # the whole header, which a client can change on every request to get
    # a fresh bucket. Set TRUSTED_PROXY_COUNT to the number of proxies that
    # append to X-Forwarded-For in front of Django (1 for one edge proxy).
    "NUM_PROXIES": config("TRUSTED_PROXY_COUNT", default=1, cast=int),
    # Public endpoints are the default and never need DRF to touch the
    # Django session. Admin viewsets opt into SessionAuthentication
    # explicitly, which also opts them into DRF's CSRF enforcement.
    # Keeping SessionAuthentication global causes an admin session
    # cookie (in the same browser) to force CSRF on every public POST.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
}

# ── Session & CSRF ──────────────────────────────────────────────

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = config("CSRF_TRUSTED_ORIGINS", default="http://localhost:3000", cast=Csv())

# ── Stripe ──────────────────────────────────────────────────────

STRIPE_SECRET_KEY = config("STRIPE_SECRET_KEY", default="")
STRIPE_WEBHOOK_SECRET = config("STRIPE_WEBHOOK_SECRET", default="")
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:3000")

# Shared secret the Next.js server sends as X-Internal-Token on its
# server-side GET requests, so page renders are not rate-limited as one
# anonymous client. Leave empty to disable the exemption.
INTERNAL_API_TOKEN = config("INTERNAL_API_TOKEN", default="")

# ── Geocoding (event bookings) ─────────────────────────────────

NOMINATIM_URL = config("NOMINATIM_URL", default="https://nominatim.openstreetmap.org/reverse")

# ── Google reviews (Places API) ─────────────────────────────────

GOOGLE_PLACES_API_KEY = config("GOOGLE_PLACES_API_KEY", default="")
# Base URL of Place Details (New); only changed to point tests at a stub.
GOOGLE_PLACES_DETAILS_URL = config("GOOGLE_PLACES_DETAILS_URL", default="https://places.googleapis.com/v1/places")
# The Fitzroy Street barrow's Google listing. Place IDs may be stored
# indefinitely under Google's terms (review content may not — see reviews/google.py).
# (`or` also covers the variable being set but empty, e.g. by docker compose.)
GOOGLE_PLACE_ID = config("GOOGLE_PLACE_ID", default="") or "ChIJq5PzhJFw2EcRee37KSu0yDI"
# How often Google is actually called (default 6 h, roughly 120 calls a month).
GOOGLE_REVIEWS_CACHE_SECONDS = config("GOOGLE_REVIEWS_CACHE_SECONDS", default=6 * 60 * 60, cast=int)
# Last good result, served while Google fails or the monthly cap is reached.
GOOGLE_REVIEWS_STALE_SECONDS = config("GOOGLE_REVIEWS_STALE_SECONDS", default=48 * 60 * 60, cast=int)
# Hard ceiling on billed Place Details calls per month (the free tier is
# about 1,000). Dev gets less: runserver restarts clear its in-memory cache.
GOOGLE_PLACES_MONTHLY_CAP = config("GOOGLE_PLACES_MONTHLY_CAP", default=100 if DEBUG else 600, cast=int)

# ── Security hardening (prod only) ─────────────────────────────

if not DEBUG:
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    # SSL redirect disabled — Railway/Vercel handle SSL at the proxy level.
    # Enabling this causes infinite redirect loops behind reverse proxies.
    SECURE_SSL_REDIRECT = False
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
