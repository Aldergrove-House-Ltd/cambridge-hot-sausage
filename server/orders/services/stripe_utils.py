"""Small helpers around stripe-python.

stripe-python 15 returns StripeObject, which is not a dict: ``.get()``
does not exist, missing keys raise KeyError on item access and
AttributeError on attribute access. Tests and webhook payloads may also
hand us plain dicts. ``sget`` reads a field from any of these.
"""

import logging
import re

import stripe
from django.conf import settings

logger = logging.getLogger(__name__)

SESSION_ID_RE = re.compile(r"^cs_(test|live)_[A-Za-z0-9]{10,250}$")

# How long to wait for Stripe, in seconds: (connect, read). stripe-python's
# default is 80 s an attempt with 2 retries, so one stalled call could keep a
# customer's success page or a staff action waiting for about four minutes,
# and tie up one of gunicorn's few workers meanwhile. Stripe normally answers
# in well under a second; every caller already handles stripe.StripeError
# (a timeout raises APIConnectionError). Retried POSTs reuse their
# idempotency key, so a retry never charges, refunds or expires twice.
STRIPE_TIMEOUT = (5, 15)
STRIPE_MAX_NETWORK_RETRIES = 1


def configure_http_client():
    """Give every Stripe call in this process the timeouts above. Called once
    at start-up (OrdersConfig.ready)."""
    stripe.max_network_retries = STRIPE_MAX_NETWORK_RETRIES
    stripe.default_http_client = stripe.RequestsClient(timeout=STRIPE_TIMEOUT)


def configure():
    """Point stripe-python at the configured key (read at call time so
    tests can override settings)."""
    stripe.api_key = settings.STRIPE_SECRET_KEY


def sget(obj, key, default=None):
    """Read ``key`` from a StripeObject, dict or None."""
    if obj is None:
        return default
    try:
        value = obj[key]
    except (KeyError, TypeError, AttributeError):
        value = None if isinstance(obj, dict) else getattr(obj, key, None)
    return default if value is None else value


def object_id(value):
    """An expandable Stripe field is either an ID string or an object."""
    if not value:
        return ""
    if isinstance(value, str):
        return value
    return sget(value, "id", "") or ""


def is_valid_session_id(session_id) -> bool:
    return isinstance(session_id, str) and bool(SESSION_ID_RE.match(session_id))


def retrieve_session(session_id):
    configure()
    return stripe.checkout.Session.retrieve(
        session_id,
        expand=["payment_intent.latest_charge"],
    )


def expire_checkout_session(session_id) -> str:
    """Expire an open Checkout Session so it can no longer be paid.

    Returns the session's status afterwards: "expired", "complete" (it was
    paid first), or "unknown" when Stripe could not be reached.
    """
    if not session_id:
        return "expired"
    configure()
    try:
        session = stripe.checkout.Session.expire(session_id)
        return sget(session, "status", "expired")
    except stripe.InvalidRequestError:
        # Only open sessions can be expired: find out what it is now.
        pass
    except stripe.StripeError as exc:
        logger.warning("Could not expire Checkout Session %s: %s", session_id, exc)
        return "unknown"
    try:
        session = stripe.checkout.Session.retrieve(session_id)
    except stripe.StripeError as exc:
        logger.warning("Could not read Checkout Session %s: %s", session_id, exc)
        return "unknown"
    return sget(session, "status", "unknown")


def receipt_url_of(session) -> str:
    pi = sget(session, "payment_intent")
    if not pi or isinstance(pi, str):
        return ""
    charge = sget(pi, "latest_charge")
    if not charge or isinstance(charge, str):
        return ""
    return sget(charge, "receipt_url", "") or ""
