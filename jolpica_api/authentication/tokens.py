"""RS256 JWT access tokens and the JWKS that verifies them.

JWT_PRIVATE_KEY signs tokens; its public key and JWT_ADDITIONAL_PUBLIC_KEYS are published in the JWKS.
Tokens are only accepted when their ``kid`` (the key's RFC 7638 thumbprint) is published.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ImproperlyConfigured
from jwt.utils import base64url_encode, to_base64url_uint

from jolpica_schemas.auth import JWK, JWKS

from .models import Tier, get_profile

ALGORITHM = "RS256"
# The JOSE "typ" of an OAuth 2.0 JWT access token (RFC 9068). Verifying it keeps any other JWT signed by these keys
# in future (e.g. an OpenID Connect ID token) from being accepted as an access token.
TYP = "at+jwt"
REQUIRED_CLAIMS = ("exp", "iat", "jti", "sub", "aud", "iss", "tier")
MIN_KEY_SIZE = 2048
_MAX_TIMESTAMP = int(datetime(9999, 1, 1, tzinfo=UTC).timestamp())
_PEM_RE = re.compile(r"-----BEGIN PUBLIC KEY-----.+?-----END PUBLIC KEY-----", re.DOTALL)
_KEY_PARSE_ERRORS = (ValueError, TypeError, UnsupportedAlgorithm)


class SigningKeyNotConfiguredError(Exception):
    """JWT_PRIVATE_KEY is unset, so tokens can't be issued."""


class InvalidAccessTokenError(Exception):
    """A token failed verification. ``reason`` is safe to show the client."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _jwk_members(key: RSAPublicKey) -> dict[str, str]:
    numbers = key.public_numbers()
    return {"e": to_base64url_uint(numbers.e).decode(), "kty": "RSA", "n": to_base64url_uint(numbers.n).decode()}


def thumbprint(key: RSAPublicKey) -> str:
    """RFC 7638 JWK thumbprint (SHA-256), used as the ``kid``.

    Derived from the key alone, so every environment agrees on it without configuration, and it is
    base64url, which the deploy repo relies on (it names each Caddy key file after its kid).
    """
    canonical = json.dumps(_jwk_members(key), separators=(",", ":"), sort_keys=True)
    return base64url_encode(hashlib.sha256(canonical.encode()).digest()).decode()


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


@dataclass(frozen=True)
class AccessToken:
    encoded: str
    expires_at: datetime
    claims: Mapping[str, Any]


def issue_access_token(
    user: AbstractBaseUser, lifetime: timedelta | None = None, tier: Tier | None = None
) -> AccessToken:
    """Sign an access token for ``user``, with the ``tier`` and ``origins`` claims Caddy uses for rate limits and CORS.

    ``lifetime`` defaults to JWT_ACCESS_TOKEN_LIFETIME, and ``tier`` to the user's profile tier.
    """
    if (private_key := signing_key()) is None:
        raise SigningKeyNotConfiguredError
    issued_at = datetime.now(UTC)
    exp = int((issued_at + (settings.JWT_ACCESS_TOKEN_LIFETIME if lifetime is None else lifetime)).timestamp())
    profile = get_profile(user)
    claims: dict[str, Any] = {
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "sub": str(user.pk),
        "iat": int(issued_at.timestamp()),
        "exp": exp,
        "jti": uuid.uuid4().hex,
        "tier": profile.tier if tier is None else tier,
    }
    if profile.allowed_origins:
        claims["origins"] = list(profile.allowed_origins)
    # Caddy picks the verifying key by matching the whole JOSE header segment, i.e. exactly
    # {"alg","kid","typ"} as PyJWT emits it (see jolpica-f1-deploy jwt.md): don't add header fields.
    headers = {"kid": thumbprint(private_key.public_key()), "typ": TYP}
    encoded = jwt.encode(claims, private_key, algorithm=ALGORITHM, headers=headers)
    return AccessToken(encoded=encoded, expires_at=datetime.fromtimestamp(exp, tz=UTC), claims=MappingProxyType(claims))


def verify_access_token(raw: str | bytes) -> dict[str, Any]:
    """Return the claims of a token issued by :func:`issue_access_token` and signed by a published key.

    Raises InvalidAccessTokenError for any token that isn't, however malformed.
    """
    try:
        # Unverified, but the signature check below covers it: kid only selects the key, and typ is signed.
        header = jwt.get_unverified_header(raw)
        if header.get("typ") != TYP or (key := published_keys().get(header.get("kid"))) is None:
            raise InvalidAccessTokenError("Token is invalid")
        claims = jwt.decode(
            raw,
            key,
            algorithms=[ALGORITHM],
            audience=settings.JWT_AUDIENCE,
            issuer=settings.JWT_ISSUER,
            options={"require": list(REQUIRED_CLAIMS)},
        )
    except jwt.ExpiredSignatureError:
        raise InvalidAccessTokenError("Token is expired") from None
    # ValueError: PyJWT encodes a str token as UTF-8 unguarded.
    except jwt.PyJWTError, ValueError:
        raise InvalidAccessTokenError("Token is invalid") from None
    exp, sub, tier = claims["exp"], claims["sub"], claims["tier"]
    # PyJWT accepts e.g. a numeric-string or huge exp, and any string sub, which the user lookup can't take.
    if not (type(exp) is int and 0 < exp < _MAX_TIMESTAMP and sub.isascii() and sub.isdigit()):
        raise InvalidAccessTokenError("Token is invalid")
    if not (isinstance(tier, str) and tier in Tier.values):
        raise InvalidAccessTokenError("Token is invalid")
    return claims
