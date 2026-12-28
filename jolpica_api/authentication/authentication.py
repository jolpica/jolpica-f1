"""DRF authentication classes that record a successful authentication.

DRF authenticates lazily and keeps the result on its own ``Request``, which middleware only sees for some
response types. Recording the result on the underlying Django request when authentication succeeds lets
``auth_logging_middleware`` attribute any response (redirects included) without authenticating again.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

import knox.auth
from django.contrib.auth.base_user import AbstractBaseUser
from django.http import HttpRequest
from drf_spectacular.contrib.knox_auth_token import KnoxTokenScheme
from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme
from knox.models import AuthToken
from rest_framework import authentication, exceptions
from rest_framework.request import Request
from rest_framework_simplejwt import authentication as simplejwt_authentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken, TokenError
from rest_framework_simplejwt.tokens import Token

from .tokens import JolpicaAccessToken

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


class JWTAuthentication(simplejwt_authentication.JWTAuthentication):
    """RS256 JWTs issued by this API (tokens.JolpicaAccessToken), sent as ``Authorization: Bearer <jwt>``."""

    def authenticate(self, request: Request) -> tuple[AbstractBaseUser, Token] | None:
        result = super().authenticate(request)
        if result is not None:
            record_authentication(request, result[0], "jwt")
        return result

    def get_raw_token(self, header: bytes) -> bytes | None:
        """Like simplejwt's, but the scheme is case-insensitive (RFC 7235).

        Caddy accepts any case, so a token it verified must not be treated as anonymous here.
        """
        parts = header.split()
        if not parts or parts[0].lower() not in _AUTH_HEADER_TYPES_LOWER:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed(
                "Authorization header must contain two space-delimited values", code="bad_authorization_header"
            )
        return parts[1]

    def get_validated_token(self, raw_token: bytes) -> Token:
        """Like simplejwt's, but the 401 body is just the reason, not a list naming each internal token class."""
        try:
            # simplejwt annotates the encoded token as Token, but takes the raw bytes
            return JolpicaAccessToken(cast(Token, raw_token))
        except TokenError as e:
            raise InvalidToken(e.args[0]) from e


class TokenAuthenticationScheme(KnoxTokenScheme):
    """Keep the knox security scheme in the OpenAPI schema; drf-spectacular matches the knox class exactly."""

    target_class = "jolpica_api.authentication.authentication.TokenAuthentication"


class JWTAuthenticationScheme(SimpleJWTScheme):
    """Document the JWT security scheme in the OpenAPI schema; drf-spectacular matches simplejwt's class exactly."""

    target_class = "jolpica_api.authentication.authentication.JWTAuthentication"
