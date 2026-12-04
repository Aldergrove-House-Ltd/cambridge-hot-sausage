from django.urls import path

from .views import GalleryPhotoListView

urlpatterns = [
    path("photos", GalleryPhotoListView.as_view(), name="gallery-photos"),
]
