"""Rules for which slots can be held, and releasing holds safely.

A hold may carry an open Stripe Checkout session. Deleting such a hold
without expiring the session would let the customer pay for a slot they
no longer hold, so every release goes through ``release_hold``: expire
the session first, and if Stripe says it was already paid, confirm the
booking instead of deleting it.
"""

import logging
from datetime import timedelta

from django.utils import timezone

from events.models import BlockedDate, EventBooking
from orders.services.stripe_utils import expire_checkout_session

logger = logging.getLogger(__name__)

# Bookings need a few days' notice (the calendar greys these days out).
MIN_LEAD_DAYS = 3
# How far ahead the calendar can be booked.
MAX_ADVANCE_DAYS = 730


class BookingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def booking_today():
    return timezone.localdate()


def first_bookable_date():
    return booking_today() + timedelta(days=MIN_LEAD_DAYS)


def last_bookable_date():
    return booking_today() + timedelta(days=MAX_ADVANCE_DAYS)


def check_bookable(event_date, time_slot):
    """Raise BookingError unless ``time_slot`` can be booked on ``event_date``."""
    if event_date < first_bookable_date():
        raise BookingError(f"Bookings need at least {MIN_LEAD_DAYS} days' notice.")
    if event_date > last_bookable_date():
        raise BookingError("That date is too far ahead to book yet.")
    if time_slot is None or not time_slot.is_active:
        raise BookingError("This time slot is no longer offered.", status=409)
    if not time_slot.is_available_on(event_date.weekday()):
        raise BookingError("This time slot is not offered on that day.")
    if BlockedDate.objects.filter(date=event_date).exists():
        raise BookingError("This date is not available.", status=409)


def release_hold(booking) -> str:
    """Release a HELD booking. Returns "released", "paid" or "kept".

    "paid": the Stripe session completed before it could be expired; the
    booking is confirmed (or refunded) through fulfilment instead.
    "kept": Stripe could not confirm the session is closed, so the hold
    stays until it lapses rather than risk a payment with no slot.
    """
    session_id = booking.stripe_session_id
    if session_id:
        status = expire_checkout_session(session_id)
        if status == "complete":
            from orders.services.fulfillment import fulfil_checkout_session_safely

            fulfil_checkout_session_safely(session_id)
            return "paid"
        if status != "expired":
            return "kept"
    # Only delete the row if nobody attached a new session meanwhile.
    EventBooking.objects.filter(
        id=booking.id,
        status=EventBooking.Status.HELD,
        stripe_session_id=session_id,
    ).delete()
    return "released"


def cancel_hold(booking) -> str:
    """Cancel a HELD booking but keep the record. Returns "cancelled",
    "paid" or "kept" (see release_hold)."""
    session_id = booking.stripe_session_id
    if session_id:
        status = expire_checkout_session(session_id)
        if status == "complete":
            from orders.services.fulfillment import fulfil_checkout_session_safely

            fulfil_checkout_session_safely(session_id)
            return "paid"
        if status != "expired":
            return "kept"
    EventBooking.objects.filter(
        id=booking.id,
        status=EventBooking.Status.HELD,
        stripe_session_id=session_id,
    ).update(status=EventBooking.Status.CANCELLED, hold_expires_at=None, updated_at=timezone.now())
    return "cancelled"


def release_holds_on_date(event_date) -> dict:
    """Release every hold on a date (used when the date gets blocked)."""
    outcomes = {"released": 0, "paid": 0, "kept": 0}
    for booking in EventBooking.objects.filter(date=event_date, status=EventBooking.Status.HELD):
        outcomes[release_hold(booking)] += 1
    return outcomes


def release_hold_for_expired_session(session_id: str) -> int:
    """Stripe says the session expired: the slot can go back on sale."""
    if not session_id:
        return 0
    deleted, _ = EventBooking.objects.filter(
        stripe_session_id=session_id,
        status=EventBooking.Status.HELD,
    ).delete()
    return deleted
