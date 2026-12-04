from django.contrib import admin

from .models import GalleryPhoto


@admin.register(GalleryPhoto)
class GalleryPhotoAdmin(admin.ModelAdmin):
    """Fallback view; staff normally use the Homepage photos page in /admin."""

    list_display = ("__str__", "order", "is_visible", "width", "height", "created_at")
    list_editable = ("order", "is_visible")
    readonly_fields = ("width", "height", "created_at", "updated_at")
