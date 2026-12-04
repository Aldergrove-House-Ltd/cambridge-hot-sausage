from django.db import transaction
from django.db.models import F
from rest_framework import serializers

from .images import MAX_UPLOAD_BYTES, normalise
from .models import GalleryPhoto


class GalleryPhotoSerializer(serializers.ModelSerializer):
    """Public: what the homepage carousel needs."""

    src = serializers.CharField(read_only=True)
    alt = serializers.CharField(source="alt_text", read_only=True)

    class Meta:
        model = GalleryPhoto
        fields = ("id", "src", "alt", "width", "height")


class AdminGalleryPhotoSerializer(serializers.ModelSerializer):
    """Admin: upload a photo, then edit its caption and visibility (order
    changes go through the reorder action). The photo itself can't be
    swapped after upload; delete it and upload another instead."""

    image = serializers.ImageField(write_only=True)
    src = serializers.CharField(read_only=True)

    class Meta:
        model = GalleryPhoto
        fields = ("id", "image", "src", "alt_text", "width", "height", "order", "is_visible", "created_at")
        read_only_fields = ("id", "src", "width", "height", "order", "created_at")

    def validate_image(self, value):
        if value.size > MAX_UPLOAD_BYTES:
            raise serializers.ValidationError(
                f"That file is too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."
            )
        return value

    def create(self, validated_data):
        content, width, height = normalise(validated_data.pop("image"))
        photo = GalleryPhoto(**validated_data, width=width, height=height, order=0)
        photo.image.save(content.name, content, save=False)
        # Newest first, like a social feed: the carousel only shows the first
        # few visible photos, so a new one should never land out of sight.
        with transaction.atomic():
            GalleryPhoto.objects.update(order=F("order") + 1)
            photo.save()
        return photo

    def update(self, instance, validated_data):
        validated_data.pop("image", None)
        return super().update(instance, validated_data)
