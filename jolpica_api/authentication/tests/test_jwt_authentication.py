from datetime import timedelta

import jwt
import pytest
from django.contrib.auth.models import User
from django.test import Client
from knox.models import AuthToken
from rest_framework.test import APIClient

from jolpica_api.authentication.middleware import AUTH_METHOD_HEADER, USER_ID_HEADER
from jolpica_api.authentication.tokens import JolpicaAccessToken, public_key_thumbprint

from .conftest import KeyPair


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="jwt_auth_user")


@pytest.fixture
def access_token(user: User, jwt_key: KeyPair) -> str:
    return str(JolpicaAccessToken.for_user(user))


def test_jwt_authenticates_drf_endpoint(user: User, access_token: str):
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {access_token}")
    assert response.status_code == 200
    assert response.json() == {"user": "jwt_auth_user"}


def test_jwt_authentication_is_logged_as_jwt(user: User, access_token: str):
    response = Client().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {access_token}")
    assert response.status_code == 200
    assert response[USER_ID_HEADER] == str(user.pk)
    assert response[AUTH_METHOD_HEADER] == "jwt"


def test_knox_still_authenticates(user: User, jwt_key: KeyPair):
    _, token = AuthToken.objects.create(user=user)
    response = Client().get("/auth/", HTTP_AUTHORIZATION=f"Token {token}")
    assert response.status_code == 200
    assert response.json() == {"user": "jwt_auth_user"}
    assert response[AUTH_METHOD_HEADER] == "token"


def test_jwt_authenticates_ergast_endpoint(user: User, access_token: str):
    response = Client().get("/ergast/f1/seasons/", HTTP_AUTHORIZATION=f"Bearer {access_token}")
    assert response.status_code == 200
    assert response[AUTH_METHOD_HEADER] == "jwt"


def test_invalid_jwt_is_rejected(jwt_key: KeyPair):
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION="Bearer not-a-jwt")
    assert response.status_code == 401


def test_expired_jwt_is_rejected(user: User, jwt_key: KeyPair):
    token = JolpicaAccessToken.for_user(user, lifetime=timedelta(seconds=-1))
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 401


def test_jwt_for_inactive_user_is_rejected(user: User, access_token: str):
    user.is_active = False
    user.save()
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {access_token}")
    assert response.status_code == 401


def test_jwt_with_wrong_audience_is_rejected(user: User, access_token: str, jwt_key: KeyPair):
    payload = jwt.decode(access_token, options={"verify_signature": False})
    payload["aud"] = "someone-else"
    token = jwt.encode(
        payload, jwt_key.private_pem, algorithm="RS256", headers={"kid": public_key_thumbprint(jwt_key.public_pem)}
    )
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 401


def test_proxy_identity_headers_are_not_trusted(db, jwt_key: KeyPair):
    response = APIClient().get("/auth/", HTTP_X_JOLPICA_USER="1", HTTP_X_JOLPICA_TIER="gold")
    assert response.json() == {"user": "AnonymousUser"}
