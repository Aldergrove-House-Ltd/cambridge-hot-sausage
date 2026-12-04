import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.throttling import EventsHoldThrottle
from events.models import EventBooking, EventConfig, TimeSlot
from events.serializers import HoldDateSerializer
from events.services.holds import BookingError, check_bookable, release_hold

# Kept for older imports: the hold limit is now the "events_hold" scope.
HoldThrottle = EventsHoldThrottle

SLOT_TAKEN = "This time slot is no longer available."


@method_decorator(csrf_exempt, name="dispatch")
class HoldDateView(APIView):
    """
    POST /api/v1/events/hold

    Hold a specific time slot on a date. The server generates the
    hold_token — clients must never supply one (prevents token
    enumeration and inventory-locking abuse).

    The same rules as the calendar apply (notice period, how far ahead,
    blocked dates, the slot's weekdays): a hand-made request cannot hold a
    day the calendar would not offer. One slot can only ever have one
    live (held or confirmed) booking: checked under the transaction lock
    and enforced by a partial unique index.
    """

    # Public endpoint — explicitly disable DRF session auth so an admin
    # session cookie in the same browser does not trigger CSRF enforcement
    # on this anonymous booking flow.
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [EventsHoldThrottle]

    def post(self, request):
        serializer = HoldDateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event_date = serializer.validated_data["date"]
        time_slot = TimeSlot.objects.filter(
            id=serializer.validated_data["time_slot_id"],
            is_active=True,
        ).first()
        if time_slot is None:
            return Response({"error": "Invalid time slot."}, status=400)

        try:
            check_bookable(event_date, time_slot)
        except BookingError as exc:
            return Response({"error": exc.message}, status=exc.status)

        config = EventConfig.load()
        hold_token = secrets.token_urlsafe(32)
        try:
            with transaction.atomic():
                # Also clears lapsed holds, so they don't block the slot.
                if not EventBooking.is_slot_available(event_date, time_slot.id):
                    return Response({"error": SLOT_TAKEN}, status=409)
                booking = EventBooking.objects.create(
                    date=event_date,
                    time_slot=time_slot,
                    status=EventBooking.Status.HELD,
                    hold_token=hold_token,
                    hold_expires_at=timezone.now() + timedelta(minutes=config.hold_duration_minutes),
                    timing_start=time_slot.start_time,
                    timing_end=time_slot.end_time,
                )
        except IntegrityError:
            return Response({"error": SLOT_TAKEN}, status=409)

        return Response({
            "id": str(booking.id),
            "date": booking.date.isoformat(),
            "time_slot": {
                "id": time_slot.id,
                "label": time_slot.label,
                "start_time": time_slot.start_time.strftime("%H:%M"),
                "end_time": time_slot.end_time.strftime("%H:%M"),
            },
            "hold_token": booking.hold_token,
            "expires_at": booking.hold_expires_at.isoformat(),
            "hold_minutes": config.hold_duration_minutes,
        }, status=201)


@method_decorator(csrf_exempt, name="dispatch")
class ReleaseHoldView(APIView):
    """
    DELETE /api/v1/events/release?hold_token=...

    Release a held slot. If the hold already has a Stripe session, that
    session is expired first so it can no longer be paid; if it was paid
    in the meantime the booking is confirmed instead of released.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def delete(self, request):
        hold_token = request.query_params.get("hold_token")
        if not hold_token or len(hold_token) > 64:
            return Response({"error": "hold_token required"}, status=400)

        booking = EventBooking.objects.filter(
            hold_token=hold_token,
            status=EventBooking.Status.HELD,
        ).first()
        if booking is None:
            return Response({"released": False})

        outcome = release_hold(booking)
        if outcome == "kept":
            return Response(
                {"released": False, "error": "Could not release the slot right now."},
                status=502,
            )
        return Response({"released": outcome == "released", "paid": outcome == "paid"})
