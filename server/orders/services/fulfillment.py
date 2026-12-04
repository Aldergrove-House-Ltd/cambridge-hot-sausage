"""Turn a paid Stripe Checkout Session into an Order or a confirmed booking.

Called from two places, as Stripe recommends:

* the webhook (``checkout.session.completed`` and
  ``checkout.session.async_payment_succeeded``), and
* the success page (``GET /api/v1/orders/session``), so the customer sees
  a finished order even when the webhook is late or misconfigured.

Fulfilment is idempotent: whichever caller runs second finds the existing
Order (unique ``stripe_session_id``) or confirmed booking and does nothing.

The session is always re-read from Stripe by ID. Nothing in a webhook
payload or the success URL is trusted on its own, and an unpaid session
(``payment_status`` other than "paid"/"no_payment_required") is never
fulfilled.
"""

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import stripe
from django.db import IntegrityError, transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

from orders.models import Order, OrderItem, PendingOrder
from shop.cache_versions import bump_products_version
from shop.models import ProductVariant

from .stripe_utils import configure, object_id, receipt_url_of, retrieve_session, sget

logger = logging.getLogger(__name__)

PAID_STATUSES = {"paid", "no_payment_required"}
CENT = Decimal("0.01")


@dataclass
class FulfilmentResult:
    # fulfilled | already_fulfilled | unpaid | refunded | ignored | error
    status: str
    kind: str = ""
    order: Order | None = None
    booking: object | None = None


def _money(cents) -> Decimal:
    return (Decimal(int(cents or 0)) / 100).quantize(CENT)


def fulfil_checkout_session(session_or_id) -> FulfilmentResult:
    """Fulfil a Checkout Session if, and only if, Stripe says it is paid.

    Accepts a session ID, or a session already retrieved with
    ``retrieve_session`` (so callers that need it anyway save a request).
    Stripe errors propagate: the webhook turns them into a 500 so Stripe
    retries the event.
    """
    session = retrieve_session(session_or_id) if isinstance(session_or_id, str) else session_or_id
    kind = sget(sget(session, "metadata"), "type", "") or ""
    if sget(session, "payment_status", "") not in PAID_STATUSES:
        return FulfilmentResult("unpaid", kind=kind)
    if kind == "shop_order":
        return fulfil_shop_order(session)
    if kind == "event_booking":
        from events.services.fulfillment import fulfil_event_booking

        return fulfil_event_booking(session)
    return FulfilmentResult("ignored", kind=kind)


def fulfil_checkout_session_safely(session_or_id) -> FulfilmentResult:
    """As fulfil_checkout_session, but logs failures instead of raising.

    For callers whose own answer must not fail because of fulfilment (the
    success page, releasing a hold); the webhook will retry.
    """
    try:
        return fulfil_checkout_session(session_or_id)
    except Exception:  # noqa: BLE001 - logged, webhook retries
        logger.exception("Fulfilment of Checkout Session failed")
        return FulfilmentResult("error")


# ── Shop orders ─────────────────────────────────────────────────


def _find_pending(session) -> PendingOrder | None:
    session_id = sget(session, "id", "")
    pending_id = sget(sget(session, "metadata"), "pending_id", "") or ""
    if pending_id:
        try:
            pending = PendingOrder.objects.filter(id=uuid.UUID(str(pending_id))).first()
        except ValueError:
            pending = None
        if pending:
            return pending
    if session_id:
        return PendingOrder.objects.filter(stripe_session_id=session_id).first()
    return None


def _lines_from_snapshot(snapshot):
    lines = []
    for item in snapshot or []:
        try:
            variant_id = int(item["variant_id"])
            quantity = int(item["quantity"])
        except (KeyError, TypeError, ValueError):
            continue
        if quantity <= 0:
            continue
        try:
            unit_price = Decimal(str(item.get("unit_price", "0"))).quantize(CENT)
        except InvalidOperation:
            unit_price = Decimal("0.00")
        lines.append({
            "variant_id": variant_id,
            "quantity": quantity,
            "unit_price": unit_price,
            "sku": item.get("sku", "") or "",
            "product_name": item.get("product_name", "") or "",
            "variant_name": item.get("variant_name", "") or "",
        })
    return lines


def _lines_from_stripe(session_id):
    """Rebuild the cart from Stripe's line items when the snapshot is gone.

    Each line's product carries ``metadata.sku`` (set at checkout); the SKU
    finds the variant so stock can still be decremented.
    """
    configure()
    items = stripe.checkout.Session.list_line_items(
        session_id,
        limit=100,
        expand=["data.price.product"],
    )
    skus = []
    raw = []
    for item in sget(items, "data", []) or []:
        price = sget(item, "price")
        product = sget(price, "product")
        sku = sget(sget(product, "metadata"), "sku", "") if not isinstance(product, str) else ""
        quantity = int(sget(item, "quantity", 0) or 0)
        if quantity <= 0:
            continue
        unit_cents = sget(price, "unit_amount", None)
        if unit_cents is None:
            unit_cents = int(sget(item, "amount_subtotal", 0) or 0) // quantity
        raw.append({
            "sku": sku or "",
            "quantity": quantity,
            "unit_price": _money(unit_cents),
            "product_name": (sget(product, "name", "") if not isinstance(product, str) else "")
            or sget(item, "description", "") or "",
            "variant_name": (sget(product, "description", "") if not isinstance(product, str) else "") or "",
        })
        if sku:
            skus.append(sku)
    by_sku = {v.sku: v.id for v in ProductVariant.objects.filter(sku__in=skus)}
    for line in raw:
        line["variant_id"] = by_sku.get(line["sku"])
    return raw


