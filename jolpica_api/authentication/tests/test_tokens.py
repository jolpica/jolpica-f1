import json
from datetime import UTC, datetime

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.test import override_settings
from jwt.utils import base64url_encode, from_base64url_uint

from jolpica_api.authentication.models import Tier, UserProfile
from jolpica_api.authentication.tokens import (
    TYP,
    InvalidAccessTokenError,
    SigningKeyNotConfiguredError,
    issue_access_token,
    jwks,
    thumbprint,
    to_jwk,
    verify_access_token,
)

from .conftest import KeyPair


def test_token_claims_and_header(user: User, jwt_key: KeyPair):
    UserProfile.objects.create(user=user, tier=Tier.GOLD, allowed_origins=["https://a.example"])
    token = issue_access_token(user)

    # Caddy matches the header segment byte for byte.
    header = json.dumps({"alg": "RS256", "kid": jwt_key.kid, "typ": "at+jwt"}, separators=(",", ":"))
    assert token.encoded.split(".")[0] == base64url_encode(header.encode()).decode()
    claims = jwt_key.decode(token.encoded)
    assert claims == token.claims
    assert claims.keys() == {"iss", "aud", "sub", "iat", "exp", "jti", "tier", "origins"}
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "gold"
    assert claims["origins"] == ["https://a.example"]
    assert claims["exp"] - claims["iat"] == 3600
    assert token.expires_at == datetime.fromtimestamp(claims["exp"], tz=UTC)
    assert claims["jti"]


def test_token_without_origins_has_no_origins_claim(user: User, jwt_key: KeyPair):
    assert "origins" not in issue_access_token(user).claims


def test_tier_override_replaces_profile_tier(user: User, jwt_key: KeyPair):
    UserProfile.objects.create(user=user, tier=Tier.GOLD, allowed_origins=["https://a.example"])
    claims = jwt_key.decode(issue_access_token(user, tier=Tier.PUBLIC).encoded)
    assert claims["tier"] == "public"
    assert claims["origins"] == ["https://a.example"]
    assert jwt_key.decode(issue_access_token(user).encoded)["tier"] == "gold"


def test_issuing_without_key_raises(user: User, no_jwt_key: None):
    with pytest.raises(SigningKeyNotConfiguredError):
        issue_access_token(user)


def test_token_signed_by_unpublished_key_is_rejected(user: User, jwt_key: KeyPair, other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem):
        token = issue_access_token(user).encoded
    with pytest.raises(InvalidAccessTokenError):
        verify_access_token(token)


@pytest.mark.parametrize(
    "change",
    [
        *({claim: None} for claim in ("exp", "iat", "jti", "sub", "aud", "iss")),
        {"exp": "9999999999"},
        {"exp": 10**30},
        {"sub": "abc"},
        {"sub": " 1"},
        {"sub": 1},
        {"aud": "someone-else"},
        {"iss": "https://evil.example"},
        {"tier": None},
        {"tier": "platinum"},
        {"tier": "Gold"},
        {"tier": ["gold"]},
    ],
)
def test_token_with_missing_or_malformed_claim_is_rejected(user: User, jwt_key: KeyPair, change: dict):
    payload = jwt_key.decode(issue_access_token(user).encoded) | change
    payload = {k: v for k, v in payload.items() if v is not None}
    token = jwt.encode(payload, jwt_key.private_pem, algorithm="RS256", headers={"kid": jwt_key.kid, "typ": TYP})
    with pytest.raises(InvalidAccessTokenError):
        verify_access_token(token)


@pytest.mark.parametrize("typ", [None, "JWT", "AT+JWT", "application/at+jwt"])
def test_token_without_access_token_typ_is_rejected(user: User, jwt_key: KeyPair, typ: str | None):
    payload = jwt_key.decode(issue_access_token(user).encoded)
    token = jwt.encode(payload, jwt_key.private_pem, algorithm="RS256", headers={"kid": jwt_key.kid, "typ": typ})
    with pytest.raises(InvalidAccessTokenError):
        verify_access_token(token)


def _segment(obj: object) -> str:
    return base64url_encode(json.dumps(obj).encode()).decode()


@pytest.mark.parametrize(
    "raw",
    [
        "not-a-jwt",
        "e30.e30.e30",
        b"\xff.\xfe.x",
        "\ud800.e30.e30",
        f"{_segment(['a'])}.e30.e30",
        f"{_segment({'alg': 'RS256', 'kid': 1})}.e30.e30",
        f"{_segment({'alg': 'RS256'})}.e30.e30",
    ],
)
def test_malformed_token_is_rejected(jwt_key: KeyPair, raw: str | bytes):
    with pytest.raises(InvalidAccessTokenError):
        verify_access_token(raw)


def test_unsigned_token_is_rejected(user: User, jwt_key: KeyPair):
    payload = jwt_key.decode(issue_access_token(user).encoded)
    token = jwt.encode(payload, None, algorithm="none", headers={"kid": jwt_key.kid, "typ": TYP})
    with pytest.raises(InvalidAccessTokenError):
        verify_access_token(token)


