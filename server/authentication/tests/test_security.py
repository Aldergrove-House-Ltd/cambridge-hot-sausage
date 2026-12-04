"""Login, admin access, throttling and upload hardening."""

import tempfile
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle

from orders.models import Order
from shop.models import Product, ProductImage, ProductVariant

LOGIN = "/api/v1/auth/login"


def rates(**overrides):
    return mock.patch.object(SimpleRateThrottle, "THROTTLE_RATES", {**SimpleRateThrottle.THROTTLE_RATES, **overrides})


class LoginTests(APITestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.staff = User.objects.create_user("staff", password="Staff-pass-123", is_staff=True)
        self.customer = User.objects.create_user("customer", password="Customer-pass-123")

    def test_customer_password_is_indistinguishable_from_a_wrong_one(self):
        wrong = self.client.post(LOGIN, {"username": "customer", "password": "nope"}, format="json")
        right = self.client.post(LOGIN, {"username": "customer", "password": "Customer-pass-123"}, format="json")
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(right.status_code, 401)
        self.assertEqual(wrong.data, right.data)
        self.assertNotIn("sessionid", right.cookies)

    def test_staff_login_and_me(self):
        res = self.client.post(LOGIN, {"username": "staff", "password": "Staff-pass-123"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)

    def test_me_refuses_a_customer_session(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 403)

    def test_login_is_throttled_per_username_across_addresses(self):
        with rates(login="1000/minute", login_username="3/minute"):
            codes = [
                self.client.post(LOGIN, {"username": "staff", "password": "x"}, format="json",
                                 REMOTE_ADDR=f"10.0.0.{i}").status_code
                for i in range(4)
            ]
        self.assertEqual(codes, [401, 401, 401, 429])

    def test_spoofed_forwarded_for_does_not_reset_the_ip_limit(self):
        """With one trusted proxy only the address it appended counts; a
        client inventing X-Forwarded-For values gets no fresh bucket."""
        with rates(login="3/minute", login_username="1000/minute"):
            codes = [
                self.client.post(LOGIN, {"username": f"user{i}", "password": "x"}, format="json",
                                 HTTP_X_FORWARDED_FOR=f"203.0.113.{i}, 198.51.100.7").status_code
                for i in range(4)
            ]
        self.assertEqual(codes[-1], 429)

    def test_django_admin_login_is_throttled(self):
        with rates(login="3/minute", login_username="1000/minute"):
            codes = [
                self.client.post("/django-admin/login/", {"username": f"u{i}", "password": "x"}).status_code
                for i in range(4)
            ]
        self.assertEqual(codes[-1], 429)
        self.assertNotIn(429, codes[:3])

    def test_csrf_is_enforced_for_staff_writes(self):
        from rest_framework.test import APIClient

        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.staff)
        res = client.patch("/api/v1/admin/event-config", {"base_price": "1.00"}, format="json")
        self.assertEqual(res.status_code, 403)


@override_settings(INTERNAL_API_TOKEN="internal-token-for-tests")
class InternalTokenTests(APITestCase):
    def setUp(self):
        cache.clear()

    def test_render_requests_with_the_token_skip_the_anon_limit(self):
        with rates(anon="2/minute"):
            plain = [self.client.get("/api/v1/shop/products").status_code for _ in range(3)]
            internal = [
                self.client.get("/api/v1/shop/products", HTTP_X_INTERNAL_TOKEN="internal-token-for-tests").status_code
                for _ in range(5)
            ]
            wrong = self.client.get("/api/v1/shop/products", HTTP_X_INTERNAL_TOKEN="guess").status_code
        self.assertEqual(plain, [200, 200, 429])
        self.assertEqual(set(internal), {200})
        self.assertEqual(wrong, 429)

    def test_the_token_never_exempts_writes(self):
        with rates(contact="1/hour"):
            body = {"name": "A", "email": "a@example.com", "subject": "Hello", "message": "Hello there, a question."}
            first = self.client.post("/api/v1/contact", body, format="json",
                                     HTTP_X_INTERNAL_TOKEN="internal-token-for-tests")
            second = self.client.post("/api/v1/contact", body, format="json",
                                      HTTP_X_INTERNAL_TOKEN="internal-token-for-tests")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 429)


