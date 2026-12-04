from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from config.admin_login import throttle_admin_login

# Must happen before admin.site.urls is read below.
admin.site.login = throttle_admin_login(admin.site.login)


def serve_media(request, path, document_root=None):
    """Serve an uploaded file with headers that stop it acting as a page.

    Uploads are re-encoded images, but older files (or a future upload
    path) could be anything; on this origin a served HTML file would run
    with the admin's cookies. The sandbox CSP and nosniff keep any such
    file inert while images still display normally.
    """
    response = serve(request, path, document_root=document_root)
    response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response


urlpatterns = [
    # Django's own admin lives under /django-admin/ so Next.js can own
    # the user-facing /admin/* routes (custom React admin UI).
    path("django-admin/", admin.site.urls),
    path("api/v1/shop/", include("shop.urls")),
    path("api/v1/orders/", include("orders.urls")),
    path("api/v1/contact", include("contact.urls")),
    path("api/v1/newsletter/", include("newsletter.urls")),
    path("api/v1/events/", include("events.urls")),
    path("api/v1/auth/", include("authentication.urls")),
    path("api/v1/admin/", include("authentication.admin_urls")),
    path("api/v1/reviews/", include("reviews.urls")),
    path("api/v1/gallery/", include("gallery.urls")),
    # Django's static() helper is a no-op when DEBUG=False, so register serve
    # directly. Fine for low-traffic; swap to S3 (BUCKET_ENDPOINT) later.
    re_path(r"^media/(?P<path>.*)$", serve_media, {"document_root": settings.MEDIA_ROOT}),
]
