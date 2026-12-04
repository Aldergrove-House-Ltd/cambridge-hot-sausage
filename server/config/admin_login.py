"""Rate limit for the Django admin login (/django-admin/login/).

The staff API login is throttled per client and per username; the Django
admin login form accepted unlimited attempts, so password guessing simply
moved there. This wraps the admin login view with the same two limits and
shares their counters, so alternating between the two forms gains nothing.
"""

from django.http import HttpResponse
from rest_framework.throttling import SimpleRateThrottle

from authentication.throttles import LoginRateThrottle


class _AdminFormUsernameThrottle(SimpleRateThrottle):
    scope = "login_username"

    def get_cache_key(self, request, view):
        username = (request.POST.get("username") or "").strip().lower()
        if not username:
            return None
        return self.cache_format % {"scope": self.scope, "ident": username}


def throttle_admin_login(login_view):
    def throttled_login(request, extra_context=None):
        if request.method == "POST":
            for throttle in (LoginRateThrottle(), _AdminFormUsernameThrottle()):
                if not throttle.allow_request(request, None):
                    wait = throttle.wait()
                    response = HttpResponse(
                        "Too many login attempts. Please wait a minute and try again.",
                        status=429,
                        content_type="text/plain; charset=utf-8",
                    )
                    if wait:
                        response["Retry-After"] = str(int(wait) + 1)
                    return response
        return login_view(request, extra_context)

    return throttled_login
