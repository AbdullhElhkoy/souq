"""Phone + OTP login endpoints and the current-user endpoint."""

from django.conf import settings
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from . import otp
from .serializers import RequestOTPSerializer, UserSerializer, VerifyOTPSerializer


def tokens_for(user) -> dict:
    refresh = RefreshToken.for_user(user)
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


def _error_response(exc):
    body = {"detail": exc.message, "code": exc.code}
    headers = {}
    if getattr(exc, "retry_after", None):
        headers["Retry-After"] = str(exc.retry_after)
        body["retry_after"] = exc.retry_after
    return Response(body, status=exc.status_code, headers=headers)


class RequestOTPView(APIView):
    """POST /api/auth/request-otp/  {"phone": "+201001234567"}

    The response never contains the code. In development it appears in the
    runserver console (see SMS_BACKEND).
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = RequestOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = serializer.validated_data["phone"]
        ip = request.META.get("REMOTE_ADDR")
        try:
            otp_row = otp.request_otp(phone, requested_ip=ip)
        except otp.OTPError as exc:
            return _error_response(exc)

        return Response(
            {
                "detail": "Code sent.",
                "phone": otp_row.phone,
                "expires_in": int(getattr(settings, "OTP_TTL_SECONDS", 300)),
                "resend_after": int(getattr(settings, "OTP_RESEND_COOLDOWN_SECONDS", 60)),
            },
            status=status.HTTP_200_OK,
        )


class VerifyOTPView(APIView):
    """POST /api/auth/verify-otp/  {"phone": "...", "code": "123456"}"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user, created = otp.verify_otp(
                serializer.validated_data["phone"], serializer.validated_data["code"]
            )
        except otp.OTPError as exc:
            return _error_response(exc)

        payload = {"user": UserSerializer(user).data, "created": created}
        payload.update(tokens_for(user))
        return Response(payload, status=status.HTTP_200_OK)


class MeView(APIView):
    """GET /api/auth/me/  the caller's own profile, role included."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)
