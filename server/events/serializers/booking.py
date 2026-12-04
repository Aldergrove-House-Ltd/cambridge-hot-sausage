import math

from rest_framework import serializers

from orders.services.buyer import SUPPORTED_LOCALES


class LatitudeField(serializers.FloatField):
    """A finite latitude. DRF's FloatField accepts "nan" and "inf" strings,
    which slip past min/max checks (every comparison with NaN is false)."""

    bound = 90.0

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not math.isfinite(value) or not -self.bound <= value <= self.bound:
            raise serializers.ValidationError("Enter a valid coordinate.")
        return value


class LongitudeField(LatitudeField):
    bound = 180.0


class HoldDateSerializer(serializers.Serializer):
    date = serializers.DateField()
    time_slot_id = serializers.IntegerField(min_value=1)


class CalculatePriceSerializer(serializers.Serializer):
    lat = LatitudeField()
    lng = LongitudeField()


class ConfirmBookingSerializer(serializers.Serializer):
    hold_token = serializers.CharField(max_length=64)
    lat = LatitudeField()
    lng = LongitudeField()
    num_guests = serializers.IntegerField(min_value=1, max_value=100000)
    notes = serializers.CharField(required=False, default="", allow_blank=True, max_length=2000)
    customer_name = serializers.CharField(max_length=200)
    customer_email = serializers.EmailField()
    customer_phone = serializers.CharField(max_length=20, required=False, default="", allow_blank=True)
    locale = serializers.ChoiceField(choices=sorted(SUPPORTED_LOCALES), required=False, default="en")
