from datetime import timedelta

import jwt
import pytest
from django.contrib.auth.models import User
from django.test import Client
from knox.models import AuthToken
from rest_framework.test import APIClient

from jolpica_api.authentication.models import Tier, UserProfile
from jolpica_api.authentication.tokens import JolpicaAccessToken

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

    response = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")

    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    body = response.json()
    claims = jwt.decode(
        body["access"],
        jwt_key.public_pem,
        algorithms=["RS256"],
        audience="jolpica-f1-api",
        issuer="https://api.jolpi.ca",
    )
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "bronze"
    assert "expires_at" in body


def test_exchange_jwt_expires_no_later_than_knox_token(user: User, jwt_key: KeyPair):
    auth_token, knox_token = AuthToken.objects.create(user=user, expiry=timedelta(minutes=5))
    response = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")
    claims = jwt.decode(response.json()["access"], options={"verify_signature": False})
    assert claims["exp"] <= auth_token.expiry.timestamp()


def test_exchange_rejects_jwt(user: User, jwt_key: KeyPair):
    token = JolpicaAccessToken.for_user(user)
    assert APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 401


def test_exchange_rejects_anonymous(db, jwt_key: KeyPair):
    assert APIClient().post(JWT_URL).status_code == 401


def test_exchange_without_key_is_unavailable(knox_token: str, no_jwt_key: None):
    assert APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}").status_code == 503


def test_jwks_endpoint_verifies_issued_token(user: User, knox_token: str, jwt_key: KeyPair):
    access = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}").json()["access"]
    response = Client().get(JWKS_URL)
    assert response.status_code == 200
    jwk_set = jwt.PyJWKSet.from_dict(response.json())
    claims = jwt.decode(access, jwk_set[jwt_key.kid], algorithms=["RS256"], audience="jolpica-f1-api")
    assert claims["sub"] == str(user.pk)


@pytest.mark.parametrize("method", ["get", "head"])
def test_jwks_endpoint_methods(method: str, jwt_key: KeyPair):
    response = getattr(Client(), method)(JWKS_URL)
    assert response.status_code == 200
    assert response["Cache-Control"] == "public, max-age=300"
