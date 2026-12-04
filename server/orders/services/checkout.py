"""Shop checkout: cart validation and stock reservation.

Stock is reserved when the Stripe session is created and stays reserved
until the order is fulfilled, the checkout is cancelled or replaced, or
the Stripe session expires. Two customers can therefore never both pay
for the last unit: the second one is told how many are left before
reaching Stripe.

Concurrency: the availability check and the reservation happen in one
transaction. On PostgreSQL the variant rows are locked with
SELECT ... FOR UPDATE; on SQLite (which ignores FOR UPDATE) the
connection runs transactions as BEGIN IMMEDIATE (see settings), which
serialises writers across gunicorn workers.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from orders.models import PendingOrder, StockReservation
from shop.models import ProductVariant

from .stripe_utils import expire_checkout_session

logger = logging.getLogger(__name__)

# Generous caps purely as abuse protection; real limits come from stock.
MAX_CART_LINES = 200
MAX_LINE_QUANTITY = 99

# Stripe's minimum session lifetime is 30 minutes; a little extra absorbs
# clock skew between this server and Stripe.
SESSION_TTL = timedelta(minutes=32)
# The reservation outlives the session so a payment that completes in the
# last seconds still has its stock.
RESERVATION_GRACE = timedelta(minutes=5)


class CheckoutError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra


@dataclass
class CartLine:
    variant: ProductVariant
    quantity: int


def parse_cart(items) -> dict:
    """Validate the posted cart and merge lines by variant.

    Returns {variant_id: quantity}. Prices, names and stock are never taken
    from the client: only variant IDs and quantities are read.
    """
    if not isinstance(items, list) or not items:
        raise CheckoutError("Cart is empty.")
    if len(items) > MAX_CART_LINES:
        raise CheckoutError(f"Cart cannot have more than {MAX_CART_LINES} items.")

    merged = {}
    for item in items:
        if not isinstance(item, dict):
            raise CheckoutError("Each cart item must include a numeric variant_id.")
        try:
            variant_id = int(item["variant_id"])
        except (KeyError, TypeError, ValueError):
            raise CheckoutError("Each cart item must include a numeric variant_id.")
        raw_quantity = item.get("quantity", 1)
        if isinstance(raw_quantity, bool) or isinstance(raw_quantity, float) and not raw_quantity.is_integer():
            raise CheckoutError("Quantity must be a whole number.")
        try:
            quantity = int(raw_quantity)
        except (TypeError, ValueError):
            raise CheckoutError("Quantity must be a positive integer.")
        if quantity < 1:
            raise CheckoutError("Quantity must be at least 1.")
        merged[variant_id] = merged.get(variant_id, 0) + quantity
        if merged[variant_id] > MAX_LINE_QUANTITY:
            raise CheckoutError(f"You can order at most {MAX_LINE_QUANTITY} of one item.")
    return merged


def reserved_quantities(variant_ids, now=None) -> dict:
    now = now or timezone.now()
    rows = (
        StockReservation.objects.filter(variant_id__in=variant_ids)
        .filter(pending_order__in=PendingOrder.objects.filter(PendingOrder.open_q(now)))
        .values("variant_id")
        .annotate(total=Sum("quantity"))
    )
    return {row["variant_id"]: row["total"] or 0 for row in rows}


def available_stock(variant, now=None) -> int:
    reserved = reserved_quantities([variant.id], now).get(variant.id, 0)
    return max(variant.stock - reserved, 0)


def reserve(buyer_id: str, quantities: dict):
    """Check stock and create a PendingOrder holding the reservation.

    Returns (pending_order, [CartLine, ...]) in cart order.
    """
    now = timezone.now()
    with transaction.atomic():
        variants = list(
            ProductVariant.objects.select_for_update(of=("self",))
            .filter(id__in=list(quantities), is_active=True, product__is_active=True)
            .select_related("product")
            .order_by("id")
        )
        by_id = {v.id: v for v in variants}
        missing = [vid for vid in quantities if vid not in by_id]
        if missing:
            raise CheckoutError(
                "Some items in your cart are no longer available.",
                status=409,
                variant_id=missing[0],
                available=0,
            )

        reserved = reserved_quantities(list(quantities), now)
        lines = []
        for variant_id, quantity in quantities.items():
            variant = by_id[variant_id]
            available = max(variant.stock - reserved.get(variant_id, 0), 0)
            if quantity > available:
                label = f"{variant.product.name} — {variant.name}"
                message = (
                    f"{label} is out of stock."
                    if available == 0
                    else f"Only {available} of {label} left."
                )
                raise CheckoutError(message, status=409, variant_id=variant_id, available=available)
            lines.append(CartLine(variant=variant, quantity=quantity))

        pending = PendingOrder.objects.create(
            buyer_id=buyer_id,
            cart_snapshot=[
                {
                    "variant_id": line.variant.id,
                    "quantity": line.quantity,
                    "sku": line.variant.sku,
                    "product_name": line.variant.product.name,
                    "variant_name": line.variant.name,
                    "unit_price": str(line.variant.price),
                }
                for line in lines
            ],
            expires_at=now + PendingOrder.PENDING_TTL,
            reserved_until=now + SESSION_TTL + RESERVATION_GRACE,
        )
        StockReservation.objects.bulk_create([
            StockReservation(pending_order=pending, variant=line.variant, quantity=line.quantity)
            for line in lines
        ])
    return pending, lines


def attach_session(pending: PendingOrder, session_id: str) -> bool:
    """Record the Stripe session on the reservation.

    Fails (returns False) when the reservation was released meanwhile, for
    example by a newer checkout from the same browser; the caller must then
    expire the new session so it can never be paid without stock behind it.
    """
    updated = PendingOrder.objects.filter(
        id=pending.id,
        released_at__isnull=True,
        consumed_at__isnull=True,
    ).update(stripe_session_id=session_id)
    if updated:
        pending.stripe_session_id = session_id
    return bool(updated)


def release(pending: PendingOrder) -> str:
    """Expire the checkout's Stripe session and give its stock back.

    Returns "released", "paid" (the session was paid before it could be
    expired; it is fulfilled instead) or "kept" (Stripe could not confirm
    the session is closed, so the reservation stays until it lapses).
    """
    # Claim the row first: a concurrent attach_session() then fails, and a
    # session attached just before is picked up by the refresh below.
    claimed = PendingOrder.objects.filter(
        id=pending.id,
        released_at__isnull=True,
        consumed_at__isnull=True,
    ).update(released_at=timezone.now())
    if not claimed:
        return "released"
    pending.refresh_from_db(fields=["stripe_session_id", "released_at", "consumed_at"])
    if not pending.stripe_session_id:
        return "released"

    status = expire_checkout_session(pending.stripe_session_id)
    if status == "expired":
        return "released"

    # Paid, or unknown: the session may still complete, so keep the stock.
    PendingOrder.objects.filter(id=pending.id, consumed_at__isnull=True).update(released_at=None)
    if status == "complete":
        from .fulfillment import fulfil_checkout_session_safely

        fulfil_checkout_session_safely(pending.stripe_session_id)
        return "paid"
    return "kept"


def release_open_checkouts(buyer_id: str) -> dict:
    """Release every open checkout of one browser. Returns a count per outcome."""
    outcomes = {"released": 0, "paid": 0, "kept": 0}
    if not buyer_id:
        return outcomes
    for pending in PendingOrder.objects.filter(PendingOrder.open_q(), buyer_id=buyer_id):
        outcomes[release(pending)] += 1
    return outcomes


def release_for_expired_session(session_id: str, pending_id: str = "") -> int:
    """Stripe says the session expired: its reservation can go."""
    qs = PendingOrder.objects.filter(consumed_at__isnull=True, released_at__isnull=True)
    if pending_id:
        try:
            qs = qs.filter(id=uuid.UUID(str(pending_id)))
        except ValueError:
            return 0
        if session_id:
            qs = qs.filter(stripe_session_id__in=[session_id, ""])
    elif session_id:
        qs = qs.filter(stripe_session_id=session_id)
    else:
        return 0
    return qs.update(released_at=timezone.now())
