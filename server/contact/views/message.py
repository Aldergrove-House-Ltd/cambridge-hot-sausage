from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from config.throttling import ContactThrottle
from contact.serializers import ContactMessageSerializer


class ContactMessageCreateView(generics.CreateAPIView):
    """
    POST /api/v1/contact

    Submit a contact form message. Stored in DB for admin review.
    Honeypot field silently rejects bot submissions.
    """

    serializer_class = ContactMessageSerializer
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ContactThrottle]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            {"detail": "Message sent. We'll get back to you shortly."},
            status=status.HTTP_201_CREATED,
        )
