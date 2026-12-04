"""Shop checkout: cart tampering, stock reservation, superseding, cancel."""

from datetime import timedelta
from decimal import Decimal

import stripe
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from orders.models import PendingOrder, StockReservation
from orders.services.buyer import BUYER_COOKIE_NAME
from orders.services.checkout import available_stock
from orders.tests.fake_stripe import FakeStripe
from shop.models import Product, ProductVariant

CHECKOUT = "/api/v1/orders/checkout"
CANCEL = "/api/v1/orders/checkout/cancel"


def make_variant(stock=5, price="4.50", name="Hot Sauce", variant="Regular", active=True):
    product = Product.objects.create(name=name, description="", is_active=True)
    return ProductVariant.objects.create(product=product, name=variant, price=Decimal(price), stock=stock, is_active=active)


@override_settings(FRONTEND_URL="https://shop.example")
class CheckoutTestBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.stripe = FakeStripe().start()
        self.addCleanup(self.stripe.stop)

    def checkout(self, items, client=None, **extra):
        return (client or self.client).post(CHECKOUT, {"items": items, **extra}, format="json")


class CartValidationTests(CheckoutTestBase):
    def test_price_and_name_in_the_request_are_ignored(self):
        variant = make_variant(price="9.99")
        res = self.checkout([{"variant_id": variant.id, "quantity": 1, "price": "0.01", "name": "Free"}])
        self.assertEqual(res.status_code, 200, res.data)
        line = self.stripe.create_calls[-1]["line_items"][0]
        self.assertEqual(line["price_data"]["unit_amount"], 999)
        self.assertEqual(line["price_data"]["product_data"]["name"], "Hot Sauce")

    def test_rejects_tampered_quantities(self):
        variant = make_variant(stock=500)
        for bad in (0, -1, "abc", 1.5, True, None):
            res = self.checkout([{"variant_id": variant.id, "quantity": bad}])
            self.assertEqual(res.status_code, 400, f"quantity={bad!r} gave {res.status_code}")
        res = self.checkout([{"variant_id": variant.id, "quantity": 100}])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.stripe.create_calls, [])
        self.assertFalse(PendingOrder.objects.exists())

    def test_rejects_bad_variant_ids_and_empty_carts(self):
        for items in ([], "x", [{}], [{"variant_id": "x"}], [1, 2]):
            res = self.checkout(items)
            self.assertEqual(res.status_code, 400, items)

    def test_inactive_or_unknown_variant_is_refused(self):
        inactive = make_variant(active=False)
        res = self.checkout([{"variant_id": inactive.id, "quantity": 1}])
        self.assertEqual(res.status_code, 409)
        res = self.checkout([{"variant_id": 999999, "quantity": 1}])
        self.assertEqual(res.status_code, 409)

    def test_lines_for_one_variant_are_added_up_against_stock(self):
        variant = make_variant(stock=3)
        res = self.checkout([{"variant_id": variant.id, "quantity": 2}, {"variant_id": variant.id, "quantity": 2}])
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["available"], 3)

    def test_locale_sets_the_return_urls(self):
        variant = make_variant()
        self.checkout([{"variant_id": variant.id, "quantity": 1}], locale="fr")
        params = self.stripe.create_calls[-1]
        self.assertTrue(params["success_url"].startswith("https://shop.example/fr/checkout/success?session_id="))
        self.assertEqual(params["cancel_url"], "https://shop.example/fr/cart?checkout=cancelled")
        self.checkout([{"variant_id": variant.id, "quantity": 1}], locale="../evil")
        self.assertTrue(self.stripe.create_calls[-1]["success_url"].startswith("https://shop.example/checkout/success"))


