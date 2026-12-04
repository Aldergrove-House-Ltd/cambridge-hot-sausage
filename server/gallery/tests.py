import shutil
import tempfile
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from .images import MAX_EDGE
from .models import HOMEPAGE_LIMIT, GalleryPhoto

MEDIA = tempfile.mkdtemp(prefix="gallery-tests-")
LOCAL_STORAGE = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def jpeg_upload(width=3000, height=2000, name="IMG_0001.JPG", orientation=None):
    image = Image.new("RGB", (width, height), (200, 40, 40))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    if orientation:
        exif[0x0112] = orientation
    buffer = BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/jpeg")


class StarterPhotosTests(TestCase):
    def test_migration_seeds_the_twenty_bundled_photos(self):
        photos = list(GalleryPhoto.objects.all())
        self.assertEqual(len(photos), 20)
        self.assertTrue(all(p.bundled_src.startswith("/img/moments/") for p in photos))
        self.assertTrue(all(p.width and p.height and p.alt_text for p in photos))
        self.assertEqual([p.order for p in photos], list(range(20)))


class PublicListTests(TestCase):
    url = "/api/v1/gallery/photos"

    def setUp(self):
        GalleryPhoto.objects.all().delete()

    def test_lists_visible_photos_in_order(self):
        GalleryPhoto.objects.create(bundled_src="/img/b.webp", width=4, height=3, alt_text="B", order=2)
        GalleryPhoto.objects.create(bundled_src="/img/a.webp", width=3, height=4, alt_text="A", order=1)
        GalleryPhoto.objects.create(bundled_src="/img/h.webp", width=1, height=1, order=0, is_visible=False)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [
                {"id": response.json()[0]["id"], "src": "/img/a.webp", "alt": "A", "width": 3, "height": 4},
                {"id": response.json()[1]["id"], "src": "/img/b.webp", "alt": "B", "width": 4, "height": 3},
            ],
        )

    def test_caps_the_carousel(self):
        GalleryPhoto.objects.bulk_create(
            GalleryPhoto(bundled_src=f"/img/{i}.webp", width=1, height=1, order=i) for i in range(HOMEPAGE_LIMIT + 5)
        )
        self.assertEqual(len(self.client.get(self.url).json()), HOMEPAGE_LIMIT)


@override_settings(MEDIA_ROOT=MEDIA, STORAGES=LOCAL_STORAGE)
class AdminGalleryTests(TestCase):
    url = "/api/v1/admin/gallery"

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.api = APIClient()
        staff = get_user_model().objects.create_user("staff", password="x", is_staff=True)
        self.api.force_authenticate(staff)
        GalleryPhoto.objects.all().delete()
        self.first = GalleryPhoto.objects.create(bundled_src="/img/1.webp", width=1, height=1, order=0)
        self.second = GalleryPhoto.objects.create(bundled_src="/img/2.webp", width=1, height=1, order=1)

    def test_requires_staff(self):
        anonymous = APIClient()
        self.assertIn(anonymous.get(self.url).status_code, (401, 403))
        customer = APIClient()
        customer.force_authenticate(get_user_model().objects.create_user("customer", password="x"))
        self.assertEqual(customer.get(self.url).status_code, 403)

    def test_upload_is_reencoded_upright_small_and_without_metadata(self):
        response = self.api.post(
            self.url,
            {"image": jpeg_upload(3000, 2000, orientation=6), "alt_text": "New one"},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.content)
        photo = GalleryPhoto.objects.get(pk=response.json()["id"])
        # Orientation 6 means "rotate 90°": the stored photo is portrait.
        self.assertEqual((photo.width, photo.height), (MAX_EDGE * 2 // 3, MAX_EDGE))
        with Image.open(photo.image.path) as stored:
            self.assertEqual(stored.format, "JPEG")
            self.assertEqual(stored.size, (photo.width, photo.height))
            self.assertEqual(len(stored.getexif()), 0)
        self.assertTrue(photo.image.name.startswith("gallery/"))
        self.assertTrue(photo.image.name.endswith(".jpg"))
        self.assertEqual(response.json()["src"], photo.image.url)

    def test_new_uploads_go_first(self):
        response = self.api.post(self.url, {"image": jpeg_upload(40, 30)}, format="multipart")
        orders = dict(GalleryPhoto.objects.values_list("pk", "order"))
        self.assertEqual(orders[response.json()["id"]], 0)
        self.assertEqual(orders[self.first.pk], 1)
        self.assertEqual(orders[self.second.pk], 2)

    def test_rejects_files_that_are_not_images(self):
        bogus = SimpleUploadedFile("notes.jpg", b"not an image", content_type="image/jpeg")
        response = self.api.post(self.url, {"image": bogus}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(GalleryPhoto.objects.count(), 2)

    def test_edit_caption_and_visibility(self):
        response = self.api.patch(f"{self.url}/{self.first.pk}", {"alt_text": "Caption", "is_visible": False}, format="json")
        self.assertEqual(response.status_code, 200)
        self.first.refresh_from_db()
        self.assertEqual((self.first.alt_text, self.first.is_visible), ("Caption", False))

    def test_reorder(self):
        third = GalleryPhoto.objects.create(bundled_src="/img/3.webp", width=1, height=1, order=2)
        response = self.api.post(f"{self.url}/reorder", {"ids": [third.pk, self.first.pk]}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["id"] for p in response.json()], [third.pk, self.first.pk, self.second.pk])

    def test_reorder_rejects_bad_input(self):
        for ids in ("nope", [self.first.pk, self.first.pk], [999999], ["1"]):
            response = self.api.post(f"{self.url}/reorder", {"ids": ids}, format="json")
            self.assertEqual(response.status_code, 400, ids)

    def test_delete_removes_the_uploaded_file(self):
        created = self.api.post(self.url, {"image": jpeg_upload(40, 30)}, format="multipart").json()
        photo = GalleryPhoto.objects.get(pk=created["id"])
        storage, name = photo.image.storage, photo.image.name
        self.assertTrue(storage.exists(name))
        self.assertEqual(self.api.delete(f"{self.url}/{photo.pk}").status_code, 204)
        self.assertFalse(storage.exists(name))
        self.assertEqual(self.api.delete(f"{self.url}/{self.first.pk}").status_code, 204)
        self.assertEqual(list(GalleryPhoto.objects.values_list("pk", flat=True)), [self.second.pk])
