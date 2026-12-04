import logging

import stripe
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.throttling import CheckoutThrottle
from orders.services import checkout as checkout_service
from orders.services.buyer import (
    BUYER_COOKIE_MAX_AGE,  # noqa: F401 - re-exported for older imports
    BUYER_COOKIE_NAME,  # noqa: F401
    buyer_id_from,
    clean_locale,
    frontend_url,
    get_or_create_buyer_id,
    set_buyer_cookie,
)
from orders.services.checkout import (
    MAX_CART_LINES as MAX_CART_ITEMS,  # noqa: F401
    SESSION_TTL,
    CheckoutError,
)
from orders.services.stripe_utils import configure, expire_checkout_session

logger = logging.getLogger(__name__)

SHIPPING_COUNTRIES = [
    "GB", "US", "FR", "DE", "ES", "IT", "NL", "BE",
    "IE", "PT", "AT", "CH", "SE", "DK", "NO", "FI",
    "PL", "CZ", "JP", "CN", "AU", "CA",
]

SHIPPING_OPTIONS = [
    {
        "shipping_rate_data": {
            "type": "fixed_amount",
            "fixed_amount": {"amount": 350, "currency": "gbp"},
            "display_name": "Royal Mail Standard",
            "delivery_estimate": {
                "minimum": {"unit": "business_day", "value": 3},
                "maximum": {"unit": "business_day", "value": 5},
            },
        },
    },
    {
        "shipping_rate_data": {
            "type": "fixed_amount",
            "fixed_amount": {"amount": 695, "currency": "gbp"},
            "display_name": "Royal Mail Tracked 24",
            "delivery_estimate": {
                "minimum": {"unit": "business_day", "value": 1},
                "maximum": {"unit": "business_day", "value": 2},
            },
        },
    },
]


def _pence(amount) -> int:
    return int((amount * 100).to_integral_value())


@method_decorator(csrf_exempt, name="dispatch")
class CreateCheckoutSessionView(APIView):
    """
    POST /api/v1/orders/checkout   {"items": [{"variant_id", "quantity"}], "locale"?}

    1. Validate the cart against the DB (only IDs and quantities are read
       from the client; prices and names come from the DB).
    2. Release any checkout this browser still has open on Stripe, so the
       same cart can never be paid twice (back button, second tab).
    3. Reserve the stock in a PendingOrder (409 with the quantity left
       when there is not enough).
    4. Create a Stripe Checkout session that expires before the
       reservation does, and point the reservation at it.
    5. Set the buyer cookie the success page must echo back.
    """

    # Public endpoint — disable DRF session auth so an admin cookie in the
    # same browser does not force CSRF on this anonymous flow. The buyer
    # cookie is SameSite=Lax, so other sites cannot post with it.
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CheckoutThrottle]

    def post(self, request):
        try:
            quantities = checkout_service.parse_cart(request.data.get("items", []))
        except CheckoutError as exc:
            return Response({"error": exc.message, **exc.extra}, status=exc.status)

        locale = clean_locale(request.data.get("locale"))
        buyer_id = get_or_create_buyer_id(request)
        checkout_service.release_open_checkouts(buyer_id_from(request))

        try:
            pending, lines = checkout_service.reserve(buyer_id, quantities)
        except CheckoutError as exc:
            return Response({"error": exc.message, **exc.extra}, status=exc.status)

        line_items = [
            {
                "price_data": {
                    "currency": "gbp",
                    "unit_amount": _pence(line.variant.price),
                    "product_data": {
                        "name": line.variant.product.name,
                        "description": line.variant.name,
                        "metadata": {"sku": line.variant.sku},
                    },
                },
                "quantity": line.quantity,
            }
            for line in lines
        ]

        configure()
        try:
            session = stripe.checkout.Session.create(
                mode="payment",
                payment_method_types=["card"],
                phone_number_collection={"enabled": True},
                line_items=line_items,
                shipping_address_collection={"allowed_countries": SHIPPING_COUNTRIES},
                shipping_options=SHIPPING_OPTIONS,
                success_url=frontend_url("/checkout/success", locale) + "?session_id={CHECKOUT_SESSION_ID}",
                cancel_url=frontend_url("/cart", locale) + "?checkout=cancelled",
                expires_at=int((pending.created_at + SESSION_TTL).timestamp()),
                client_reference_id=str(pending.id),
                metadata={
                    "type": "shop_order",
                    "pending_id": str(pending.id),
                    "buyer_id": buyer_id,
                },
            )
        except stripe.StripeError as exc:
            logger.error("Stripe refused to create a checkout session: %s", exc)
            checkout_service.release(pending)
            return Response(
                {"error": "Payments are unavailable right now. Please try again in a few minutes."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        if not checkout_service.attach_session(pending, session.id):
            # A newer checkout from this browser released the reservation
            # while Stripe was answering: this session must not be payable.
            expire_checkout_session(session.id)
            return Response(
                {"error": "This checkout was replaced by a newer one. Please try again."},
                status=status.HTTP_409_CONFLICT,
            )

        return set_buyer_cookie(Response({"url": session.url}), buyer_id)


@method_decorator(csrf_exempt, name="dispatch")
class CancelCheckoutView(APIView):
    """
    POST /api/v1/orders/checkout/cancel

    Called when the customer comes back from Stripe's "back" link. Expires
    this browser's open Stripe sessions and gives their stock back at
    once instead of after the session lapses.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        outcomes = checkout_service.release_open_checkouts(buyer_id_from(request))
        return Response(outcomes)
