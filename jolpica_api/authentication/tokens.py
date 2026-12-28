"""RS256 JWT access tokens and the JWKS that verifies them.

JWT_PRIVATE_KEY signs tokens; its public key and JWT_ADDITIONAL_PUBLIC_KEYS are published in the JWKS.
Tokens are only accepted when their ``kid`` (the key's RFC 7638 thumbprint) is published.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any, Self, cast

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ImproperlyConfigured
from rest_framework.exceptions import APIException
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.exceptions import TokenBackendError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import AccessToken, Token

from jolpica_schemas.auth import JWK, JWKS

from .models import get_profile

ALGORITHM = "RS256"
REQUIRED_CLAIMS = {"exp", "iat", "jti", "sub", "aud", "iss"}
MIN_KEY_SIZE = 2048
_MAX_TIMESTAMP = int(datetime(9999, 1, 1, tzinfo=UTC).timestamp())
_PEM_RE = re.compile(r"-----BEGIN PUBLIC KEY-----.+?-----END PUBLIC KEY-----", re.DOTALL)
_KEY_PARSE_ERRORS = (ValueError, TypeError, UnsupportedAlgorithm)


class SigningKeyNotConfigured(APIException):
    status_code = 503
    default_detail = "JWT issuance is not configured on this server."
    default_code = "jwt_not_configured"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _jwk_members(key: RSAPublicKey) -> dict[str, str]:
    numbers = key.public_numbers()
    return {
        "e": _b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
        "kty": "RSA",
        "n": _b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
    }


def thumbprint(key: RSAPublicKey) -> str:
    """RFC 7638 JWK thumbprint (SHA-256), used as the ``kid``.

    Derived from the key alone, so every environment agrees on it without configuration, and it is
    base64url, which the deploy repo relies on (it names each Caddy key file after its kid).
    """
    canonical = json.dumps(_jwk_members(key), separators=(",", ":"), sort_keys=True)
    return _b64url(hashlib.sha256(canonical.encode()).digest())


def to_jwk(key: RSAPublicKey) -> JWK:
    members = _jwk_members(key)
    return JWK(n=members["n"], e=members["e"], kid=thumbprint(key))


def signing_key() -> RSAPrivateKey | None:
    pem = settings.JWT_PRIVATE_KEY
    return _load_signing_key(pem) if pem else None


def published_keys() -> Mapping[str, RSAPublicKey]:
    """Keys that verify tokens, by kid: the signing key first, then the additional keys."""
    return _load_published_keys(settings.JWT_PRIVATE_KEY, settings.JWT_ADDITIONAL_PUBLIC_KEYS)


# Loading an RSA private key validates it, which takes tens of ms, so each configured PEM is parsed once per
# process. Keyed on the setting values, so override_settings picks a different entry instead of a stale one.
@functools.lru_cache(maxsize=4)
def _load_signing_key(pem: str) -> RSAPrivateKey:
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except _KEY_PARSE_ERRORS as exc:
        raise ImproperlyConfigured(f"JWT_PRIVATE_KEY could not be loaded: {exc}") from exc
    if not isinstance(key, RSAPrivateKey) or key.key_size < MIN_KEY_SIZE:
        raise ImproperlyConfigured(f"JWT_PRIVATE_KEY must be an RSA private key of at least {MIN_KEY_SIZE} bits")
    return key


@functools.lru_cache(maxsize=4)
def _load_published_keys(private_pem: str, additional_pems: str) -> Mapping[str, RSAPublicKey]:
    keys: list[RSAPublicKey] = []
    if private_pem:
        keys.append(_load_signing_key(private_pem).public_key())
    if _PEM_RE.sub("", additional_pems).strip():
        raise ImproperlyConfigured('JWT_ADDITIONAL_PUBLIC_KEYS must only contain "BEGIN PUBLIC KEY" PEMs')
    for pem in _PEM_RE.findall(additional_pems):
        try:
            key = serialization.load_pem_public_key(pem.encode())
        except _KEY_PARSE_ERRORS as exc:
            raise ImproperlyConfigured(f"JWT_ADDITIONAL_PUBLIC_KEYS could not be loaded: {exc}") from exc
        if not isinstance(key, RSAPublicKey) or key.key_size < MIN_KEY_SIZE:
            raise ImproperlyConfigured(
                f"JWT_ADDITIONAL_PUBLIC_KEYS must only contain RSA public keys of at least {MIN_KEY_SIZE} bits"
            )
        keys.append(key)
    published: dict[str, RSAPublicKey] = {}
    for key in keys:
        published.setdefault(thumbprint(key), key)
    return MappingProxyType(published)


def jwks() -> JWKS:
    return JWKS(keys=[to_jwk(key) for key in published_keys().values()])


class JolpicaTokenBackend(TokenBackend):
    """Signs with JWT_PRIVATE_KEY and a ``kid`` header; verifies with the published key matching ``kid``."""

    def __init__(self) -> None:
        super().__init__(
            ALGORITHM, audience=api_settings.AUDIENCE, issuer=api_settings.ISSUER, leeway=api_settings.LEEWAY
        )

    def encode(self, payload: dict[str, Any]) -> str:
        if (private_key := signing_key()) is None:
            raise SigningKeyNotConfigured
        claims = {**payload, "aud": self.audience, "iss": self.issuer}
        # Caddy picks the verifying key by matching the whole JOSE header segment, i.e. exactly
        # {"alg","kid","typ"} as PyJWT emits it (see jolpica-f1-deploy jwt.md): don't add header fields.
        headers = {"kid": thumbprint(private_key.public_key())}
        return jwt.encode(claims, private_key, algorithm=ALGORITHM, headers=headers)

    def get_verifying_key(self, token: Token) -> RSAPublicKey:
        # simplejwt passes the raw str/bytes token, not a Token, despite the annotation. The header is
        # unverified here; it only selects the key that then verifies the signature.
        kid = jwt.get_unverified_header(cast(str, token)).get("kid")
        if not isinstance(kid, str) or (key := published_keys().get(kid)) is None:
            raise TokenBackendError("Token is invalid")
        return key

    def decode(self, token: Token, verify: bool = True) -> dict[str, Any]:
        payload = super().decode(token, verify)
        # PyJWT only validates the claims a token has, so also require and type-check the ones this API issues.
        if verify and not _has_valid_claims(payload):
            raise TokenBackendError("Token is invalid")
        return payload


def _has_valid_claims(payload: dict[str, Any]) -> bool:
    """Required claims are present, and exp and sub have the types simplejwt's exp check and user lookup expect.

    PyJWT accepts e.g. a numeric-string exp or any string sub, which would raise (500) further on.
    """
    exp, sub = payload.get("exp"), payload.get("sub")
    return (
        REQUIRED_CLAIMS <= payload.keys()
        and type(exp) is int
        and 0 < exp < _MAX_TIMESTAMP
        and isinstance(sub, str)
        and sub.isascii()
        and sub.isdigit()
    )


class JolpicaAccessToken(AccessToken):
    """Access token with the ``tier`` and ``origins`` claims Caddy uses for rate limits and CORS."""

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
