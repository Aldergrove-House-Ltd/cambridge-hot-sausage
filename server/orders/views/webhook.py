import logging

import stripe
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from orders.models import PendingOrder
from orders.services.checkout import release_for_expired_session
from orders.services.fulfillment import fulfil_checkout_session
from orders.services.stripe_utils import is_valid_session_id, sget

logger = logging.getLogger(__name__)

ALLOWED_METADATA_TYPES = {"shop_order", "event_booking"}
FULFIL_EVENTS = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
EXPIRED_EVENTS = {"checkout.session.expired", "checkout.session.async_payment_failed"}

# Debounce cleanup of expired PendingOrder rows so the webhook hot path
# doesn't issue a DELETE on every event.
PENDING_CLEANUP_LOCK = "orders:pending_cleanup_lock"
PENDING_CLEANUP_TTL = 60 * 10  # 10 minutes


def _stripe_attr(obj, key, default=""):
    """Kept for older imports; use orders.services.stripe_utils.sget."""
    return sget(obj, key, default)


@csrf_exempt
@require_POST
def stripe_webhook(request):
    """
    POST /api/v1/orders/webhook

    Only events signed with STRIPE_WEBHOOK_SECRET are accepted (and the
    signature's timestamp must be recent, which stops replays of old
    events). Even then the payload is not trusted: fulfilment re-reads
    the session from Stripe and checks it is paid.
    """
    if not settings.STRIPE_WEBHOOK_SECRET:
        logger.error("STRIPE_WEBHOOK_SECRET is not set; refusing webhook")
        return HttpResponse(status=400)

    try:
        event = stripe.Webhook.construct_event(
            request.body,
            request.META.get("HTTP_STRIPE_SIGNATURE", ""),
            settings.STRIPE_WEBHOOK_SECRET,
        )
    except (ValueError, stripe.SignatureVerificationError):
        return HttpResponse(status=400)

    event_type = sget(event, "type", "")
    if event_type not in FULFIL_EVENTS | EXPIRED_EVENTS:
        return HttpResponse(status=200)

    session = sget(sget(event, "data"), "object")
    session_id = sget(session, "id", "") or ""
    metadata = sget(session, "metadata")
    kind = sget(metadata, "type", "") or ""
    if kind not in ALLOWED_METADATA_TYPES or not is_valid_session_id(session_id):
        # Not one of ours (another integration on the same account).
        return HttpResponse(status=200)

    if event_type in FULFIL_EVENTS:
        # Raises on Stripe/database errors → 500 → Stripe retries.
        fulfil_checkout_session(session_id)
    elif kind == "shop_order":
        release_for_expired_session(session_id, sget(metadata, "pending_id", "") or "")
    else:
        from events.services.holds import release_hold_for_expired_session

        release_hold_for_expired_session(session_id)

    # Opportunistic, debounced GC for abandoned carts.
    if cache.add(PENDING_CLEANUP_LOCK, "1", timeout=PENDING_CLEANUP_TTL):
        PendingOrder.cleanup_expired()

    return HttpResponse(status=200)