def png_bytes(size=(40, 30), mode="RGB", exif=False):
    buffer = BytesIO()
    image = Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30))
    kwargs = {}
    if exif:
        data = Image.Exif()
        data[0x010F] = "SecretCam"  # Make
        kwargs["exif"] = data.tobytes()
    image.save(buffer, "PNG" if mode == "RGBA" or not exif else "JPEG", **kwargs)
    return buffer.getvalue()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="chs-test-media-"))
class AdminShopTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.staff = get_user_model().objects.create_user("staff", password="Staff-pass-123", is_staff=True)
        self.client.force_login(self.staff)
        self.product = Product.objects.create(name="Mustard", description="")

    def test_duplicate_and_unsluggable_names(self):
        res = self.client.post("/api/v1/admin/products", {"name": "Mustard"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["slug"], "mustard-2")
        res = self.client.post("/api/v1/admin/products", {"name": "热狗"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["slug"], "product")
        res = self.client.post("/api/v1/admin/products", {"name": "Other", "slug": "mustard"}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.client.post("/api/v1/admin/categories", {"name": "Sauces", "slug": "sauces"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        res = self.client.post("/api/v1/admin/categories", {"name": "Sauces again", "slug": "sauces"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_variant_price_must_be_chargeable(self):
        url = f"/api/v1/admin/products/{self.product.id}/variants"
        for price in ("-1.00", "0", "1000000.00"):
            res = self.client.post(url, {"name": "Bad", "price": price, "stock": 1}, format="json")
            self.assertEqual(res.status_code, 400, price)
        res = self.client.post(url, {"name": "Good", "price": "3.20", "stock": 1}, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(ProductVariant.objects.get().price, Decimal("3.20"))

    def test_image_upload_is_reencoded_with_a_safe_name(self):
        url = f"/api/v1/admin/products/{self.product.id}/images"
        html = SimpleUploadedFile("evil.html", png_bytes(), content_type="text/html")
        self.assertEqual(self.client.post(url, {"image": html}, format="multipart").status_code, 400)
        # A JPEG (with camera EXIF) named .png is stored under its real format.
        upload = SimpleUploadedFile("photo.png", png_bytes(exif=True), content_type="image/png")
        res = self.client.post(url, {"image": upload, "alt_text": "x"}, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        stored = ProductImage.objects.get()
        self.assertTrue(stored.image.name.endswith(".jpg"), stored.image.name)
        with Image.open(stored.image.path) as saved:
            self.assertNotIn(0x010F, saved.getexif())
        stored.image.delete(save=False)

    def test_transparent_images_stay_png_and_garbage_is_refused(self):
        url = f"/api/v1/admin/products/{self.product.id}/images"
        res = self.client.post(url, {"image": SimpleUploadedFile("cut.png", png_bytes(mode="RGBA"))}, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        image = ProductImage.objects.get()
        self.assertTrue(image.image.name.endswith(".png"))
        image.image.delete(save=False)
        res = self.client.post(url, {"image": SimpleUploadedFile("x.png", b"<script>alert(1)</script>")}, format="multipart")
        self.assertEqual(res.status_code, 400)

    def test_orders_cannot_be_cancelled_without_a_refund(self):
        order = Order.objects.create(
            stripe_session_id="cs_test_x", status=Order.Status.PAID, customer_email="a@example.com",
            subtotal=Decimal("1"), total=Decimal("1"),
        )
        url = f"/api/v1/admin/orders/{order.id}"
        self.assertEqual(self.client.patch(url, {"status": "cancelled"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"status": "pending"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"status": "shipped"}, format="json").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/admin/orders", {"status": "shipped"}).data["count"], 1)
        self.assertEqual(self.client.get("/api/v1/admin/orders", {"status": "paid"}).data["count"], 0)
        self.assertEqual(self.client.get("/api/v1/admin/orders", {"search": "a@example"}).data["count"], 1)
        dashboard = self.client.get("/api/v1/auth/dashboard").data
        self.assertEqual(dashboard["total_revenue"], 1.0, "shipped orders still count as revenue")
