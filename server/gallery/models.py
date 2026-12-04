from django.db import models

# The homepage carousel shows at most this many visible photos, in order.
HOMEPAGE_LIMIT = 20


class GalleryPhoto(models.Model):
    """A photo in the homepage carousel ("Moments from the barrow").

    Staff manage these on the admin's Homepage photos page, so the carousel can
    change without a developer. Uploads are re-encoded on the way in (see
    images.py). The starter photos ship with the website itself, so their rows
    point at a bundled file instead of an upload.
    """

    image = models.ImageField(upload_to="gallery/%Y/%m/", blank=True)
    bundled_src = models.CharField(
        max_length=200,
        blank=True,
        help_text="Starter photo bundled with the website, e.g. /img/moments/barrow-today.webp. Empty for uploads.",
    )
    alt_text = models.CharField(
        max_length=200,
        blank=True,
        help_text="What the photo shows, for screen readers. Also its caption on the homepage.",
    )
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    order = models.PositiveIntegerField(default=0, db_index=True)
    is_visible = models.BooleanField(
        default=True,
        help_text="Hidden photos stay here but are left off the homepage.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "homepage photo"

    @property
    def src(self):
        """URL of the photo: the upload's (relative /media/... locally, absolute
        on S3) or the bundled file's path on the website."""
        if self.image:
            return self.image.url
        return self.bundled_src

    def __str__(self):
        return self.alt_text or self.bundled_src or self.image.name or f"Photo {self.pk}"
