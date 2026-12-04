"""Webhook and success-page fulfilment: forged/replayed events, unpaid
sessions, idempotency, overselling, expired sessions, IDOR."""

import time
from decimal import Decimal

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from orders.models import Order, PendingOrder
from orders.services.buyer import BUYER_COOKIE_NAME
from orders.services.checkout import available_stock
from orders.tests.fake_stripe import FakeStripe, event_payload, sign_payload
from orders.tests.test_checkout import CHECKOUT, make_variant

WEBHOOK = "/api/v1/orders/webhook"
SESSION = "/api/v1/orders/session"
SECRET = "whsec_unit_test_secret"


@override_settings(STRIPE_WEBHOOK_SECRET=SECRET, FRONTEND_URL="https://shop.example")
class FulfilmentTestBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.stripe = FakeStripe().start()
        self.addCleanup(self.stripe.stop)

    def start_checkout(self, variant, quantity=1, client=None):
        client = client or self.client
        res = client.post(CHECKOUT, {"items": [{"variant_id": variant.id, "quantity": quantity}]}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        return self.stripe.last_session_id()

    def post_event(self, event_type, session_id, secret=SECRET, timestamp=None, session=None):
        payload = event_payload(event_type, session or self.stripe.session_dict(session_id))
        return self.client.post(
            WEBHOOK,
            data=payload,
            content_type="application/json",
            HTTP_STRIPE_SIGNATURE=sign_payload(payload, secret, timestamp),
        )


class WebhookSecurityTests(FulfilmentTestBase):
    def test_unsigned_and_forged_events_are_rejected(self):
        variant = make_variant()
        session_id = self.start_checkout(variant)
        self.stripe.pay(session_id)
        payload = event_payload("checkout.session.completed", self.stripe.session_dict(session_id))

        res = self.client.post(WEBHOOK, data=payload, content_type="application/json")
        self.assertEqual(res.status_code, 400)
        res = self.post_event("checkout.session.completed", session_id, secret="whsec_attacker")
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_replayed_old_event_is_rejected(self):
        variant = make_variant()
        session_id = self.start_checkout(variant)
        self.stripe.pay(session_id)
        res = self.post_event("checkout.session.completed", session_id, timestamp=int(time.time()) - 3600)
        self.assertEqual(res.status_code, 400)
        self.assertFalse(Order.objects.exists())

    @override_settings(STRIPE_WEBHOOK_SECRET="")
    def test_missing_secret_refuses_everything(self):
        variant = make_variant()
        session_id = self.start_checkout(variant)
        self.stripe.pay(session_id)
        res = self.post_event("checkout.session.completed", session_id, secret="")
        self.assertEqual(res.status_code, 400)

    def test_signed_event_with_a_doctored_payload_is_not_trusted(self):
        """Even a validly signed event only names a session; its paid state
        comes from Stripe. An unpaid session is never fulfilled."""
        variant = make_variant()
        session_id = self.start_checkout(variant)
        doctored = {**self.stripe.session_dict(session_id), "payment_status": "paid", "status": "complete"}
        res = self.post_event("checkout.session.completed", session_id, session=doctored)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Order.objects.exists())

    def test_events_for_other_integrations_are_acknowledged_and_ignored(self):
        session = {"id": "cs_test_abcdefghijklmnop", "object": "checkout.session", "metadata": {}}
        res = self.post_event("checkout.session.completed", None, session=session)
        self.assertEqual(res.status_code, 200)
        res = self.post_event("payment_intent.succeeded", None, session={"id": "pi_1"})
        self.assertEqual(res.status_code, 200)