def test_hs256_token_is_rejected(user: User, jwt_key: KeyPair):
    payload = jwt_key.decode(issue_access_token(user).encoded)
    token = jwt.encode(payload, "s" * 32, algorithm="HS256", headers={"kid": jwt_key.kid, "typ": TYP})
    with pytest.raises(InvalidAccessTokenError):
        verify_access_token(token)


def test_keys_under_2048_bits_are_rejected():
    key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public_pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    for overrides in ({"JWT_PRIVATE_KEY": private_pem}, {"JWT_ADDITIONAL_PUBLIC_KEYS": public_pem}):
        with override_settings(**{"JWT_PRIVATE_KEY": "", "JWT_ADDITIONAL_PUBLIC_KEYS": "", **overrides}):
            with pytest.raises(ImproperlyConfigured):
                jwks()


def test_rotation_old_key_token_still_verifies(user: User, key_pair: KeyPair, other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=""):
        old_token = issue_access_token(user).encoded

    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=key_pair.public_pem):
        assert verify_access_token(old_token)["sub"] == str(user.pk)
        new_token = issue_access_token(user).encoded
        assert jwt.get_unverified_header(new_token)["kid"] == other_key_pair.kid

    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=""):
        with pytest.raises(InvalidAccessTokenError):
            verify_access_token(old_token)


def test_thumbprint_matches_rfc_7638_example():
    # RFC 7638 section 3.1.
    n = (
        "0vx7agoebGcQSuuPiLJXZptN9nndrQmbXEps2aiAFbWhM78LhWx4cbbfAAtVT86zwu1RK7aPFFxuhDR1L6tSoc_BJECPebWKRXjBZCiFV4n3oknjhM"
        "stn64tZ_2W-5JsGY4Hc5n9yBXArwl93lqt7_RN5w6Cf0h4QyQ5v-65YGjQR0_FDW2QvzqY368QQMicAtaSqzs8KJZgnYb9c7d0zgdAZHzu6qMQvRL5"
        "hajrn1n91CbOpbISD08qNLyrdkt-bFTWhAI4vMQFh6WeZu0fM4lFd2NcRwr3XPksINHaQ-G_xBniIqbw0Ls1jF44-csFCur-kEgU8awapJzKnqDKgw"
    )
    key = rsa.RSAPublicNumbers(e=65537, n=from_base64url_uint(n)).public_key()
    assert to_jwk(key).n == n
    assert thumbprint(key) == "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


def test_jwks_with_one_key(jwt_key: KeyPair):
    (entry,) = jwks().model_dump()["keys"]
    assert entry == {"kty": "RSA", "alg": "RS256", "use": "sig", "kid": jwt_key.kid, "e": "AQAB", "n": entry["n"]}


def test_jwks_with_two_keys(key_pair: KeyPair, other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=other_key_pair.public_pem):
        kids = [k["kid"] for k in jwks().model_dump()["keys"]]
    assert kids == [key_pair.kid, other_key_pair.kid]


@pytest.mark.parametrize("pem_format", ["pkcs1_public", "private", "text"])
def test_jwks_rejects_additional_keys_it_would_ignore(key_pair: KeyPair, other_key_pair: KeyPair, pem_format: str):
    public_key = serialization.load_pem_public_key(other_key_pair.public_pem.encode())
    additional = {
        "pkcs1_public": public_key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.PKCS1).decode(),
        "private": other_key_pair.private_pem,
        "text": f"{other_key_pair.public_pem}\nnot a key",
    }[pem_format]
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=additional):
        with pytest.raises(ImproperlyConfigured):
            jwks()


@pytest.mark.parametrize("configured", [True, False])
def test_key_check_accepts_valid_or_unset_keys(key_pair: KeyPair, configured: bool):
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem if configured else "", JWT_ADDITIONAL_PUBLIC_KEYS=""):
        call_command("check")


@pytest.mark.parametrize(
    ("private_pem", "additional_pems"),
    [
        ("not a key", ""),
        ("-----BEGIN PRIVATE KEY-----\nZ2FyYmFnZQ==\n-----END PRIVATE KEY-----", ""),
        ("", "-----BEGIN PUBLIC KEY-----\nZ2FyYmFnZQ==\n-----END PUBLIC KEY-----"),
        ("", "not a key"),
    ],
)
def test_key_check_reports_invalid_keys(private_pem: str, additional_pems: str):
    with override_settings(JWT_PRIVATE_KEY=private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=additional_pems):
        with pytest.raises(SystemCheckError, match=r"authentication\.E001"):
            call_command("check")


@pytest.mark.parametrize(("env", "fails"), [("PROD", True), ("SANDBOX", False), ("LOCAL", False)])
def test_key_check_requires_a_signing_key_in_production(env: str, fails: bool):
    with override_settings(DEPLOYMENT_ENV=env, JWT_PRIVATE_KEY="", JWT_ADDITIONAL_PUBLIC_KEYS=""):
        if fails:
            with pytest.raises(SystemCheckError, match=r"authentication\.E002"):
                call_command("check")
        else:
            call_command("check")
