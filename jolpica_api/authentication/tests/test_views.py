from datetime import timedelta

import jwt
import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from knox.models import AuthToken
from rest_framework.test import APIClient

from jolpica_api.authentication.models import Tier, UserProfile
from jolpica_api.authentication.throttles import ObtainJWTThrottle
from jolpica_api.authentication.tokens import issue_access_token

from .conftest import KeyPair

JWT_URL = "/auth/jwt/"


@pytest.fixture
def knox_token(user: User) -> str:
    _, token = AuthToken.objects.create(user=user)
    return token


def allow_exchange(user: User, **profile: object) -> None:
    UserProfile.objects.create(user=user, can_exchange_for_jwt=True, **profile)


def test_exchange_knox_token_for_jwt(user: User, knox_token: str, jwt_key: KeyPair):
    allow_exchange(user, tier=Tier.BRONZE)

    response = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")

    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    body = response.json()
    claims = jwt_key.decode(body["access"])
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "bronze"
    assert "expires_at" in body


@pytest.mark.parametrize("profile", [None, {}, {"can_exchange_for_jwt": False, "tier": Tier.GOLD}])
def test_exchange_is_refused_unless_the_profile_allows_it(user: User, knox_token: str, jwt_key: KeyPair, profile):
    if profile is not None:
        UserProfile.objects.create(user=user, **profile)

    response = APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")

    assert response.status_code == 403
    assert response.json() == {
        "detail": "This API token can't be exchanged for a JWT.",
        "code": "jwt_exchange_not_allowed",
    }
    assert UserProfile.objects.filter(user=user).count() == (0 if profile is None else 1)


def test_exchange_jwt_expires_no_later_than_knox_token(user: User, jwt_key: KeyPair):
    allow_exchange(user)
    auth_token, knox_token = AuthToken.objects.create(user=user, expiry=timedelta(minutes=5))
    response = Client().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")
    claims = jwt.decode(response.json()["access"], options={"verify_signature": False})
    assert claims["exp"] <= auth_token.expiry.timestamp()


def test_exchange_rejects_jwt(user: User, jwt_key: KeyPair):
    token = issue_access_token(user).encoded
    assert APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 401


def test_exchange_rejects_anonymous(db, jwt_key: KeyPair):
    assert APIClient().post(JWT_URL).status_code == 401


def test_exchange_without_key_is_unavailable(user: User, knox_token: str, no_jwt_key: None):
    allow_exchange(user)
    response = APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")
    assert response.status_code == 503
    assert response.json() == {"detail": "JWT issuance is not configured on this server."}


def test_exchange_refuses_knox_token_expiring_within_the_minimum_lifetime(user: User, jwt_key: KeyPair):
    allow_exchange(user)
    _, knox_token = AuthToken.objects.create(user=user, expiry=timedelta(seconds=59))
    response = APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}")
    assert response.status_code == 401
    assert response.json()["code"] == "token_expiring"


def test_exchange_is_limited_per_user(monkeypatch, user: User, knox_token: str, jwt_key: KeyPair):
    monkeypatch.setattr("time.time", lambda: 1_800_000_000.0)
    monkeypatch.setattr(ObtainJWTThrottle, "rate", (2, 3600))
    other_user = User.objects.create_user(username="other")
    allow_exchange(user)
    allow_exchange(other_user)
    _, other_token = AuthToken.objects.create(user=other_user)
    cache = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "obtain-jwt"}}
    with override_settings(CACHES=cache):
        statuses = [APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {knox_token}").status_code for _ in range(3)]
        other = APIClient().post(JWT_URL, HTTP_AUTHORIZATION=f"Token {other_token}")
    assert statuses == [200, 200, 429]
    assert other.status_code == 200