class WebhookFulfilmentTests(FulfilmentTestBase):
    def test_paid_session_creates_one_order_and_decrements_stock(self):
        variant = make_variant(stock=5, price="4.50")
        session_id = self.start_checkout(variant, quantity=2)
        self.stripe.pay(session_id)

        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)
        # Stripe retries / replays of the same event are harmless.
        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)

        order = Order.objects.get()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(order.subtotal, Decimal("9.00"))
        self.assertEqual(order.shipping_cost, Decimal("3.50"))
        self.assertEqual(order.total, Decimal("12.50"))
        self.assertEqual(order.shipping_city, "Cambridge")
        self.assertEqual(order.items.get().quantity, 2)
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 3)
        self.assertIsNotNone(PendingOrder.objects.get().consumed_at)
        self.assertEqual(available_stock(variant), 3)

    def test_stock_lowered_mid_checkout_does_not_lose_the_paid_order(self):
        """Before: the stock decrement broke the CHECK (stock >= 0)
        constraint, the webhook answered 500 and the paid order was lost."""
        variant = make_variant(stock=2)
        session_id = self.start_checkout(variant, quantity=2)
        variant.stock = 1  # staff edit while the customer pays
        variant.save()
        self.stripe.pay(session_id)
        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)
        self.assertEqual(Order.objects.count(), 1)
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 0)

    def test_missing_snapshot_falls_back_to_stripe_line_items(self):
        variant = make_variant(stock=4)
        session_id = self.start_checkout(variant, quantity=3)
        PendingOrder.objects.all().delete()
        self.stripe.pay(session_id)
        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)
        order = Order.objects.get()
        self.assertEqual(order.items.get().sku, variant.sku)
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 1)

    def test_expired_session_releases_its_reservation(self):
        variant = make_variant(stock=1)
        session_id = self.start_checkout(variant)
        self.assertEqual(available_stock(variant), 0)
        self.stripe.sessions[session_id]["status"] = "expired"
        self.assertEqual(self.post_event("checkout.session.expired", session_id).status_code, 200)
        self.assertEqual(available_stock(variant), 1)


class SuccessPageTests(FulfilmentTestBase):
    def test_requires_the_buyer_cookie_of_that_checkout(self):
        variant = make_variant()
        buyer = self.client_class()
        session_id = self.start_checkout(variant, client=buyer)
        self.stripe.pay(session_id)

        anonymous = self.client_class()
        self.assertEqual(anonymous.get(SESSION, {"session_id": session_id}).status_code, 403)
        other = self.client_class()
        self.start_checkout(make_variant(name="Other"), client=other)
        self.assertEqual(other.get(SESSION, {"session_id": session_id}).status_code, 403)
        forged = self.client_class()
        forged.cookies[BUYER_COOKIE_NAME] = "A" * 43
        self.assertEqual(forged.get(SESSION, {"session_id": session_id}).status_code, 403)
        self.assertFalse(Order.objects.exists(), "no fulfilment for strangers")

        res = buyer.get(SESSION, {"session_id": session_id})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["payment_status"], "paid")
        self.assertEqual(res.data["fulfilment"], "fulfilled")
        self.assertTrue(res.data["order_reference"])

    def test_success_page_fulfils_when_webhook_is_late_and_reload_is_idempotent(self):
        variant = make_variant(stock=3)
        session_id = self.start_checkout(variant)
        self.stripe.pay(session_id)
        first = self.client.get(SESSION, {"session_id": session_id})
        again = self.client.get(SESSION, {"session_id": session_id})
        self.assertEqual(first.data["fulfilment"], "fulfilled")
        self.assertEqual(again.data["fulfilment"], "already_fulfilled")
        self.post_event("checkout.session.completed", session_id)
        self.assertEqual(Order.objects.count(), 1)
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 2)

    def test_unpaid_session_is_not_marked_paid(self):
        """Visiting the success URL without paying must not create an order."""
        variant = make_variant()
        session_id = self.start_checkout(variant)
        res = self.client.get(SESSION, {"session_id": session_id})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["payment_status"], "unpaid")
        self.assertEqual(res.data["fulfilment"], "unpaid")
        self.assertFalse(Order.objects.exists())

    def test_malformed_or_unknown_session_ids(self):
        variant = make_variant()
        self.start_checkout(variant)
        for bad in ("../../v1/charges", "cs_test_<script>", "x" * 400):
            self.assertEqual(self.client.get(SESSION, {"session_id": bad}).status_code, 404, bad)
        self.assertEqual(self.client.get(SESSION, {"session_id": "cs_test_doesnotexist123"}).status_code, 404)
        self.assertEqual(self.client.get(SESSION).status_code, 400)

    def test_second_tab_keeps_access_to_its_own_success_page(self):
        """The buyer cookie is reused, so a checkout started in tab A still
        opens after tab B started another one."""
        variant = make_variant(stock=5)
        first = self.start_checkout(variant)
        self.stripe.pay(first)
        self.start_checkout(variant)  # second tab, same browser
        res = self.client.get(SESSION, {"session_id": first})
        self.assertEqual(res.status_code, 200)