def fulfil_shop_order(session) -> FulfilmentResult:
    session_id = sget(session, "id", "")
    existing = Order.objects.filter(stripe_session_id=session_id).first()
    if existing:
        return FulfilmentResult("already_fulfilled", kind="shop_order", order=existing)

    pending = _find_pending(session)
    if pending is not None:
        lines = _lines_from_snapshot(pending.cart_snapshot)
    else:
        logger.warning("Checkout Session %s has no PendingOrder; rebuilding from Stripe", session_id)
        lines = _lines_from_stripe(session_id)

    collected = sget(session, "collected_information")
    shipping = sget(collected, "shipping_details") or sget(session, "shipping_details")
    customer = sget(session, "customer_details")
    address = sget(shipping, "address") or sget(customer, "address")
    shipping_cost = sget(sget(session, "shipping_cost"), "amount_total", 0) or 0
    pi = sget(session, "payment_intent")

    variant_ids = {line["variant_id"] for line in lines if line.get("variant_id")}
    try:
        with transaction.atomic():
            if Order.objects.filter(stripe_session_id=session_id).exists():
                return FulfilmentResult(
                    "already_fulfilled",
                    kind="shop_order",
                    order=Order.objects.get(stripe_session_id=session_id),
                )

            order = Order.objects.create(
                stripe_session_id=session_id,
                stripe_payment_intent=object_id(pi),
                status=Order.Status.PAID,
                customer_email=sget(customer, "email", "") or "",
                customer_name=sget(customer, "name", "") or "",
                customer_phone=sget(customer, "phone", "") or "",
                shipping_name=sget(shipping, "name", "") or "",
                shipping_line1=sget(address, "line1", "") or "",
                shipping_line2=sget(address, "line2", "") or "",
                shipping_city=sget(address, "city", "") or "",
                shipping_postal_code=sget(address, "postal_code", "") or "",
                shipping_country=sget(address, "country", "") or "",
                subtotal=_money(sget(session, "amount_subtotal", 0)),
                shipping_cost=_money(shipping_cost),
                total=_money(sget(session, "amount_total", 0)),
                currency=sget(session, "currency", "gbp") or "gbp",
                stripe_receipt_url=receipt_url_of(session),
            )

            variants_now = {
                v.id: v
                for v in ProductVariant.objects.select_for_update(of=("self",))
                .select_related("product")
                .filter(id__in=variant_ids)
                .order_by("id")
            }
            per_variant = {}
            items = []
            for line in lines:
                variant = variants_now.get(line.get("variant_id"))
                items.append(OrderItem(
                    order=order,
                    product_name=(variant.product.name if variant else line["product_name"]) or "",
                    variant_name=(variant.name if variant else line["variant_name"]) or "",
                    sku=(variant.sku if variant else line["sku"]) or "",
                    unit_price=line["unit_price"],
                    quantity=line["quantity"],
                ))
                if variant is not None:
                    per_variant[variant.id] = per_variant.get(variant.id, 0) + line["quantity"]
            OrderItem.objects.bulk_create(items)

            for variant_id, quantity in per_variant.items():
                variant = variants_now[variant_id]
                if variant.stock < quantity:
                    # Only possible if stock was lowered by hand while the
                    # customer paid: record the order and flag it.
                    logger.error(
                        "Order %s oversold %s (stock %s, ordered %s)",
                        order.id, variant.sku, variant.stock, quantity,
                    )
                # Greatest(...) keeps the PositiveIntegerField CHECK
                # constraint from failing, which would lose a paid order.
                ProductVariant.objects.filter(id=variant_id).update(
                    stock=Greatest(F("stock") - Value(quantity), Value(0)),
                )

            if pending is not None:
                PendingOrder.objects.filter(id=pending.id).update(consumed_at=timezone.now())
    except IntegrityError:
        # A concurrent fulfilment (webhook vs success page) won the race.
        existing = Order.objects.filter(stripe_session_id=session_id).first()
        if existing:
            return FulfilmentResult("already_fulfilled", kind="shop_order", order=existing)
        raise

    if not lines:
        logger.error("Paid Checkout Session %s produced an order with no items", session_id)

    # QuerySet.update() sends no post_save, so drop the cached product
    # pages by hand or they keep showing the old stock for 10 minutes.
    if per_variant:
        try:
            bump_products_version()
        except Exception:  # noqa: BLE001 - cache is best effort
            logger.warning("Could not bump the product cache version", exc_info=True)

    return FulfilmentResult("fulfilled", kind="shop_order", order=order)
