"""RS256 JWT access tokens and the JWKS that verifies them.

``JWT_PRIVATE_KEY`` signs new tokens. Its public key is published in the JWKS together with
``JWT_ADDITIONAL_PUBLIC_KEYS`` (the next key during a rotation, and previous keys until their tokens expire).
Each key's ``kid`` is its RFC 7638 thumbprint, and tokens are only accepted when their ``kid`` is published.
See docs/jwt.md for the claims contract and the rotation procedure.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Self

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ImproperlyConfigured
from rest_framework.exceptions import APIException
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.exceptions import TokenBackendError, TokenBackendExpiredToken
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken, Token

from jolpica_schemas.auth import JWK, JWKS

from .models import get_profile

ALGORITHM = "RS256"
_PEM_RE = re.compile(r"-----BEGIN PUBLIC KEY-----.+?-----END PUBLIC KEY-----", re.DOTALL)


class SigningKeyNotConfigured(APIException):
    status_code = 503
    default_detail = "JWT issuance is not configured on this server."
    default_code = "jwt_not_configured"


def split_pems(text: str) -> list[str]:
    """Split a string holding any number of concatenated PEM public keys."""
    return _PEM_RE.findall(text)


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


@lru_cache(maxsize=8)
def _load_private_key(pem: str) -> RSAPrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, RSAPrivateKey):
        raise ImproperlyConfigured("JWT_PRIVATE_KEY must be an RSA private key")
    return key


@lru_cache(maxsize=32)
def _load_public_key(pem: str) -> RSAPublicKey:
    key = serialization.load_pem_public_key(pem.encode())
    if not isinstance(key, RSAPublicKey):
        raise ImproperlyConfigured("JWT_ADDITIONAL_PUBLIC_KEYS must only contain RSA public keys")
    return key


@dataclass(frozen=True)
class PublicKey:
    key: RSAPublicKey
    n: str
    e: str

    @classmethod
    def from_key(cls, key: RSAPublicKey) -> PublicKey:
        numbers = key.public_numbers()
        return cls(key=key, n=_b64url_uint(numbers.n), e=_b64url_uint(numbers.e))

    @property
    def kid(self) -> str:
        """RFC 7638 JWK thumbprint (SHA-256) of the key."""
        canonical = json.dumps({"e": self.e, "kty": "RSA", "n": self.n}, separators=(",", ":"), sort_keys=True)
        digest = hashlib.sha256(canonical.encode()).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    def to_jwk(self) -> JWK:
        return JWK(n=self.n, e=self.e, kid=self.kid)

    @property
    def token_header(self) -> str:
        """The base64url JOSE header segment of every token this key signs.

        Written out here rather than taken from PyJWT, so the contract tests catch PyJWT changing its encoding.
        """
        header = json.dumps({"alg": ALGORITHM, "kid": self.kid, "typ": "JWT"}, separators=(",", ":"), sort_keys=True)
        return base64.urlsafe_b64encode(header.encode()).rstrip(b"=").decode("ascii")


def public_key_thumbprint(pem: str) -> str:
    return PublicKey.from_key(_load_public_key(pem)).kid


def signing_key() -> RSAPrivateKey | None:
    pem = getattr(settings, "JWT_PRIVATE_KEY", "")
    return _load_private_key(pem) if pem else None


def published_keys() -> dict[str, PublicKey]:
    """Keys that verify tokens, by kid: the signing key first, then the additional keys."""
    keys: list[RSAPublicKey] = []
    if (private_key := signing_key()) is not None:
        keys.append(private_key.public_key())
    keys += [_load_public_key(pem) for pem in split_pems(getattr(settings, "JWT_ADDITIONAL_PUBLIC_KEYS", ""))]
    published: dict[str, PublicKey] = {}
    for key in keys:
        public_key = PublicKey.from_key(key)
        published.setdefault(public_key.kid, public_key)
    return published


def jwks() -> JWKS:
    return JWKS(keys=[key.to_jwk() for key in published_keys().values()])


def token_headers() -> list[str]:
    """JOSE header segments of the published keys, in JWKS order. Caddy rejects Bearer tokens with any other header."""
    return [key.token_header for key in published_keys().values()]


class JolpicaTokenBackend(TokenBackend):
    """Signs with JWT_PRIVATE_KEY and a ``kid`` header, and verifies with the published key matching ``kid``."""

    def __init__(self) -> None:
        super().__init__(
            algorithm=ALGORITHM,
            audience=api_settings.AUDIENCE,
            issuer=api_settings.ISSUER,
            leeway=api_settings.LEEWAY,
        )

    def encode(self, payload: dict[str, Any]) -> str:
        private_key = signing_key()
        if private_key is None:
            raise SigningKeyNotConfigured
        jwt_payload = {**payload, "aud": self.audience, "iss": self.issuer}
        kid = PublicKey.from_key(private_key.public_key()).kid
        return jwt.encode(jwt_payload, private_key, algorithm=ALGORITHM, headers={"kid": kid})

    def decode(self, token: Token | str | bytes, verify: bool = True) -> dict[str, Any]:
        raw = token if isinstance(token, str | bytes) else str(token)
        try:
            if not verify:
                return jwt.decode(raw, options={"verify_signature": False})
            kid = jwt.get_unverified_header(raw).get("kid")
            public_key = published_keys().get(kid) if isinstance(kid, str) else None
            if public_key is None:
                raise TokenBackendError("Token is invalid")
            return jwt.decode(
                raw,
                public_key.key,
                algorithms=[ALGORITHM],
                audience=self.audience,
                issuer=self.issuer,
                leeway=self.get_leeway(),
                options={"require": ["exp", "iat", "jti", "sub", "aud", "iss"]},
            )
        except jwt.ExpiredSignatureError as e:
            raise TokenBackendExpiredToken("Token is expired") from e
        except jwt.InvalidTokenError as e:
            raise TokenBackendError("Token is invalid") from e


class JolpicaAccessToken(AccessToken):
    """Access token carrying the claims Caddy uses: string ``sub``, ``tier`` and optional ``origins``."""

    @property
    def token_backend(self) -> TokenBackend:
        return JolpicaTokenBackend()

    @classmethod
    def for_user(cls, user: AbstractBaseUser, lifetime: timedelta | None = None) -> Self:
        token = super().for_user(user)
        if lifetime is not None:
            token.set_exp(from_time=token.current_time, lifetime=lifetime)
        profile = get_profile(user)
        token["tier"] = profile.tier
        if profile.allowed_origins:
            token["origins"] = list(profile.allowed_origins)
        return token

    @property
    def expires_at(self) -> datetime:
        return datetime.fromtimestamp(self["exp"], tz=UTC)
