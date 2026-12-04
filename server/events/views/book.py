import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote

import stripe
from django.db import transaction
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.throttling import EventsBookThrottle
from events.models import EventBooking, EventConfig
from events.serializers import ConfirmBookingSerializer
from events.services.geo import distance_from_cambridge, validate_location
from events.services.holds import BookingError, check_bookable
from orders.services.buyer import frontend_url, get_or_create_buyer_id, set_buyer_cookie
from orders.services.checkout import RESERVATION_GRACE, SESSION_TTL
from orders.services.fulfillment import fulfil_checkout_session_safely
from orders.services.stripe_utils import configure, expire_checkout_session

logger = logging.getLogger(__name__)

HOLD_GONE = "Your hold has expired. Please select a date again."


def event_price(config: EventConfig, distance_miles: float) -> Decimal:
    """Base price plus the distance band surcharge, in pounds (2 dp)."""
    _, surcharge = config.calculate_surcharge(distance_miles)
    total = Decimal(config.base_price) + Decimal(str(surcharge))
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class ConfirmBookingView(APIView):
    """
    POST /api/v1/events/book

    Confirm a held booking — validates location, calculates price,
    updates the booking record, creates a Stripe Checkout session.

    A hold has at most one payable Stripe session. Submitting again (back
    button, double click, a second tab) expires the previous session
    first; if that session was already paid, the booking is confirmed and
    the request is refused instead of charging twice.
    """

    # Public endpoint — skip DRF session auth so admin cookies in the
    # same browser do not trigger CSRF on this anonymous booking flow.
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [EventsBookThrottle]

    def post(self, request):
        serializer = ConfirmBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        booking = EventBooking.objects.select_related("time_slot").filter(
            hold_token=data["hold_token"],
            status=EventBooking.Status.HELD,
        ).first()
        if booking is None:
            return Response(
                {"error": "Hold expired or not found. Please select a date again."},
                status=409,
            )
        if booking.is_hold_expired and not booking.stripe_session_id:
            booking.delete()
            return Response({"error": HOLD_GONE}, status=409)

        # The admin may have blocked the date or retired the slot since the
        # hold was taken.
        try:
            check_bookable(booking.date, booking.time_slot)
        except BookingError as exc:
            if booking.stripe_session_id:
                expire_checkout_session(booking.stripe_session_id)
            EventBooking.objects.filter(id=booking.id, status=EventBooking.Status.HELD).delete()
            return Response({"error": exc.message}, status=409)

        previous_session = booking.stripe_session_id
        if previous_session:
            state = expire_checkout_session(previous_session)
            if state == "complete":
                fulfil_checkout_session_safely(previous_session)
                return Response(
                    {"error": "This booking has already been paid for. Check your email for the receipt."},
                    status=409,
                )
            if state != "expired":
                return Response(
                    {"error": "We couldn't update your payment session. Please try again."},
                    status=502,
                )
            if booking.is_hold_expired:
                booking.delete()
                return Response({"error": HOLD_GONE}, status=409)

        config = EventConfig.load()
        if data["num_guests"] < config.min_guests:
            return Response({"error": f"Minimum {config.min_guests} guests required."}, status=400)
        if data["num_guests"] > config.max_guests:
            return Response({"error": f"Maximum {config.max_guests} guests allowed."}, status=400)

        geo = validate_location(data["lat"], data["lng"], config.max_radius_miles)
        if not geo.valid:
            return Response({"error": geo.error}, status=400)

        distance = distance_from_cambridge(data["lat"], data["lng"])
        total_price = event_price(config, distance)
        unit_amount = int((total_price * 100).to_integral_value(rounding=ROUND_HALF_UP))

        locale = data.get("locale", "en")
        # hold_token is server-generated (URL-safe), but quote() defensively
        # in case the format ever changes.
        safe_hold_token = quote(booking.hold_token, safe="")
        buyer_id = get_or_create_buyer_id(request)
        now = timezone.now()

        configure()
        try:
            session = stripe.checkout.Session.create(
                mode="payment",
                payment_method_types=["card"],
                line_items=[{
                    "price_data": {
                        "currency": "gbp",
                        "unit_amount": unit_amount,
                        "product_data": {
                            "name": f"Event Booking — {booking.date.isoformat()}",
                            "description": f"{data['num_guests']} guests · {geo.address[:100]}".strip(" ·"),
                        },
                    },
                    "quantity": 1,
                }],
                success_url=(
                    frontend_url("/events/success", locale)
                    + f"?session_id={{CHECKOUT_SESSION_ID}}&hold_token={safe_hold_token}"
                ),
                cancel_url=frontend_url("/events", locale) + f"?booking=cancelled&hold_token={safe_hold_token}",
                expires_at=int((now + SESSION_TTL).timestamp()),
                metadata={
                    "booking_id": str(booking.id),
                    "hold_token": booking.hold_token,
                    "type": "event_booking",
                    "buyer_id": buyer_id,
                },
                customer_email=data["customer_email"],
            )
        except stripe.StripeError as exc:
            logger.error("Stripe refused to create an event checkout session: %s", exc)
            return Response(
                {"error": "Payments are unavailable right now. Please try again in a few minutes."},
                status=502,
            )

        with transaction.atomic():
            # Attach the session only if nobody else did meanwhile (a
            # second tab submitting the same hold at the same moment).
            updated = EventBooking.objects.filter(
                id=booking.id,
                status=EventBooking.Status.HELD,
                stripe_session_id=previous_session,
            ).update(
                location_lat=data["lat"],
                location_lng=data["lng"],
                location_address=geo.address,
                distance_miles=round(distance, 1),
                price=total_price,
                num_guests=data["num_guests"],
                notes=data.get("notes", ""),
                customer_name=data["customer_name"],
                customer_email=data["customer_email"],
                customer_phone=data.get("customer_phone", ""),
                stripe_session_id=session.id,
                # Keep the slot for as long as the session can be paid.
                hold_expires_at=now + SESSION_TTL + RESERVATION_GRACE,
                updated_at=now,
            )
        if not updated:
            expire_checkout_session(session.id)
            return Response(
                {"error": "This booking was changed in another window. Please try again."},
                status=409,
            )

        return set_buyer_cookie(Response({"url": session.url}), buyer_id)
