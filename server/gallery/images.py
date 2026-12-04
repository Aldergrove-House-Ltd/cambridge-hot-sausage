"""Re-encoding of uploaded gallery photos."""

from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.utils.text import slugify
from PIL import Image, ImageOps

# Phones produce 3-12 MB photos; anything much bigger is more likely a mistake
# (or an image bomb) than a photo.
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# Long side of the stored photo. The carousel shows photos at most ~1100 px
# tall on high-density screens, and Next.js serves smaller sizes from this.
MAX_EDGE = 2000


def normalise(upload):
    """Return (ContentFile, width, height) for an uploaded photo: turned the
    right way up, scaled to at most MAX_EDGE px on its long side, saved as a
    JPEG without metadata. Phone photos often carry their GPS location, and
    this is a public website."""
    with Image.open(upload) as source:
        image = ImageOps.exif_transpose(source)
        if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.getchannel("A"))
            image = flat
        else:
            image = image.convert("RGB")
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, "JPEG", quality=85, optimize=True, progressive=True)
        width, height = image.size
    stem = slugify(Path(upload.name or "photo").stem)[:60] or "photo"
    return ContentFile(buffer.getvalue(), name=f"{stem}.jpg"), width, height
