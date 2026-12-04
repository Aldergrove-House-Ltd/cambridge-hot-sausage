"""Confirm a paid event booking, or refund a payment that has no booking.

A paid Checkout Session confirms the booking it was created for: the
HELD booking with the session's hold token *and* the same
``stripe_session_id``. Anything else means the money cannot be matched to
a slot the customer still holds (the hold was released or cancelled, a
newer session replaced this one, the booking was deleted), so the payment
is refunded automatically instead of being silently kept.
"""

import logging

import stripe
from django.db import transaction

from events.models import EventBooking
from orders.services.fulfillment import FulfilmentResult
from orders.services.stripe_utils import configure, object_id, sget

logger = logging.getLogger(__name__)


def fulfil_event_booking(session) -> FulfilmentResult:
    session_id = sget(session, "id", "")
    hold_token = sget(sget(session, "metadata"), "hold_token", "") or ""

    with transaction.atomic():
        booking = (
            EventBooking.objects.select_for_update().filter(hold_token=hold_token).first()
            if hold_token
            else None
        )
        if booking is not None and booking.stripe_session_id == session_id:
            if booking.status == EventBooking.Status.CONFIRMED:
                return FulfilmentResult("already_fulfilled", kind="event_booking", booking=booking)
            if booking.status == EventBooking.Status.HELD:
                booking.status = EventBooking.Status.CONFIRMED
                booking.hold_expires_at = None
                fields = ["status", "hold_expires_at", "updated_at"]
                customer = sget(session, "customer_details")
                if not booking.customer_email and sget(customer, "email"):
                    booking.customer_email = sget(customer, "email")
                    fields.append("customer_email")
                booking.save(update_fields=fields)
                return FulfilmentResult("fulfilled", kind="event_booking", booking=booking)

    reason = (
        "booking not found" if booking is None
        else f"booking is {booking.status}" if booking.stripe_session_id == session_id
        else "session was replaced"
    )
    refund_unmatched_payment(session, reason)
    return FulfilmentResult("refunded", kind="event_booking", booking=booking)


def refund_unmatched_payment(session, reason: str):
    session_id = sget(session, "id", "")
    payment_intent = object_id(sget(session, "payment_intent"))
    if not payment_intent:
        logger.error("Paid event session %s (%s) has no payment intent to refund", session_id, reason)
        return None
    configure()
    try:
        refund = stripe.Refund.create(
            payment_intent=payment_intent,
            # One refund per session however often this runs.
            idempotency_key=f"auto-refund:{session_id}",
            metadata={"reason": f"event booking: {reason}"[:500], "checkout_session": session_id},
        )
    except stripe.InvalidRequestError as exc:
        if getattr(exc, "code", "") == "charge_already_refunded":
            logger.info("Event payment for session %s was already refunded", session_id)
            return None
        raise
    logger.warning("Refunded event payment for session %s: %s", session_id, reason)
    return refund
