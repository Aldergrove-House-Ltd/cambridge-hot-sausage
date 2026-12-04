"""Re-encoding of uploaded product and category images.

Uploads are decoded and saved again by Pillow rather than stored as sent:

* nothing but pixels survives, so a file that is also valid HTML/JS (a
  "polyglot") or carries a script in metadata can't be served back;
* the stored name always ends in the real format's extension, whatever
  the uploader called it (``photo.html`` that is really a PNG is stored as
  ``photo.png`` and served as an image);
* EXIF metadata (phone GPS position, camera serial) is dropped;
* the image is turned upright and scaled to at most MAX_EDGE pixels.

Images with transparency stay PNG so cut-out product shots keep it; the
rest become JPEG.
"""

from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.utils.text import slugify
from PIL import Image, ImageOps

MAX_EDGE = 2400
# Larger uploads are refused before Pillow decodes them (image-bomb DoS).
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def validate_and_reencode(value):
    """Serializer helper: size check, then re-encode."""
    from rest_framework import serializers

    if getattr(value, "size", 0) > MAX_UPLOAD_BYTES:
        raise serializers.ValidationError(f"File too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
    try:
        return reencode_upload(value)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise serializers.ValidationError("Upload a valid image.")


def _has_alpha(image) -> bool:
    return image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info)


def reencode_upload(upload) -> ContentFile:
    upload.seek(0)
    with Image.open(upload) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        if _has_alpha(image):
            image.convert("RGBA").save(buffer, "PNG", optimize=True)
            extension = "png"
        else:
            image.convert("RGB").save(buffer, "JPEG", quality=88, optimize=True, progressive=True)
            extension = "jpg"
    stem = slugify(Path(getattr(upload, "name", "") or "image").stem)[:60] or "image"
    return ContentFile(buffer.getvalue(), name=f"{stem}.{extension}")
