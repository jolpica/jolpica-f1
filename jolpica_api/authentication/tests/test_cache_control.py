from __future__ import annotations

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings
from knox.models import AuthToken

from jolpica_api.authentication.cache_control import public_cache_control_middleware
from jolpica_api.authentication.models import UserProfile
from jolpica_api.authentication.tokens import issue_access_token

from .conftest import KeyPair

SEASONS_URL = "/ergast/f1/seasons/"
ORIGIN = "https://app.example"


@pytest.fixture(autouse=True)
def locmem_cache(request: pytest.FixtureRequest):
    """A fresh cache per test, so cache_page hits and misses are deterministic."""
    location = f"cache-control-{request.node.name}"
    with override_settings(
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": location}}
    ):
        yield


def directives(response: HttpResponse) -> set[str]:
    return {d.split("=", 1)[0].strip() for d in response["Cache-Control"].split(",")}


def knox_header(user: User) -> str:
    return f"Token {AuthToken.objects.create(user=user)[1]}"


def bearer_header(user: User) -> str:
    return f"Bearer {issue_access_token(user).encoded}"


def test_middleware_is_installed():
    assert "jolpica_api.authentication.cache_control.public_cache_control_middleware" in settings.MIDDLEWARE


def test_anonymous_ergast_response_is_public(db):
    response = Client().get(SEASONS_URL)
    assert response.status_code == 200
    assert directives(response) == {"public", "max-age"}


@pytest.mark.parametrize("origin", [{}, {"Origin": ORIGIN}])
@pytest.mark.parametrize("credential", [knox_header, bearer_header])
def test_token_ergast_response_is_public(user: User, jwt_key: KeyPair, credential, origin: dict[str, str]):
    response = Client().get(SEASONS_URL, headers={"Authorization": credential(user)} | origin)
    assert response.status_code == 200
    assert directives(response) == {"public", "max-age"}


def test_cached_copy_is_public_too(db):
    assert directives(Client().get(SEASONS_URL)) == {"public", "max-age"}
    cached = Client().get(SEASONS_URL)
    assert directives(cached) == {"public", "max-age"}
    assert cached["Cache-Control"].count("public") == 1


def respond(path: str, status: int, cache_control: str, **headers: str) -> HttpResponse:
    response = HttpResponse(status=status)
    response["Cache-Control"] = cache_control
    middleware = public_cache_control_middleware(lambda request: response)
    return middleware(RequestFactory().get(path, headers=headers))


@pytest.mark.parametrize("status", [200, 304])
def test_cacheable_statuses_are_public(status: int):
    assert directives(respond(SEASONS_URL, status, "max-age=600")) == {"public", "max-age"}


@pytest.mark.parametrize("status", [201, 301, 404, 429, 500])
def test_other_statuses_are_not_public(status: int):
    assert directives(respond(SEASONS_URL, status, "max-age=600")) == {"max-age"}


@pytest.mark.parametrize("cache_control", ["no-store", "private, max-age=600", "no-cache, max-age=600", "no-cache"])
def test_responses_without_a_shared_max_age_are_unchanged(cache_control: str):
    assert respond(SEASONS_URL, 200, cache_control)["Cache-Control"] == cache_control


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete", "options"])
def test_non_get_responses_are_not_public(method: str):
    response = HttpResponse()
    response["Cache-Control"] = "max-age=600"
    middleware = public_cache_control_middleware(lambda request: response)
    assert middleware(getattr(RequestFactory(), method)(SEASONS_URL))["Cache-Control"] == "max-age=600"


def test_head_response_is_public(db):
    assert directives(Client().head(SEASONS_URL)) == {"public", "max-age"}


def test_admin_pages_are_not_public(admin_user: User):
    client = Client()
    client.force_login(admin_user)
    response = client.get("/admin/")
    assert response.status_code == 200
    assert "public" not in directives(response)
    assert {"private", "no-store"} <= directives(response)


def test_responses_without_cache_control_are_unchanged():
    middleware = public_cache_control_middleware(lambda request: HttpResponse())
    assert "Cache-Control" not in middleware(RequestFactory().get(SEASONS_URL))


def test_jwt_endpoint_stays_no_store(user: User, jwt_key: KeyPair):
    UserProfile.objects.create(user=user, can_exchange_for_jwt=True)
    response = Client().post("/auth/jwt/", headers={"Authorization": knox_header(user)})
    assert response.status_code == 200
    assert directives(response) == {"no-store"}
