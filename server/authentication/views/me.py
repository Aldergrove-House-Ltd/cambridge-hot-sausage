from django.middleware.csrf import get_token
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from authentication.serializers import UserSerializer


class MeView(APIView):
    """GET /api/v1/auth/me — Return the signed-in staff user.

    Staff only: the admin app treats a successful answer as "signed in",
    so a customer session (from any other login path) must not pass.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]

    def get(self, request):
        get_token(request)  # Ensure csrftoken cookie is set
        return Response(UserSerializer(request.user).data)
