import knox.views
from django.http import JsonResponse
from django.http.request import HttpRequest
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe
from rest_framework.decorators import api_view
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.settings import api_settings as simplejwt_settings

from jolpica_schemas.auth import AccessTokenResponse

from .authentication import BasicAuthentication, TokenAuthentication
from .tokens import JolpicaAccessToken, jwks


class LoginView(knox.views.LoginView):
    authentication_classes = [BasicAuthentication]


class LogoutView(knox.views.LogoutView):
    authentication_classes = [TokenAuthentication]


class LogoutAllView(knox.views.LogoutAllView):
    authentication_classes = [TokenAuthentication]


@api_view(["GET"])
def auth(request: HttpRequest):
    return Response(
        data={
            "user": str(request.user),
        },
        status=200,
    )


class ObtainJWTView(APIView):
    """Exchange a knox API token for a short-lived JWT access token.

    Only knox tokens are accepted, so a JWT can't be used to extend itself, and the JWT expires no later than the
    knox token.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        lifetime = simplejwt_settings.ACCESS_TOKEN_LIFETIME
        if (knox_expiry := request.auth.expiry) is not None:
            lifetime = min(lifetime, knox_expiry - timezone.now())
        token = JolpicaAccessToken.for_user(request.user, lifetime=lifetime)
        body = AccessTokenResponse(access=str(token), expires_at=token.expires_at)
        return Response(body.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@require_safe
@cache_control(public=True, max_age=300)
def jwks_view(request: HttpRequest) -> JsonResponse:
    """Public keys that verify JWTs issued by this API (RFC 7517)."""
    return JsonResponse(jwks().model_dump(mode="json"))
