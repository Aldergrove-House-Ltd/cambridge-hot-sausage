"""Event bookings: hold rules, double booking, one payable session per
hold, paid-without-booking refunds, admin changes mid-checkout."""

from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from events.models import BlockedDate, EventBooking, EventConfig, TimeSlot
from events.services.geo import GeoValidation
from events.services.holds import booking_today
from events.views.book import event_price
from orders.tests.fake_stripe import FakeStripe, event_payload, sign_payload

HOLD = "/api/v1/events/hold"
RELEASE = "/api/v1/events/release"
BOOK = "/api/v1/events/book"
SESSION = "/api/v1/orders/session"
WEBHOOK = "/api/v1/orders/webhook"
SECRET = "whsec_unit_test_secret"
LAND = GeoValidation(valid=True, address="Parker's Piece, Cambridge", error="")


def next_weekday(weekday, at_least_days=3):
    day = booking_today() + timedelta(days=at_least_days)
    while day.weekday() != weekday:
        day += timedelta(days=1)
    return day


@override_settings(STRIPE_WEBHOOK_SECRET=SECRET, FRONTEND_URL="https://shop.example")
class BookingTestBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.stripe = FakeStripe().start()
        self.addCleanup(self.stripe.stop)
        geo = mock.patch("events.views.book.validate_location", return_value=LAND)
        geo.start()
        self.addCleanup(geo.stop)
        EventConfig.load()
        self.slot = TimeSlot.objects.create(label="Lunch", start_time=time(12), end_time=time(14), available_days="")
        self.date = booking_today() + timedelta(days=10)

    def hold(self, date=None, slot=None, client=None):
        return (client or self.client_class()).post(
            HOLD, {"date": (date or self.date).isoformat(), "time_slot_id": (slot or self.slot).id}, format="json",
        )

    def book(self, token, client=None, **overrides):
        body = {
            "hold_token": token, "lat": 52.2053, "lng": 0.1218, "num_guests": 50,
            "customer_name": "Ada Lovelace", "customer_email": "ada@example.com", **overrides,
        }
        return (client or self.client).post(BOOK, body, format="json")

    def post_event(self, event_type, session_id):
        payload = event_payload(event_type, self.stripe.session_dict(session_id))
        return self.client.post(WEBHOOK, data=payload, content_type="application/json",
                                HTTP_STRIPE_SIGNATURE=sign_payload(payload, SECRET))


