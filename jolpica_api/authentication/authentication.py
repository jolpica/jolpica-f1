"""DRF authentication classes that record a successful authentication.

DRF authenticates lazily and keeps the result on its own ``Request``, which middleware only sees for some
response types. Recording the result on the underlying Django request when authentication succeeds lets
``auth_logging_middleware`` attribute any response (redirects included) without authenticating again.
"""

from __future__ import annotations

from dataclasses import dataclass

import knox.auth
from django.contrib.auth.base_user import AbstractBaseUser
from django.http import HttpRequest
from drf_spectacular.contrib.knox_auth_token import KnoxTokenScheme
from knox.models import AuthToken
from rest_framework import authentication
from rest_framework.request import Request
from rest_framework_simplejwt import authentication as simplejwt_authentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.tokens import Token

_AUTHENTICATED_AS_ATTR = "_jolpica_authenticated_as"
_AUTH_HEADER_TYPES_LOWER = frozenset(t.lower() for t in simplejwt_authentication.AUTH_HEADER_TYPE_BYTES)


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


class BasicAuthentication(authentication.BasicAuthentication):
    def authenticate(self, request: Request) -> tuple[AbstractBaseUser, None] | None:
        result = super().authenticate(request)
        if result is not None:
            record_authentication(request, result[0], "basic")
        return result


class JWTAuthentication(simplejwt_authentication.JWTAuthentication):
    """RS256 JWTs issued by this API (see tokens.JolpicaAccessToken), sent as ``Authorization: Bearer <jwt>``."""

    def authenticate(self, request: Request) -> tuple[AbstractBaseUser, Token] | None:
        result = super().authenticate(request)
        if result is not None:
            record_authentication(request, result[0], "jwt")
        return result

    def get_raw_token(self, header: bytes) -> bytes | None:
        """Like simplejwt's, but match the scheme case-insensitively (RFC 7235), as Caddy does.

        Otherwise ``bearer <jwt>`` gets the token's tier limit in Caddy but is anonymous here.
        """
        parts = header.split()
        if not parts or parts[0].lower() not in _AUTH_HEADER_TYPES_LOWER:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed(
                "Authorization header must contain two space-delimited values", code="bad_authorization_header"
            )
        return parts[1]


class TokenAuthenticationScheme(KnoxTokenScheme):
    """Keep the knox security scheme in the OpenAPI schema; drf-spectacular matches the knox class exactly."""

    target_class = "jolpica_api.authentication.authentication.TokenAuthentication"
