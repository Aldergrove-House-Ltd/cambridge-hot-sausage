import hmac
import logging

import stripe
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from orders.services.buyer import buyer_id_from
from orders.services.fulfillment import fulfil_checkout_session_safely
from orders.services.stripe_utils import is_valid_session_id, receipt_url_of, retrieve_session, sget

logger = logging.getLogger(__name__)


class SessionDetailView(APIView):
    """
    GET /api/v1/orders/session?session_id=cs_xxx

    Order details for the thank-you pages (shop and events). Requires the
    buyer cookie set at checkout to match the session metadata, so a leaked
    Stripe session ID shows nothing to anyone else.

    When Stripe reports the session paid, the order or booking is fulfilled
    here too (idempotently, alongside the webhook), so the customer sees a
    finished order even if the webhook is late. ``fulfilment`` tells the
    page what happened: fulfilled / already_fulfilled / unpaid / refunded /
    error.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        session_id = request.query_params.get("session_id", "")
        if not session_id:
            return Response({"error": "session_id required"}, status=400)
        if not is_valid_session_id(session_id):
            return Response({"error": "Order not found."}, status=404)

        buyer_cookie = buyer_id_from(request)
        if not buyer_cookie:
            return Response({"error": "Not authorised for this order."}, status=403)

        try:
            session = retrieve_session(session_id)
        except stripe.InvalidRequestError:
            return Response({"error": "Order not found."}, status=404)
        except stripe.StripeError as exc:
            logger.warning("Could not read Checkout Session %s: %s", session_id, exc)
            return Response({"error": "Could not load your order. Please refresh in a moment."}, status=502)

        expected_buyer = sget(sget(session, "metadata"), "buyer_id", "") or ""
        if not expected_buyer or not hmac.compare_digest(buyer_cookie, expected_buyer):
            return Response({"error": "Not authorised for this order."}, status=403)

        payment_status = sget(session, "payment_status", "") or ""
        result = fulfil_checkout_session_safely(session)

        customer = sget(session, "customer_details")
        body = {
            "type": sget(sget(session, "metadata"), "type", "") or "",
            "customer_name": sget(customer, "name", "") or "",
            "customer_email": sget(customer, "email", "") or "",
            "amount_total": (sget(session, "amount_total", 0) or 0) / 100,
            "currency": sget(session, "currency", "gbp") or "gbp",
            "payment_status": payment_status,
            "receipt_url": receipt_url_of(session),
            "fulfilment": result.status,
        }
        if result.order is not None:
            body["order_reference"] = result.order.id.hex[:8].upper()
        if result.booking is not None and result.status in ("fulfilled", "already_fulfilled"):
            body["booking_date"] = result.booking.date.isoformat()
        return Response(body)