class HoldRuleTests(BookingTestBase):
    def test_hold_follows_the_calendar_rules(self):
        self.assertEqual(self.hold(date=booking_today() + timedelta(days=1)).status_code, 400)  # notice period
        self.assertEqual(self.hold(date=booking_today() - timedelta(days=5)).status_code, 400)  # past
        self.assertEqual(self.hold(date=booking_today() + timedelta(days=800)).status_code, 400)  # too far
        BlockedDate.objects.create(date=self.date, reason="Holiday")
        self.assertEqual(self.hold().status_code, 409)

    def test_slot_weekday_rules_and_inactive_slots(self):
        weekdays = TimeSlot.objects.create(label="Weekday", start_time=time(9), end_time=time(11), available_days="0,1,2,3,4")
        self.assertEqual(self.hold(date=next_weekday(5), slot=weekdays).status_code, 400)  # Saturday
        self.assertEqual(self.hold(date=next_weekday(1), slot=weekdays).status_code, 201)
        weekdays.is_active = False
        weekdays.save()
        self.assertEqual(self.hold(date=next_weekday(2), slot=weekdays).status_code, 400)

    def test_one_live_booking_per_slot(self):
        self.assertEqual(self.hold().status_code, 201)
        self.assertEqual(self.hold().status_code, 409)
        # The database refuses a second live booking even if the check is skipped.
        with self.assertRaises(IntegrityError), transaction.atomic():
            EventBooking.objects.create(date=self.date, time_slot=self.slot, status="held", hold_token="dup")
        # A cancelled booking does not block the slot.
        EventBooking.objects.filter(date=self.date).update(status="cancelled")
        self.assertEqual(self.hold().status_code, 201)

    def test_hold_endpoint_is_throttled(self):
        codes = [self.hold(date=self.date + timedelta(days=i)).status_code for i in range(6)]
        self.assertEqual(codes[-1], 429)

    def test_rejects_nonsense_coordinates(self):
        token = self.hold().data["hold_token"]
        for lat, lng in (("nan", 0), (0, "inf"), (95, 0), (0, 200)):
            res = self.book(token, lat=lat, lng=lng)
            self.assertEqual(res.status_code, 400, (lat, lng))
        res = self.client.post("/api/v1/events/calculate-price", {"lat": "nan", "lng": 0}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_calendar_rejects_bad_months(self):
        for params in ({"year": 2026, "month": 13}, {"year": 0, "month": 1}, {"year": "x"}):
            self.assertEqual(self.client.get("/api/v1/events/calendar", params).status_code, 400, params)


class BookingPaymentTests(BookingTestBase):
    def test_book_extends_the_hold_past_the_session_expiry(self):
        token = self.hold().data["hold_token"]
        res = self.book(token, locale="de")
        self.assertEqual(res.status_code, 200, res.data)
        booking = EventBooking.objects.get()
        session = self.stripe.sessions[booking.stripe_session_id]
        self.assertGreater(booking.hold_expires_at.timestamp(), session["expires_at"])
        self.assertTrue(session["success_url"].startswith("https://shop.example/de/events/success?"))
        self.assertIn("booking=cancelled", session["cancel_url"])

    def test_resubmitting_expires_the_previous_session(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        first = EventBooking.objects.get().stripe_session_id
        res = self.book(token)
        self.assertEqual(res.status_code, 200)
        self.assertIn(first, self.stripe.expired)
        self.assertNotEqual(EventBooking.objects.get().stripe_session_id, first)

    def test_resubmitting_after_paying_refuses_instead_of_charging_twice(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        session_id = EventBooking.objects.get().stripe_session_id
        self.stripe.pay(session_id)
        res = self.book(token)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(len(self.stripe.create_calls), 1)
        self.assertEqual(EventBooking.objects.get().status, EventBooking.Status.CONFIRMED)

    def test_paid_session_confirms_the_booking_once(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        session_id = EventBooking.objects.get().stripe_session_id
        self.stripe.pay(session_id)
        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)
        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)
        booking = EventBooking.objects.get()
        self.assertEqual(booking.status, EventBooking.Status.CONFIRMED)
        self.assertIsNone(booking.hold_expires_at)
        self.assertEqual(self.stripe.refunds, [])
        res = self.client.get(SESSION, {"session_id": session_id})
        self.assertEqual(res.data["fulfilment"], "already_fulfilled")
        self.assertEqual(res.data["booking_date"], self.date.isoformat())

    def test_payment_without_a_live_hold_is_refunded(self):
        """Before: the hold lapsed after 5 minutes while the Stripe session
        stayed payable for 24 hours, so customers paid for nothing."""
        token = self.hold().data["hold_token"]
        self.book(token)
        session_id = EventBooking.objects.get().stripe_session_id
        EventBooking.objects.all().delete()
        self.stripe.pay(session_id)
        self.assertEqual(self.post_event("checkout.session.completed", session_id).status_code, 200)
        self.assertEqual(len(self.stripe.refunds), 1)
        self.assertEqual(self.stripe.refunds[0]["idempotency_key"], f"auto-refund:{session_id}")
        # Replay: still one refund.
        self.post_event("checkout.session.completed", session_id)
        self.assertEqual(len(self.stripe.refunds), 1)

    def test_payment_for_a_replaced_session_is_refunded(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        old = EventBooking.objects.get().stripe_session_id
        self.stripe.sessions[old]["status"] = "open"
        EventBooking.objects.update(stripe_session_id="cs_test_newersessionxxxxxx")
        self.stripe.pay(old)
        self.post_event("checkout.session.completed", old)
        self.assertEqual(len(self.stripe.refunds), 1)
        self.assertEqual(EventBooking.objects.get().status, EventBooking.Status.HELD)

    def test_release_expires_the_stripe_session(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        session_id = EventBooking.objects.get().stripe_session_id
        res = self.client.delete(f"{RELEASE}?hold_token={token}")
        self.assertTrue(res.data["released"])
        self.assertIn(session_id, self.stripe.expired)
        self.assertFalse(EventBooking.objects.exists())

    def test_release_after_payment_confirms_instead(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        session_id = EventBooking.objects.get().stripe_session_id
        self.stripe.pay(session_id)
        res = self.client.delete(f"{RELEASE}?hold_token={token}")
        self.assertFalse(res.data["released"])
        self.assertTrue(res.data["paid"])
        self.assertEqual(EventBooking.objects.get().status, EventBooking.Status.CONFIRMED)

    def test_expired_session_webhook_frees_the_slot(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        session_id = EventBooking.objects.get().stripe_session_id
        self.stripe.sessions[session_id]["status"] = "expired"
        self.post_event("checkout.session.expired", session_id)
        self.assertFalse(EventBooking.objects.exists())
        self.assertEqual(self.hold().status_code, 201)

    def test_date_blocked_mid_checkout_refuses_the_booking(self):
        token = self.hold().data["hold_token"]
        BlockedDate.objects.create(date=self.date)
        res = self.book(token)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.stripe.create_calls, [])

    def test_price_uses_exact_decimal_rounding(self):
        config = EventConfig.load()
        config.base_price = Decimal("250.10")
        config.band_2_price = Decimal("50.20")
        config.save()
        self.assertEqual(event_price(config, 30), Decimal("300.30"))
        token = self.hold().data["hold_token"]
        with mock.patch("events.views.book.distance_from_cambridge", return_value=30.0):
            self.book(token)
        self.assertEqual(self.stripe.create_calls[-1]["line_items"][0]["price_data"]["unit_amount"], 30030)


class AdminBookingTests(BookingTestBase):
    def setUp(self):
        super().setUp()
        self.staff = get_user_model().objects.create_user("staff", password="pw-staff-1234", is_staff=True)
        self.admin = self.client_class()
        self.admin.force_login(self.staff)

    def test_paid_booking_cannot_be_cancelled_without_refund(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        booking = EventBooking.objects.get()
        self.stripe.pay(booking.stripe_session_id)
        self.post_event("checkout.session.completed", booking.stripe_session_id)
        res = self.admin.patch(f"/api/v1/admin/bookings/{booking.id}", {"status": "cancelled"}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.admin.patch(f"/api/v1/admin/bookings/{booking.id}", {"status": "held"}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.admin.post(f"/api/v1/admin/bookings/{booking.id}/refund", {"confirm": True}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        booking.refresh_from_db()
        self.assertEqual(booking.status, EventBooking.Status.CANCELLED)

    def test_cancelling_a_hold_expires_its_session(self):
        token = self.hold().data["hold_token"]
        self.book(token)
        booking = EventBooking.objects.get()
        res = self.admin.patch(f"/api/v1/admin/bookings/{booking.id}", {"status": "cancelled"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn(booking.stripe_session_id, self.stripe.expired)
        self.assertEqual(EventBooking.objects.get().status, EventBooking.Status.CANCELLED)

    def test_blocking_a_date_releases_holds_and_reports_paid_bookings(self):
        held = self.hold().data["hold_token"]
        self.book(held)
        held_session = EventBooking.objects.get().stripe_session_id
        other_slot = TimeSlot.objects.create(label="Evening", start_time=time(18), end_time=time(21))
        paid_token = self.hold(slot=other_slot).data["hold_token"]
        self.book(paid_token)
        paid = EventBooking.objects.get(hold_token=paid_token)
        self.stripe.pay(paid.stripe_session_id)
        self.post_event("checkout.session.completed", paid.stripe_session_id)

        res = self.admin.post("/api/v1/admin/blocked-dates", {"date": self.date.isoformat(), "reason": "Closed"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["released_holds"], 1)
        self.assertEqual(res.data["confirmed_bookings"], 1)
        self.assertIn(held_session, self.stripe.expired)
        self.assertFalse(EventBooking.objects.filter(hold_token=held).exists())
        dup = self.admin.post("/api/v1/admin/blocked-dates", {"date": self.date.isoformat()}, format="json")
        self.assertEqual(dup.status_code, 400)

    def test_time_slot_validation_and_delete_guard(self):
        bad = self.admin.post("/api/v1/admin/time-slots", {"label": "X", "start_time": "14:00", "end_time": "12:00"}, format="json")
        self.assertEqual(bad.status_code, 400)
        bad = self.admin.post("/api/v1/admin/time-slots", {"label": "X", "start_time": "10:00", "end_time": "12:00", "available_days": "1,9"}, format="json")
        self.assertEqual(bad.status_code, 400)
        ok = self.admin.post("/api/v1/admin/time-slots", {"label": "X", "start_time": "10:00", "end_time": "12:00", "available_days": "4, 2,2"}, format="json")
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertEqual(ok.data["available_days"], "2,4")

        self.hold()
        res = self.admin.delete(f"/api/v1/admin/time-slots/{self.slot.id}")
        self.assertEqual(res.status_code, 409)
        self.assertTrue(TimeSlot.objects.filter(id=self.slot.id).exists())

    def test_event_config_validation(self):
        res = self.admin.patch("/api/v1/admin/event-config", {"min_guests": 600, "max_guests": 500}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.admin.patch("/api/v1/admin/event-config", {"band_2_miles": 10}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.admin.patch("/api/v1/admin/event-config", {"base_price": "275.00"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)

    def test_admin_filters_and_search(self):
        token = self.hold().data["hold_token"]
        self.book(token, customer_name="Grace Hopper", customer_email="grace@example.com")
        res = self.admin.get("/api/v1/admin/bookings", {"search": "hopper"})
        self.assertEqual(res.data["count"], 1)
        res = self.admin.get("/api/v1/admin/bookings", {"search": "nobody"})
        self.assertEqual(res.data["count"], 0)
        res = self.admin.get("/api/v1/admin/bookings", {"status": "confirmed"})
        self.assertEqual(res.data["count"], 0)
        res = self.admin.get("/api/v1/admin/bookings", {"status": "held"})
        self.assertEqual(res.data["count"], 1)

    def test_non_staff_cannot_reach_admin_endpoints(self):
        customer = get_user_model().objects.create_user("cust", password="pw-cust-1234")
        client = self.client_class()
        client.force_login(customer)
        for url in ("/api/v1/admin/bookings", "/api/v1/admin/orders", "/api/v1/admin/event-config", "/auth/dashboard"):
            path = url if url.startswith("/api") else f"/api/v1{url}"
            self.assertIn(client.get(path).status_code, (401, 403), path)
            self.assertIn(self.client_class().get(path).status_code, (401, 403), path)
