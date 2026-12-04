from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from rest_framework import generics, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from .models import HOMEPAGE_LIMIT, GalleryPhoto
from .serializers import AdminGalleryPhotoSerializer, GalleryPhotoSerializer


@method_decorator(cache_control(public=True, max_age=60), name="get")
class GalleryPhotoListView(generics.ListAPIView):
    """GET /api/v1/gallery/photos — the homepage carousel: visible photos in
    order, at most HOMEPAGE_LIMIT."""

    permission_classes = [AllowAny]
    serializer_class = GalleryPhotoSerializer
    pagination_class = None
    filter_backends = []

    def get_queryset(self):
        return GalleryPhoto.objects.filter(is_visible=True)[:HOMEPAGE_LIMIT]


class AdminGalleryPhotoViewSet(viewsets.ModelViewSet):
    """Homepage photos for staff: list, upload, caption, hide, reorder, delete."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]
    serializer_class = AdminGalleryPhotoSerializer
    queryset = GalleryPhoto.objects.all()
    pagination_class = None
    filter_backends = []
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def perform_destroy(self, instance):
        # Bundled starter photos belong to the website; only uploads have a
        # file of their own to clean up.
        if instance.image:
            instance.image.delete(save=False)
        instance.delete()

    @action(detail=False, methods=["post"])
    def reorder(self, request):
        """POST {"ids": [...]} — put these photos first, in this order; any
        others keep their relative order after them."""
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise ValidationError({"ids": "Send a list of photo ids."})
        if len(set(ids)) != len(ids):
            raise ValidationError({"ids": "Each photo can appear only once."})
        photos = {photo.pk: photo for photo in GalleryPhoto.objects.all()}
        unknown = [i for i in ids if i not in photos]
        if unknown:
            raise ValidationError({"ids": f"Unknown photo ids: {unknown}"})
        rest = [pk for pk in photos if pk not in set(ids)]  # already in order
        with transaction.atomic():
            for position, pk in enumerate(ids + rest):
                if photos[pk].order != position:
                    GalleryPhoto.objects.filter(pk=pk).update(order=position)
        return Response(self.get_serializer(GalleryPhoto.objects.all(), many=True).data)
