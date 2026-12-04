"""The anonymous buyer cookie and links back to the storefront.

The buyer cookie ties a browser to the checkouts it started. The success
page must echo it back (so a leaked Stripe session ID shows nothing to
anyone else), and it lets a new checkout from the same browser replace
the previous one instead of leaving two payable sessions open.

One browser keeps one buyer ID while the cookie lives: replacing it on
every checkout would lock a second tab out of its own success page.
"""

import re
import secrets

from django.conf import settings

BUYER_COOKIE_NAME = "chs_buyer"
BUYER_COOKIE_MAX_AGE = 60 * 60 * 24  # 1 day
_BUYER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")  # secrets.token_urlsafe(32)

SUPPORTED_LOCALES = {"en", "fr", "de", "es", "zh", "ja"}
DEFAULT_LOCALE = "en"


def buyer_id_from(request) -> str:
    value = request.COOKIES.get(BUYER_COOKIE_NAME, "") or ""
    return value if _BUYER_ID_RE.match(value) else ""


def get_or_create_buyer_id(request) -> str:
    return buyer_id_from(request) or secrets.token_urlsafe(32)


def set_buyer_cookie(response, buyer_id: str):
    response.set_cookie(
        BUYER_COOKIE_NAME,
        buyer_id,
        max_age=BUYER_COOKIE_MAX_AGE,
        httponly=True,
        samesite="Lax",
        secure=not settings.DEBUG,
        path="/",
    )
    return response


def clean_locale(value) -> str:
    return value if isinstance(value, str) and value in SUPPORTED_LOCALES else DEFAULT_LOCALE


def frontend_url(path: str, locale: str = DEFAULT_LOCALE) -> str:
    """Absolute storefront URL for ``path`` in ``locale``.

    The storefront uses next-intl's "as-needed" prefixes: the default
    locale has none, the others live under /<locale>.
    """
    locale = clean_locale(locale)
    prefix = "" if locale == DEFAULT_LOCALE else f"/{locale}"
    return settings.FRONTEND_URL.rstrip("/") + prefix + path
