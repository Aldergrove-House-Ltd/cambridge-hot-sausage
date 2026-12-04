"""Stripe calls give up within seconds instead of hanging a request.

stripe-python's defaults (80 s an attempt, 2 retries) let one stalled call
hold a success page or a staff action for about four minutes.
"""

from unittest import mock

import requests
import stripe
from django.test import SimpleTestCase

from orders.services.stripe_utils import STRIPE_TIMEOUT, expire_checkout_session, retrieve_session

SESSION_ID = "cs_test_a1B2c3D4e5F6g7H8i9J0"


class FakeResponse:
    status_code = 200
    headers = {"request-id": "req_test"}
    content = b'{"id": "cs_test_a1B2c3D4e5F6g7H8i9J0", "object": "checkout.session", "status": "open"}'


class StripeTimeoutTests(SimpleTestCase):
    def test_every_call_has_a_short_timeout(self):
        with mock.patch.object(requests.Session, "request", return_value=FakeResponse()) as request:
            session = retrieve_session(SESSION_ID)
        self.assertEqual(session.status, "open")
        self.assertEqual(request.call_args.kwargs["timeout"], STRIPE_TIMEOUT)
        connect, read = STRIPE_TIMEOUT
        self.assertLessEqual(connect, 10)
        self.assertLessEqual(read, 20)

    def test_a_stalled_call_is_retried_once_then_reported(self):
        with (
            mock.patch.object(requests.Session, "request", side_effect=requests.exceptions.ReadTimeout()) as request,
            mock.patch("stripe._http_client.time.sleep"),
        ):
            with self.assertRaises(stripe.APIConnectionError):
                retrieve_session(SESSION_ID)
        self.assertEqual(request.call_count, 2)

    def test_closing_a_session_when_stripe_stalls_says_unknown(self):
        """Callers keep the hold (and tell staff) rather than hang."""
        with (
            mock.patch.object(requests.Session, "request", side_effect=requests.exceptions.ConnectTimeout()),
            mock.patch("stripe._http_client.time.sleep"),
        ):
            self.assertEqual(expire_checkout_session(SESSION_ID), "unknown")
