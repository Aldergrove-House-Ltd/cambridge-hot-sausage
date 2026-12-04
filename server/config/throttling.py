"""Shared DRF throttles.

Server-side rendering exemption
-------------------------------
The Next.js server fetches public data (products, categories, reviews,
gallery) while rendering pages. Those requests all come from the one
Next.js server address, so without an exemption every visitor's page
render counts against a single anonymous bucket, and a busy product page
starts answering 429 (which the page then shows as "not found").

The Next.js server sends ``X-Internal-Token: <INTERNAL_API_TOKEN>`` on
those fetches. A request with the right token on a safe method (GET,
HEAD, OPTIONS) skips the general anon/user throttles. Writes are never
exempt, and the token is compared in constant time.
"""

import hmac

from django.conf import settings
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

INTERNAL_TOKEN_HEADER = "HTTP_X_INTERNAL_TOKEN"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def is_internal_render_request(request) -> bool:
    expected = getattr(settings, "INTERNAL_API_TOKEN", "") or ""
    if not expected or request.method not in SAFE_METHODS:
        return False
    supplied = request.META.get(INTERNAL_TOKEN_HEADER, "") or ""
    return bool(supplied) and hmac.compare_digest(supplied.encode(), expected.encode())


class AnonThrottle(AnonRateThrottle):
    def allow_request(self, request, view):
        if is_internal_render_request(request):
            return True
        return super().allow_request(request, view)


class UserThrottle(UserRateThrottle):
    def allow_request(self, request, view):
        if is_internal_render_request(request):
            return True
        return super().allow_request(request, view)


class ScopedAnonThrottle(AnonRateThrottle):
    """Per-client limit for one public write endpoint.

    Subclasses set ``scope``; the rate comes from
    ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"][scope]`` so it can be tuned
    per environment without code changes.
    """

    scope = "anon"


class ContactThrottle(ScopedAnonThrottle):
    scope = "contact"


class NewsletterThrottle(ScopedAnonThrottle):
    scope = "newsletter"


class ProductReviewThrottle(ScopedAnonThrottle):
    scope = "product_review"


class CheckoutThrottle(ScopedAnonThrottle):
    scope = "checkout"


class EventsHoldThrottle(ScopedAnonThrottle):
    scope = "events_hold"


class EventsBookThrottle(ScopedAnonThrottle):
    scope = "events_book"


class EventsPriceThrottle(ScopedAnonThrottle):
    scope = "events_price"
