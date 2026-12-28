import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.test import override_settings
from rest_framework_simplejwt.exceptions import TokenError

from jolpica_api.authentication.models import Tier, UserProfile
from jolpica_api.authentication.tokens import JolpicaAccessToken, SigningKeyNotConfigured, jwks

from .conftest import KeyPair


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="jwt_user")


def decode(token: str, key: KeyPair) -> dict:
    return jwt.decode(
        token, key.public_pem, algorithms=["RS256"], audience="jolpica-f1-api", issuer="https://api.jolpi.ca"
    )


def test_token_claims_and_header(user: User, jwt_key: KeyPair):
    UserProfile.objects.create(user=user, tier=Tier.GOLD, allowed_origins=["https://a.example"])
    token = str(JolpicaAccessToken.for_user(user))

    assert jwt.get_unverified_header(token) == {"alg": "RS256", "typ": "JWT", "kid": jwt_key.kid}
    claims = decode(token, jwt_key)
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "gold"
    assert claims["origins"] == ["https://a.example"]
    assert claims["exp"] - claims["iat"] == 3600
    assert claims["jti"]


def test_issuing_without_key_raises(user: User, no_jwt_key: None):
    with pytest.raises(SigningKeyNotConfigured):
        str(JolpicaAccessToken.for_user(user))


def test_token_signed_by_unpublished_key_is_rejected(user: User, jwt_key: KeyPair, other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem):
        token = str(JolpicaAccessToken.for_user(user))
    with pytest.raises(TokenError):
        JolpicaAccessToken(token)


@pytest.mark.parametrize(
    "change",
    [{"iat": None}, {"exp": "9999999999"}, {"exp": 10**30}, {"sub": "abc"}, {"sub": " 1"}],
)
def test_token_with_missing_or_malformed_claim_is_rejected(user: User, jwt_key: KeyPair, change: dict):
    payload = decode(str(JolpicaAccessToken.for_user(user)), jwt_key) | change
    payload = {k: v for k, v in payload.items() if v is not None}
    token = jwt.encode(payload, jwt_key.private_pem, algorithm="RS256", headers={"kid": jwt_key.kid})
    with pytest.raises(TokenError):
        JolpicaAccessToken(token)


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
        old_token = str(JolpicaAccessToken.for_user(user))

    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=key_pair.public_pem):
        assert JolpicaAccessToken(old_token)["sub"] == str(user.pk)
        new_token = str(JolpicaAccessToken.for_user(user))
        assert jwt.get_unverified_header(new_token)["kid"] == other_key_pair.kid

    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=""):
        with pytest.raises(TokenError):
            JolpicaAccessToken(old_token)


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
