"""Arrange and inspect E2E data from tests (tests/helpers/backend.ts).

Tests drive the site through the browser; this script only sets the stage
(a product with exactly one unit left, say) and reads results the UI doesn't
show (stock left, how many Stripe checkouts were opened). Prints JSON.

    python fixtures.py create-product '{"name": "…", "price": "4.50", "stock": 1}'
"""

import json
import sys
import uuid
from decimal import Decimal

import _django  # noqa: F401  (sets up Django)
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.utils import timezone

from contact.models import ContactMessage
from events.models import BlockedDate, EventBooking, TimeSlot
from newsletter.models import Subscriber
from orders.models import Order, PendingOrder, StockReservation
from orders.services.checkout import available_stock
from shop.models import Product, ProductVariant, Review


def create_product(args):
    tag = uuid.uuid4().hex[:6]
    product = Product.objects.create(
        name=args.get("name", f"E2E Product {tag}"),
        description=args.get("description", "Made for an end-to-end test."),
        is_active=True,
    )
    variant = ProductVariant.objects.create(
        product=product,
        name=args.get("variant", "Regular"),
        sku=f"E2E-{tag.upper()}",
        price=Decimal(str(args.get("price", "4.50"))),
        stock=int(args.get("stock", 10)),
    )
    return {"id": product.id, "slug": product.slug, "name": product.name, "variant_id": variant.id, "sku": variant.sku}


def variant(args):
    v = ProductVariant.objects.select_related("product").get(id=args["id"])
    pending = PendingOrder.objects.filter(reservations__variant=v).distinct()
    return {
        "stock": v.stock,
        "available": available_stock(v),
        "price": str(v.price),
        "checkouts_started": pending.count(),
        "checkouts_open": pending.filter(PendingOrder.open_q()).count(),
        "reserved": sum(StockReservation.objects.filter(variant=v, pending_order__in=pending.filter(PendingOrder.open_q())).values_list("quantity", flat=True)),
        "orders": Order.objects.filter(items__sku=v.sku).distinct().count(),
    }


def order_dict(order):
    return {
        "id": str(order.id),
        "short_id": order.id.hex[:8].upper(),
        "status": order.status,
        "session_id": order.stripe_session_id,
        "email": order.customer_email,
        "subtotal": str(order.subtotal),
        "shipping": str(order.shipping_cost),
        "total": str(order.total),
        "items": [{"sku": i.sku, "quantity": i.quantity, "unit_price": str(i.unit_price)} for i in order.items.all()],
    }


def orders(args):
    qs = Order.objects.all().order_by("created_at")
    if "session_id" in args:
        qs = qs.filter(stripe_session_id=args["session_id"])
    if "email" in args:
        qs = qs.filter(customer_email=args["email"])
    if "sku" in args:
        qs = qs.filter(items__sku=args["sku"]).distinct()
    return [order_dict(o) for o in qs]


def booking_dict(b):
    return {
        "id": str(b.id),
        "short_id": b.id.hex[:8].upper(),
        "date": b.date.isoformat(),
        "slot": b.time_slot.label if b.time_slot else None,
        "status": b.status,
        "session_id": b.stripe_session_id,
        "price": str(b.price) if b.price is not None else None,
        "email": b.customer_email,
        "hold_token": b.hold_token,
    }


def bookings(args):
    qs = EventBooking.objects.select_related("time_slot").order_by("created_at")
    if "date" in args:
        qs = qs.filter(date=args["date"])
    if "email" in args:
        qs = qs.filter(customer_email=args["email"])
    if "session_id" in args:
        qs = qs.filter(stripe_session_id=args["session_id"])
    return [booking_dict(b) for b in qs]


def slots(args):
    return [{"id": s.id, "label": s.label, "is_active": s.is_active} for s in TimeSlot.objects.order_by("order")]


def blocked_dates(args):
    return [{"date": d.date.isoformat(), "reason": d.reason} for d in BlockedDate.objects.order_by("date")]


def messages(args):
    qs = ContactMessage.objects.order_by("created_at")
    if "email" in args:
        qs = qs.filter(email=args["email"])
    return [{"id": m.id, "subject": m.subject, "status": m.status, "message": m.message} for m in qs]


def subscribers(args):
    return [{"email": s.email, "is_active": s.is_active} for s in Subscriber.objects.filter(email=args["email"])]


def reviews(args):
    qs = Review.objects.filter(product__slug=args["slug"]).order_by("created_at")
    return [{"id": r.id, "author": r.author_name, "approved": r.is_approved, "text": r.text} for r in qs]


def customer_session(args):
    """A logged-in session for a non-staff account (customers can't sign in
    anywhere, so this is how an attacker-with-an-account is simulated)."""
    user = get_user_model().objects.get(username=args["username"])
    store = SessionStore()
    store["_auth_user_id"] = str(user.pk)
    store["_auth_user_backend"] = "django.contrib.auth.backends.ModelBackend"
    store["_auth_user_hash"] = user.get_session_auth_hash()
    store.set_expiry(3600)
    store.create()
    return {"sessionid": store.session_key}


def set_product(args):
    product = Product.objects.get(slug=args["slug"])
    for field in ("description", "is_active", "name"):
        if field in args:
            setattr(product, field, args[field])
    product.save()
    return {"slug": product.slug}


def now(args):
    return {"now": timezone.now().isoformat(), "today": timezone.localdate().isoformat()}


COMMANDS = {
    "create-product": create_product,
    "variant": variant,
    "orders": orders,
    "bookings": bookings,
    "slots": slots,
    "blocked-dates": blocked_dates,
    "messages": messages,
    "subscribers": subscribers,
    "reviews": reviews,
    "customer-session": customer_session,
    "set-product": set_product,
    "now": now,
}

if __name__ == "__main__":
    command = sys.argv[1]
    payload = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    print(json.dumps(COMMANDS[command](payload)))
