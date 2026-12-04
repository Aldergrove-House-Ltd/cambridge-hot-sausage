from rest_framework import serializers
from events.models import EventBooking, BlockedDate, EventConfig, TimeSlot


class AdminBookingListSerializer(serializers.ModelSerializer):
    short_id = serializers.SerializerMethodField()

    class Meta:
        model = EventBooking
        fields = ("id", "short_id", "date", "status", "customer_name", "customer_email", "num_guests", "distance_miles", "price", "created_at")

    def get_short_id(self, obj):
        return obj.id.hex[:8]


class AdminBookingDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventBooking
        fields = "__all__"


class AdminBookingStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventBooking
        fields = ("status",)


class AdminBlockedDateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BlockedDate
        fields = ("id", "date", "reason")


class AdminEventConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventConfig
        exclude = ("id",)

    def validate(self, attrs):
        current = self.instance

        def value(name):
            return attrs.get(name, getattr(current, name, None))

        bands = [value(f"band_{n}_miles") for n in range(1, 5)]
        if any(b is None for b in bands) or not all(a < b for a, b in zip(bands, bands[1:])):
            raise serializers.ValidationError("Distance bands must increase (band 1 < band 2 < band 3 < band 4).")
        for n in range(1, 5):
            price = value(f"band_{n}_price")
            if price is not None and price < 0:
                raise serializers.ValidationError({f"band_{n}_price": "Must not be negative."})
        if value("base_price") is not None and value("base_price") < 0:
            raise serializers.ValidationError({"base_price": "Must not be negative."})
        if value("min_guests") > value("max_guests"):
            raise serializers.ValidationError({"min_guests": "Must not exceed the maximum number of guests."})
        if value("max_radius_miles") > bands[-1]:
            raise serializers.ValidationError({"max_radius_miles": "Must not exceed the last distance band."})
        return attrs


class AdminTimeSlotSerializer(serializers.ModelSerializer):
    class Meta:
        model = TimeSlot
        fields = ("id", "label", "start_time", "end_time", "is_active", "order", "available_days")

    def validate_available_days(self, value):
        value = (value or "").replace(" ", "")
        if not value:
            return ""
        parts = value.split(",")
        if not all(p.isdigit() and 0 <= int(p) <= 6 for p in parts):
            raise serializers.ValidationError("Use day numbers 0 (Monday) to 6 (Sunday), separated by commas.")
        return ",".join(str(d) for d in sorted({int(p) for p in parts}))

    def validate(self, attrs):
        start = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end = attrs.get("end_time", getattr(self.instance, "end_time", None))
        if start and end and start >= end:
            raise serializers.ValidationError({"end_time": "The slot must end after it starts."})
        return attrs
