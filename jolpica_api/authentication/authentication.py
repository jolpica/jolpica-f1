"""DRF authentication classes that record a successful authentication.

DRF authenticates lazily and keeps the result on its own ``Request``, which middleware only sees for some
response types. Recording the result on the underlying Django request when authentication succeeds lets
``auth_logging_middleware`` attribute any response (redirects included) without authenticating again.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import knox.auth
from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpRequest
from drf_spectacular.contrib.knox_auth_token import KnoxTokenScheme
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from knox.models import AuthToken
from rest_framework import authentication, exceptions
from rest_framework.request import Request

from .models import Tier
from .tokens import InvalidAccessTokenError, verify_access_token

if TYPE_CHECKING:
    # drf_spectacular.openapi imports DRF's views, which import DEFAULT_AUTHENTICATION_CLASSES, i.e. this module.
    from drf_spectacular.openapi import AutoSchema

_AUTHENTICATED_AS_ATTR = "_jolpica_authenticated_as"


@dataclass(frozen=True)
class AuthenticatedAs:
    user_id: str
    method: str


def record_authentication(request: Request, user: AbstractBaseUser, method: str) -> None:
    setattr(request._request, _AUTHENTICATED_AS_ATTR, AuthenticatedAs(user_id=str(user.pk), method=method))


def recorded_authentication(request: HttpRequest) -> AuthenticatedAs | None:
    recorded = getattr(request, _AUTHENTICATED_AS_ATTR, None)
    return recorded if isinstance(recorded, AuthenticatedAs) else None


class TokenAuthentication(knox.auth.TokenAuthentication):
    def authenticate(self, request: Request) -> tuple[AbstractBaseUser, AuthToken] | None:
        result = super().authenticate(request)
        if result is not None:
            record_authentication(request, result[0], "token")
        return result

    def authenticate_credentials(self, token: bytes) -> tuple[AbstractBaseUser, AuthToken]:
        try:
            token.decode()
        except UnicodeDecodeError:  # knox decodes it unguarded, which would be a 500
            raise exceptions.AuthenticationFailed("Invalid token.") from None
        return super().authenticate_credentials(token)


class BasicAuthentication(authentication.BasicAuthentication):
    def authenticate(self, request: Request) -> tuple[AbstractBaseUser, None] | None:
        result = super().authenticate(request)
        if result is not None:
            record_authentication(request, result[0], "basic")
        return result


class BearerTokenError(exceptions.APIException):
    """A rejected Bearer token: the body is ``{"detail": ..., "code": ...}`` and the RFC 6750 challenge goes in
    WWW-Authenticate (see :func:`.exceptions.exception_handler`).
    """

    def __init__(self, detail: str, code: str, *, error: str = "invalid_token", status_code: int = 401) -> None:
        super().__init__({"detail": detail, "code": code}, code=code)
        self.status_code = status_code
        # detail is always a fixed message without quotes (here or in tokens.py), so it needs no escaping.
        self.challenge = f'{JWTAuthentication.challenge}, error="{error}", error_description="{detail}"'


class JWTAuthentication(authentication.BaseAuthentication):
    """RS256 JWTs issued by this API (tokens.issue_access_token), sent as ``Authorization: Bearer <jwt>``.

    The scheme is case-insensitive (RFC 7235): Caddy accepts any case, so a token it verified must not be treated
    as anonymous here.
    """

    challenge = 'Bearer realm="api"'

    def authenticate(self, request: Request) -> tuple[AbstractBaseUser | AnonymousUser, dict[str, Any]] | None:
        parts = authentication.get_authorization_header(request).split()
        if not parts or parts[0].lower() != b"bearer":
            return None
        if len(parts) != 2:
            raise BearerTokenError(
                "Authorization header must contain two space-delimited values",
                "bad_authorization_header",
                error="invalid_request",
                status_code=400,
            )
        try:
            claims = verify_access_token(parts[1])
        except InvalidAccessTokenError as exc:
            raise BearerTokenError(exc.reason, "token_not_valid") from exc
        try:
            user = get_user_model().objects.get(pk=claims["sub"])
        except ObjectDoesNotExist:
            raise BearerTokenError("User not found", "user_not_found") from None
        if not user.is_active:
            raise BearerTokenError("User is inactive", "user_inactive")
        record_authentication(request, user, "jwt")
        if claims["tier"] == Tier.PUBLIC:
            # Anyone can copy a public token, so it authenticates as anonymous: throttles and permissions then treat
            # it exactly like a request without one, whatever the user's own tier. Logs still record its user.
            return AnonymousUser(), claims
        return user, claims

    def authenticate_header(self, request: Request) -> str:
        return self.challenge


class TokenAuthenticationScheme(KnoxTokenScheme):
    """Keep the knox security scheme in the OpenAPI schema; drf-spectacular matches the knox class exactly."""

    target_class = "jolpica_api.authentication.authentication.TokenAuthentication"


class JWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "jolpica_api.authentication.authentication.JWTAuthentication"
    name = "jwtAuth"

    def get_security_definition(self, auto_schema: AutoSchema) -> dict[str, str]:
        return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
