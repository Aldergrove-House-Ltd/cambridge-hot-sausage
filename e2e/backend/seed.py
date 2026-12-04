"""Seed the fresh E2E database: staff/customer accounts from
fixtures/test-users.json, event pricing and time slots, and a small shop.

Run by scripts/backend.mjs after `migrate`; tests add their own data through
fixtures.py so they never depend on each other.
"""

import json
from datetime import time
from decimal import Decimal

import _django  # noqa: F401  (sets up Django)
from django.contrib.auth import get_user_model

from events.models import EventConfig, TimeSlot
from shop.models import Category, Product, ProductVariant

users = json.loads((_django.E2E_DIR / "fixtures" / "test-users.json").read_text())
User = get_user_model()


def make_user(spec, **flags):
    user = User.objects.create_user(spec["username"], email=spec.get("email", ""), password=spec["password"], **flags)
    return user


make_user(users["admin"], is_staff=True, is_superuser=True)
make_user(users["staffUi"], is_staff=True)
make_user(users["customer"])  # a real account, but not staff

config = EventConfig.load()
config.base_price = Decimal("250.00")
config.band_1_miles, config.band_2_miles, config.band_3_miles, config.band_4_miles = 25, 50, 100, 200
config.band_1_price, config.band_2_price = Decimal("0"), Decimal("50.00")
config.band_3_price, config.band_4_price = Decimal("120.00"), Decimal("250.00")
config.max_radius_miles = 200
config.min_guests, config.max_guests = 10, 500
config.hold_duration_minutes = 5
config.save()

TimeSlot.objects.create(label="Lunch", start_time=time(12), end_time=time(15), order=0)
TimeSlot.objects.create(label="Evening", start_time=time(18), end_time=time(22), order=1)

sauces = Category.objects.create(name="Sauces", slug="sauces", description="Toppings and sauces")
kits = Category.objects.create(name="Kits", slug="kits", description="Hot dog kits")

classic = Product.objects.create(
    name="Fitzroy Classic Kit",
    slug="fitzroy-classic-kit",
    description="Everything for **four** classic hot dogs.\n\n- Sausages\n- Rolls\n- Onions",
    is_active=True,
    is_featured=True,
)
classic.categories.add(kits)
ProductVariant.objects.create(product=classic, name="Four pack", sku="E2E-CLASSIC-4", price=Decimal("12.50"), stock=100000)

mustard = Product.objects.create(
    name="Barrow Mustard",
    slug="barrow-mustard",
    description="Our own mustard.",
    is_active=True,
    is_featured=True,
)
mustard.categories.add(sauces)
ProductVariant.objects.create(product=mustard, name="Jar", sku="E2E-MUSTARD-JAR", price=Decimal("4.50"), stock=100000)
ProductVariant.objects.create(product=mustard, name="Big jar", sku="E2E-MUSTARD-BIG", price=Decimal("7.00"), stock=100000)

print("seeded")
