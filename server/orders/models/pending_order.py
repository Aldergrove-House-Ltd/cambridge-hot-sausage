import uuid
from datetime import timedelta

from django.db import models
from django.utils import timezone

from shop.models.base import TimeStampedModel


class PendingOrder(TimeStampedModel):
    """
    Cart snapshot stored at checkout-creation, consumed by the Stripe
    webhook when payment completes.

    Replaces the previous approach of packing the cart into Stripe
    metadata as a `|`/`:`-joined string — that path was vulnerable to
    SKU injection (admin-controlled values containing the separator)
    and capped at 500 chars per metadata value, which translated to a
    hard limit on cart size.

    Lifecycle:
      1. /checkout creates the row and records the buyer_id (also passed
         into Stripe metadata for the success-page cookie check).
      2. Webhook reads PendingOrder by `pending_id` (in metadata), builds
         the Order + OrderItems from `cart_snapshot`, and sets
         `consumed_at`.
      3. Anything still unconsumed past `expires_at` is garbage-collected.

    Stock reservation:
      While the customer is on Stripe, the row holds StockReservation rows
      for its variants. A reservation counts against available stock until
      the order is fulfilled (`consumed_at`), the checkout is cancelled,
      superseded or expires on Stripe (`released_at`), or `reserved_until`
      passes. `reserved_until` outlives the Stripe session by a few minutes,
      so stock is never handed to someone else while a payment can still
      complete.

    The row itself is kept for `PENDING_TTL` so a late or retried webhook
    can still be fulfilled from the snapshot.
    """

    PENDING_TTL = timedelta(days=7)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    buyer_id = models.CharField(max_length=64, db_index=True)
    cart_snapshot = models.JSONField()
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    stripe_session_id = models.CharField(max_length=255, blank=True, db_index=True)
    reserved_until = models.DateTimeField(null=True, blank=True, db_index=True)
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["expires_at"]),
            models.Index(fields=["consumed_at"]),
        ]

    def __str__(self):
        state = "consumed" if self.consumed_at else "pending"
        return f"PendingOrder {self.id.hex[:8]} ({state})"

    @classmethod
    def default_expires_at(cls):
        return timezone.now() + cls.PENDING_TTL

    @classmethod
    def cleanup_expired(cls):
        """Delete unconsumed expired rows. Called on a debounced hot path."""
        cls.objects.filter(
            consumed_at__isnull=True,
            expires_at__lt=timezone.now(),
        ).delete()

    @classmethod
    def open_q(cls, now=None):
        """Rows whose stock reservation is still in force."""
        now = now or timezone.now()
        return models.Q(
            consumed_at__isnull=True,
            released_at__isnull=True,
            reserved_until__gt=now,
        )

    @property
    def is_open(self):
        return (
            self.consumed_at is None
            and self.released_at is None
            and self.reserved_until is not None
            and self.reserved_until > timezone.now()
        )


class StockReservation(models.Model):
    """Units of one variant held for a checkout in progress."""

    pending_order = models.ForeignKey(
        PendingOrder,
        on_delete=models.CASCADE,
        related_name="reservations",
    )
    variant = models.ForeignKey(
        "shop.ProductVariant",
        on_delete=models.CASCADE,
        related_name="reservations",
    )
    quantity = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["pending_order", "variant"],
                name="uniq_reservation_per_variant",
            ),
        ]

    def __str__(self):
        return f"{self.quantity} x variant {self.variant_id} for {self.pending_order_id}"