class ReservationTests(CheckoutTestBase):
    def test_checkout_reserves_stock_and_session_expires_before_reservation(self):
        variant = make_variant(stock=2)
        res = self.checkout([{"variant_id": variant.id, "quantity": 2}])
        self.assertEqual(res.status_code, 200)
        pending = PendingOrder.objects.get()
        self.assertEqual(StockReservation.objects.get().quantity, 2)
        self.assertEqual(available_stock(variant), 0)
        session = self.stripe.sessions[pending.stripe_session_id]
        self.assertLess(session["expires_at"], pending.reserved_until.timestamp())
        self.assertGreaterEqual(session["expires_at"] - pending.created_at.timestamp(), 30 * 60)

    def test_second_customer_cannot_reserve_the_last_unit(self):
        variant = make_variant(stock=1)
        first = self.client_class()
        second = self.client_class()
        self.assertEqual(self.checkout([{"variant_id": variant.id, "quantity": 1}], client=first).status_code, 200)
        res = self.checkout([{"variant_id": variant.id, "quantity": 1}], client=second)
        self.assertEqual(res.status_code, 409)
        self.assertIn("out of stock", res.data["error"])
        self.assertEqual(len(self.stripe.create_calls), 1)

    def test_lapsed_reservation_frees_the_stock(self):
        variant = make_variant(stock=1)
        self.checkout([{"variant_id": variant.id, "quantity": 1}], client=self.client_class())
        PendingOrder.objects.update(reserved_until=timezone.now() - timedelta(seconds=1))
        res = self.checkout([{"variant_id": variant.id, "quantity": 1}], client=self.client_class())
        self.assertEqual(res.status_code, 200)

    def test_new_checkout_from_same_browser_replaces_the_old_one(self):
        """Back button / second tab: the old session is expired and its stock
        handed to the new checkout, so the same cart can't be paid twice."""
        variant = make_variant(stock=1)
        first = self.checkout([{"variant_id": variant.id, "quantity": 1}])
        self.assertEqual(first.status_code, 200)
        old_session = self.stripe.last_session_id()
        cookie = first.cookies[BUYER_COOKIE_NAME].value

        second = self.checkout([{"variant_id": variant.id, "quantity": 1}])
        self.assertEqual(second.status_code, 200, second.data)
        self.assertIn(old_session, self.stripe.expired)
        self.assertEqual(second.cookies[BUYER_COOKIE_NAME].value, cookie, "buyer cookie must be reused")
        open_orders = PendingOrder.objects.filter(PendingOrder.open_q())
        self.assertEqual(open_orders.count(), 1)
        self.assertNotEqual(open_orders.get().stripe_session_id, old_session)

    def test_a_paid_previous_session_is_fulfilled_not_released(self):
        variant = make_variant(stock=3)
        self.checkout([{"variant_id": variant.id, "quantity": 1}])
        paid_session = self.stripe.last_session_id()
        self.stripe.pay(paid_session)
        res = self.checkout([{"variant_id": variant.id, "quantity": 1}])
        self.assertEqual(res.status_code, 200)
        from orders.models import Order

        self.assertTrue(Order.objects.filter(stripe_session_id=paid_session).exists())
        variant.refresh_from_db()
        self.assertEqual(variant.stock, 2)

    def test_stripe_failure_releases_the_reservation(self):
        variant = make_variant(stock=1)
        self.stripe.fail_create = stripe.InvalidRequestError("Amount too small", "amount")
        res = self.checkout([{"variant_id": variant.id, "quantity": 1}])
        self.assertEqual(res.status_code, 502)
        self.assertEqual(available_stock(variant), 1)
        self.assertIsNotNone(PendingOrder.objects.get().released_at)

    def test_reservation_released_while_creating_session_expires_that_session(self):
        variant = make_variant(stock=1)
        original_create = self.stripe._create

        def create_then_release(**params):
            session = original_create(**params)
            PendingOrder.objects.update(released_at=timezone.now())  # a concurrent newer checkout
            return session

        self.stripe._create = create_then_release
        import unittest.mock as m

        with m.patch("stripe.checkout.Session.create", side_effect=create_then_release):
            res = self.checkout([{"variant_id": variant.id, "quantity": 1}])
        self.assertEqual(res.status_code, 409)
        self.assertIn(self.stripe.last_session_id(), self.stripe.expired)

    def test_cancel_endpoint_releases_this_browsers_checkout_only(self):
        variant = make_variant(stock=2)
        mine = self.client_class()
        theirs = self.client_class()
        self.checkout([{"variant_id": variant.id, "quantity": 1}], client=mine)
        self.checkout([{"variant_id": variant.id, "quantity": 1}], client=theirs)
        self.assertEqual(available_stock(variant), 0)

        res = mine.post(CANCEL, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["released"], 1)
        self.assertEqual(available_stock(variant), 1)
        self.assertEqual(len(self.stripe.expired), 1)

        # Without a buyer cookie nothing happens.
        self.assertEqual(self.client_class().post(CANCEL).data["released"], 0)

    def test_checkout_is_throttled(self):
        variant = make_variant(stock=500)
        from rest_framework.throttling import SimpleRateThrottle
        from unittest import mock

        rates = {**SimpleRateThrottle.THROTTLE_RATES, "checkout": "2/hour"}
        with mock.patch.object(SimpleRateThrottle, "THROTTLE_RATES", rates):
            codes = [self.checkout([{"variant_id": variant.id, "quantity": 1}], client=self.client_class()).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
