from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from rest_framework.test import APIClient

from jolpica_api.authentication.middleware import AUTH_METHOD_HEADER, USER_ID_HEADER
from jolpica_api.authentication.tokens import JolpicaAccessToken

from .conftest import KeyPair


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="jwt_auth_user")


@pytest.fixture
def access_token(user: User, jwt_key: KeyPair) -> str:
    return str(JolpicaAccessToken.for_user(user))


@pytest.mark.parametrize("scheme", ["Bearer", "bearer", "BEARER"])
@pytest.mark.parametrize("url", ["/auth/", "/ergast/f1/seasons/"])
def test_jwt_authenticates_endpoints_with_any_scheme_case(user: User, access_token: str, scheme: str, url: str):
    response = Client().get(url, HTTP_AUTHORIZATION=f"{scheme} {access_token}")
    assert response.status_code == 200
    assert response[USER_ID_HEADER] == str(user.pk)
    assert response[AUTH_METHOD_HEADER] == "jwt"


def test_invalid_jwt_is_rejected(jwt_key: KeyPair):
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION="Bearer not-a-jwt")
    assert response.status_code == 401
    assert response.json() == {"detail": "Token is invalid", "code": "token_not_valid"}


def test_expired_jwt_is_rejected(user: User, jwt_key: KeyPair):
    token = JolpicaAccessToken.for_user(user, lifetime=timedelta(seconds=-1))
    assert APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 401
