"""An in-memory stand-in for the parts of Stripe the site uses.

Patches the stripe-python classes themselves, so every call site (views,
services, webhook) talks to the same fake without per-module patching.
"""

import hashlib
import hmac
import json
import secrets
import time
from unittest import mock

import stripe
from stripe import StripeObject


def _obj(data):
    return StripeObject.construct_from(json.loads(json.dumps(data)), "sk_test_fake")


def sign_payload(payload: str, secret: str, timestamp: int | None = None) -> str:
    """A Stripe-Signature header value, computed as Stripe does."""
    timestamp = int(time.time()) if timestamp is None else timestamp
    digest = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def event_payload(event_type: str, session: dict) -> str:
    return json.dumps({
        "id": "evt_" + secrets.token_hex(12),
        "object": "event",
        "type": event_type,
        "data": {"object": session},
    })


class FakeStripe:
    def __init__(self):
        self.sessions = {}
        self.refunds = []
        self.expired = []
        self.create_calls = []
        self.fail_create = None
        self.fail_expire = None

    # ── lifecycle ───────────────────────────────────────────────
    def start(self):
        self._patchers = [
            mock.patch("stripe.checkout.Session.create", side_effect=self._create),
            mock.patch("stripe.checkout.Session.retrieve", side_effect=self._retrieve),
            mock.patch("stripe.checkout.Session.expire", side_effect=self._expire),
            mock.patch("stripe.checkout.Session.list_line_items", side_effect=self._line_items),
            mock.patch("stripe.Refund.create", side_effect=self._refund),
        ]
        for patcher in self._patchers:
            patcher.start()
        return self

    def stop(self):
        for patcher in self._patchers:
            patcher.stop()

    # ── helpers for tests ───────────────────────────────────────
    def pay(self, session_id, email="buyer@example.com", name="Ada Lovelace"):
        session = self.sessions[session_id]
        session.update(
            status="complete",
            payment_status="paid",
            customer_details={
                "email": email,
                "name": name,
                "phone": "+447400123456",
                "address": {"line1": "1 Fitzroy Street", "city": "Cambridge", "postal_code": "CB1 1ER", "country": "GB"},
            },
            payment_intent={
                "id": "pi_" + secrets.token_hex(10),
                "object": "payment_intent",
                "latest_charge": {"id": "ch_x", "receipt_url": "https://pay.stripe.com/receipts/test"},
            },
        )
        if session.get("_shipping"):
            session["shipping_cost"] = {"amount_total": 350}
            session["amount_total"] = session["amount_subtotal"] + 350
            session["collected_information"] = {
                "shipping_details": {
                    "name": name,
                    "address": {
                        "line1": "1 Fitzroy Street", "line2": None, "city": "Cambridge",
                        "postal_code": "CB1 1ER", "country": "GB",
                    },
                },
            }
        return session

    def session_dict(self, session_id):
        return json.loads(json.dumps(self.sessions[session_id]))

    def last_session_id(self):
        return list(self.sessions)[-1]

    # ── fakes ───────────────────────────────────────────────────
    def _create(self, **params):
        self.create_calls.append(params)
        if self.fail_create:
            raise self.fail_create
        session_id = "cs_test_" + secrets.token_hex(16)
        subtotal = sum(li["price_data"]["unit_amount"] * li["quantity"] for li in params["line_items"])
        self.sessions[session_id] = {
            "id": session_id,
            "object": "checkout.session",
            "url": f"https://checkout.stripe.com/c/pay/{session_id}",
            "status": "open",
            "payment_status": "unpaid",
            "metadata": params.get("metadata", {}),
            "amount_subtotal": subtotal,
            "amount_total": subtotal,
            "currency": "gbp",
            "customer_details": None,
            "payment_intent": None,
            "expires_at": params.get("expires_at"),
            "success_url": params.get("success_url"),
            "cancel_url": params.get("cancel_url"),
            "_shipping": bool(params.get("shipping_options")),
            "_line_items": params["line_items"],
        }
        return _obj(self.sessions[session_id])

    def _retrieve(self, session_id, **_):
        if session_id not in self.sessions:
            raise stripe.InvalidRequestError(f"No such checkout.session: '{session_id}'", "id")
        return _obj(self.sessions[session_id])

    def _expire(self, session_id, **_):
        if self.fail_expire:
            raise self.fail_expire
        session = self.sessions.get(session_id)
        if session is None:
            raise stripe.InvalidRequestError(f"No such checkout.session: '{session_id}'", "id")
        if session["status"] != "open":
            raise stripe.InvalidRequestError("Only Checkout Sessions with a status of open can be expired.", None)
        session["status"] = "expired"
        self.expired.append(session_id)
        return _obj(session)

    def _line_items(self, session_id, **_):
        session = self.sessions[session_id]
        data = []
        for li in session["_line_items"]:
            pd = li["price_data"]
            data.append({
                "quantity": li["quantity"],
                "description": pd["product_data"]["name"],
                "amount_subtotal": pd["unit_amount"] * li["quantity"],
                "price": {
                    "unit_amount": pd["unit_amount"],
                    "product": {
                        "name": pd["product_data"]["name"],
                        "description": pd["product_data"].get("description", ""),
                        "metadata": pd["product_data"].get("metadata", {}),
                    },
                },
            })
        return _obj({"object": "list", "data": data})

    def _refund(self, **params):
        key = params.get("idempotency_key")
        for previous in self.refunds:
            if key and previous.get("idempotency_key") == key:
                return _obj(previous["_result"])
        result = {"id": "re_" + secrets.token_hex(8), "status": "succeeded", "amount": 25000}
        self.refunds.append({**params, "_result": result})
        return _obj(result)
