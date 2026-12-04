from django.contrib.auth import authenticate, login
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from authentication.serializers import LoginSerializer, UserSerializer
from authentication.throttles import LoginRateThrottle, LoginUsernameRateThrottle


@method_decorator(csrf_exempt, name="dispatch")
class LoginView(APIView):
    """
    POST /api/v1/auth/login

    Authenticate with username + password. Creates a Django session
    and sets the sessionid cookie (httpOnly).
    Only staff/superuser accounts are allowed.
    """

    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle, LoginUsernameRateThrottle]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = authenticate(
            request,
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )

        # A valid customer password must not be distinguishable from a
        # wrong one: a separate "admin access required" answer would tell
        # an attacker which username/password pairs work elsewhere.
        if user is None or not user.is_staff:
            return Response(
                {"error": "Invalid credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        login(request, user)
        get_token(request)  # Force Django to set the csrftoken cookie
        return Response(UserSerializer(user).data)
