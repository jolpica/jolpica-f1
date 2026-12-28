import knox.views
from django.conf import settings
from django.http.request import HttpRequest
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from jolpica_schemas.auth import AccessTokenResponse

from .authentication import BasicAuthentication, TokenAuthentication
from .tokens import SigningKeyNotConfiguredError, issue_access_token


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


class JWTIssuanceUnavailable(APIException):
    status_code = 503
    default_detail = "JWT issuance is not configured on this server."
    default_code = "jwt_not_configured"


class ObtainJWTView(APIView):
    """Exchange a knox API token for a short-lived JWT access token.

    Only knox tokens are accepted, so a JWT can't be used to extend itself, and the JWT expires no later than the
    knox token.
    """

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        lifetime = settings.JWT_ACCESS_TOKEN_LIFETIME
        if (knox_expiry := request.auth.expiry) is not None:
            lifetime = min(lifetime, knox_expiry - timezone.now())
        try:
            token = issue_access_token(request.user, lifetime=lifetime)
        except SigningKeyNotConfiguredError as exc:
            raise JWTIssuanceUnavailable from exc
        body = AccessTokenResponse(access=token.encoded, expires_at=token.expires_at)
        return Response(body.model_dump(mode="json"), headers={"Cache-Control": "no-store"})
