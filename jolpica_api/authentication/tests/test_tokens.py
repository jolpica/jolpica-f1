from datetime import timedelta

import jwt
import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenError

from jolpica_api.authentication.models import Tier, UserProfile
from jolpica_api.authentication.tokens import (
    JolpicaAccessToken,
    SigningKeyNotConfigured,
    jwks,
    public_key_thumbprint,
    split_pems,
)

from .conftest import KeyPair

# Reference thumbprint computed independently with jwcrypto's JWK.thumbprint() (RFC 7638, SHA-256)
REFERENCE_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAnGNiNuMIRx2uESp3ioCP
uisSfQp72IXq8a1QbgiZhc+x8oX77iDakXQhMOhULGGRTPm98ryfpSsWUUnps3ya
juSyf9m9exoziLmdaHIxZIbXKB44ieKB3B0gh5/3uJeH0iDjvFaqDPVkDq7aHOw0
2OZ0u9eFVK9+K6SVJsIjpqbsIlkE9Srtm0CCTqVU8z5RRkqW2VZj2mH5zGwNPluO
uKJt7YM/Bw72F/W4poReu19wrl6KWckHRqBV4aoHv6Q6Au64QQJnHlIVHsf9h72U
PXYQ3ADNfgJRLaH6sB8qF3G0KdP4+9KJjZ1o/999n77IZCQARN+Fvpst0muWRnox
mQIDAQAB
-----END PUBLIC KEY-----
"""
REFERENCE_THUMBPRINT = "lA8Az7QOyzPmKqP5wAdK03bLi4bKwxiJ9yV-W94jMYI"


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="jwt_user")


def decode(token: str, key: KeyPair) -> dict:
    return jwt.decode(
        token, key.public_pem, algorithms=["RS256"], audience="jolpica-f1-api", issuer="https://api.jolpi.ca"
    )


def test_thumbprint_matches_rfc7638_reference():
    assert public_key_thumbprint(REFERENCE_PUBLIC_KEY) == REFERENCE_THUMBPRINT


def test_split_pems():
    assert split_pems("") == []
    assert split_pems(REFERENCE_PUBLIC_KEY + "\n" + REFERENCE_PUBLIC_KEY) == [REFERENCE_PUBLIC_KEY.strip()] * 2


def test_token_claims(user: User, jwt_key: KeyPair):
    before = int(timezone.now().timestamp())
    token = str(JolpicaAccessToken.for_user(user))

    claims = decode(token, jwt_key)
    assert claims["sub"] == str(user.pk)
    assert isinstance(claims["sub"], str)
    assert claims["tier"] == "free"
    assert "origins" not in claims
    assert claims["iss"] == "https://api.jolpi.ca"
    assert claims["aud"] == "jolpica-f1-api"
    assert claims["jti"]
    assert before <= claims["iat"] <= before + 5
    assert claims["exp"] - claims["iat"] == 3600


def test_token_header_has_kid(user: User, jwt_key: KeyPair):
    token = str(JolpicaAccessToken.for_user(user))
    header = jwt.get_unverified_header(token)
    assert header == {"alg": "RS256", "typ": "JWT", "kid": public_key_thumbprint(jwt_key.public_pem)}


def test_token_includes_tier_and_origins(user: User, jwt_key: KeyPair):
    UserProfile.objects.create(user=user, tier=Tier.GOLD, allowed_origins=["https://a.example", "https://b.example"])
    claims = decode(str(JolpicaAccessToken.for_user(user)), jwt_key)
    assert claims["tier"] == "gold"
    assert claims["origins"] == ["https://a.example", "https://b.example"]


def test_token_custom_lifetime(user: User, jwt_key: KeyPair):
    claims = decode(str(JolpicaAccessToken.for_user(user, lifetime=timedelta(days=30))), jwt_key)
    assert claims["exp"] - claims["iat"] == 30 * 24 * 3600


def test_issuing_without_key_raises(user: User, no_jwt_key: None):
    with pytest.raises(SigningKeyNotConfigured):
        str(JolpicaAccessToken.for_user(user))


def test_token_round_trip(user: User, jwt_key: KeyPair):
    token = JolpicaAccessToken(str(JolpicaAccessToken.for_user(user)))
    assert token["sub"] == str(user.pk)


def test_token_signed_by_unpublished_key_is_rejected(user: User, jwt_key: KeyPair, other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem):
        token = str(JolpicaAccessToken.for_user(user))
    with pytest.raises(TokenError):
        JolpicaAccessToken(token)


def test_token_with_kid_of_other_key_is_rejected(user: User, jwt_key: KeyPair, other_key_pair: KeyPair):
    """A token claiming a published kid but signed by a different key fails signature verification."""
    payload = decode(str(JolpicaAccessToken.for_user(user)), jwt_key)
    forged = jwt.encode(
        payload,
        other_key_pair.private_pem,
        algorithm="RS256",
        headers={"kid": public_key_thumbprint(jwt_key.public_pem)},
    )
    with pytest.raises(TokenError):
        JolpicaAccessToken(forged)


@pytest.mark.parametrize(
    "changes",
    [{"exp": None}, {"aud": "other"}, {"iss": "https://evil.example"}, {"jti": None}],
)
def test_token_with_bad_claims_is_rejected(user: User, jwt_key: KeyPair, changes: dict):
    payload = decode(str(JolpicaAccessToken.for_user(user)), jwt_key)
    for claim, value in changes.items():
        if value is None:
            del payload[claim]
        else:
            payload[claim] = value
    token = jwt.encode(
        payload, jwt_key.private_pem, algorithm="RS256", headers={"kid": public_key_thumbprint(jwt_key.public_pem)}
    )
    with pytest.raises(TokenError):
        JolpicaAccessToken(token)


def test_token_without_kid_is_rejected(user: User, jwt_key: KeyPair):
    payload = decode(str(JolpicaAccessToken.for_user(user)), jwt_key)
    with pytest.raises(TokenError):
        JolpicaAccessToken(jwt.encode(payload, jwt_key.private_pem, algorithm="RS256"))


def test_hs256_token_is_rejected(user: User, jwt_key: KeyPair):
    """The public key must not be usable as an HMAC secret (algorithm confusion)."""
    payload = decode(str(JolpicaAccessToken.for_user(user)), jwt_key)
    token = jwt.encode(payload, "s" * 64, algorithm="HS256", headers={"kid": public_key_thumbprint(jwt_key.public_pem)})
    with pytest.raises(TokenError):
        JolpicaAccessToken(token)


def test_rotation_old_key_token_still_verifies(user: User, key_pair: KeyPair, other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=""):
        old_token = str(JolpicaAccessToken.for_user(user))

    # The new key signs; the old one stays published until its tokens expire
    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=key_pair.public_pem):
        assert JolpicaAccessToken(old_token)["sub"] == str(user.pk)
        new_token = str(JolpicaAccessToken.for_user(user))
        assert jwt.get_unverified_header(new_token)["kid"] == public_key_thumbprint(other_key_pair.public_pem)
        assert JolpicaAccessToken(new_token)["sub"] == str(user.pk)

    # Removing the old key from the JWKS revokes its tokens
    with override_settings(JWT_PRIVATE_KEY=other_key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=""):
        with pytest.raises(TokenError):
            JolpicaAccessToken(old_token)


def test_jwks_without_key(no_jwt_key: None):
    assert jwks().model_dump() == {"keys": []}


def test_jwks_with_one_key(jwt_key: KeyPair):
    (entry,) = jwks().model_dump()["keys"]
    assert set(entry) == {"kty", "n", "e", "kid", "alg", "use"}
    assert entry["kty"] == "RSA"
    assert entry["alg"] == "RS256"
    assert entry["use"] == "sig"
    assert entry["e"] == "AQAB"
    assert entry["kid"] == public_key_thumbprint(jwt_key.public_pem)


def test_jwks_with_two_keys(key_pair: KeyPair, other_key_pair: KeyPair):
    with override_settings(
        JWT_PRIVATE_KEY=key_pair.private_pem,
        # The active key repeated in the additional keys is only published once
        JWT_ADDITIONAL_PUBLIC_KEYS=other_key_pair.public_pem + key_pair.public_pem,
    ):
        kids = [k["kid"] for k in jwks().model_dump()["keys"]]
    assert kids == [public_key_thumbprint(key_pair.public_pem), public_key_thumbprint(other_key_pair.public_pem)]


def test_jwks_with_only_additional_keys(other_key_pair: KeyPair):
    with override_settings(JWT_PRIVATE_KEY="", JWT_ADDITIONAL_PUBLIC_KEYS=other_key_pair.public_pem):
        kids = [k["kid"] for k in jwks().model_dump()["keys"]]
    assert kids == [public_key_thumbprint(other_key_pair.public_pem)]
