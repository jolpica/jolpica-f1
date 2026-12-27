from datetime import datetime

import jwt
import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from knox.models import AuthToken
from rest_framework.test import APIClient

from jolpica_api.authentication.middleware import AUTH_METHOD_HEADER
from jolpica_api.authentication.models import Tier, UserProfile
from jolpica_api.authentication.tokens import JolpicaAccessToken, public_key_thumbprint

from .conftest import KeyPair

JWT_URL = "/auth/jwt/"
JWKS_URL = "/.well-known/jwks.json"


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="exchange_user")


@pytest.fixture
def knox_token(user: User) -> str:
    _, token = AuthToken.objects.create(user=user)
    return token


def test_exchange_knox_token_for_jwt(user: User, knox_token: str, jwt_key: KeyPair):
    UserProfile.objects.create(user=user, tier=Tier.BRONZE)
    before = timezone.now()

    response = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access", "expires_at"}
    claims = jwt.decode(
        body["access"],
        jwt_key.public_pem,
        algorithms=["RS256"],
        audience="jolpica-f1-api",
        issuer="https://api.jolpi.ca",
    )
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "bronze"
    assert datetime.fromisoformat(body["expires_at"]).timestamp() == claims["exp"]
    assert 3599 <= claims["exp"] - before.timestamp() <= 3605
    assert response[AUTH_METHOD_HEADER] == "token"
    assert response["Cache-Control"] == "no-store"


def test_exchange_rejects_jwt(user: User, jwt_key: KeyPair):
    token = JolpicaAccessToken.for_user(user)
    response = APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 401


def test_exchange_rejects_anonymous(db, jwt_key: KeyPair):
    assert APIClient().post(JWT_URL).status_code == 401


def test_exchange_rejects_get(knox_token: str, jwt_key: KeyPair):
    assert APIClient().get(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}").status_code == 405


def test_exchange_without_key_is_unavailable(knox_token: str, no_jwt_key: None):
    response = APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")
    assert response.status_code == 503


def test_jwks_endpoint_with_key(db, jwt_key: KeyPair):
    response = Client().get(JWKS_URL)
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    (key,) = response.json()["keys"]
    assert key["kid"] == public_key_thumbprint(jwt_key.public_pem)
    assert key["alg"] == "RS256"


def test_jwks_endpoint_without_key(db, no_jwt_key: None):
    response = Client().get(JWKS_URL)
    assert response.status_code == 200
    assert response.json() == {"keys": []}


def test_jwks_endpoint_ignores_bad_bearer(db, jwt_key: KeyPair):
    assert Client().get(JWKS_URL, HTTP_AUTHORIZATION="Bearer garbage").status_code == 200


def test_jwks_verifies_issued_token(user: User, knox_token: str, jwt_key: KeyPair):
    """A client can verify an issued token using only the public JWKS."""
    access = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}").json()["access"]
    jwk_set = jwt.PyJWKSet.from_dict(Client().get(JWKS_URL).json())
    signing_key = jwk_set[jwt.get_unverified_header(access)["kid"]]
    claims = jwt.decode(access, signing_key, algorithms=["RS256"], audience="jolpica-f1-api")
    assert claims["sub"] == str(user.pk)
