from django.urls import path

from orders.views import CancelCheckoutView, CreateCheckoutSessionView, SessionDetailView, stripe_webhook

urlpatterns = [
    path("checkout", CreateCheckoutSessionView.as_view(), name="checkout"),
    path("checkout/cancel", CancelCheckoutView.as_view(), name="checkout-cancel"),
    path("session", SessionDetailView.as_view(), name="session-detail"),
    path("webhook", stripe_webhook, name="stripe-webhook"),
]
