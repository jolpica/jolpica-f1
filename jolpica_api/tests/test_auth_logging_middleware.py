from __future__ import annotations

import base64
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.cache import cache
from django.db import connection
from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from knox.models import AuthToken
from knox.settings import CONSTANTS
from rest_framework.authentication import BaseAuthentication
from rest_framework.authentication import BasicAuthentication as DRFBasicAuthentication

from jolpica_api.authentication.authentication import BasicAuthentication, JWTAuthentication, TokenAuthentication
from jolpica_api.authentication.middleware import (
    AUTH_METHOD_HEADER,
    TIER_HEADER,
    USER_ID_HEADER,
    auth_logging_middleware,
)
from jolpica_api.authentication.views import LoginView
from jolpica_api.dumps.models import Dump
from jolpica_api.ergastapi.views import ErgastModelViewSet

MIDDLEWARE_PATH = "jolpica_api.authentication.middleware.auth_logging_middleware"
SEASONS_URL = "/ergast/f1/seasons/"

# Each test gets a fresh, empty local cache so cache_page hits and misses are deterministic.
pytestmark = pytest.mark.usefixtures("locmem_cache")


@pytest.fixture
def locmem_cache(request: pytest.FixtureRequest):
    location = f"auth-logging-{request.node.name}"
    with override_settings(
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": location}}
    ):
        yield


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="someone", password="secret-password")


@pytest.fixture
def token(user: User) -> str:
    _, token = AuthToken.objects.create(user=user)
    return token


def assert_not_logged(response: HttpResponse) -> None:
    assert USER_ID_HEADER not in response
    assert AUTH_METHOD_HEADER not in response
    assert TIER_HEADER not in response


def assert_logged(response: HttpResponse, user: User, method: str) -> None:
    assert response[USER_ID_HEADER] == str(user.pk)
    assert response[AUTH_METHOD_HEADER] == method
    assert TIER_HEADER not in response


def basic_credentials(username: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


def test_middleware_is_installed():
    assert MIDDLEWARE_PATH in settings.MIDDLEWARE


def test_anonymous_request_is_not_logged(client: Client, db):
    response = client.get(SEASONS_URL)

    assert response.status_code == 200
    assert_not_logged(response)


def test_token_request_logs_user_id_without_the_token(client: Client, user: User, token: str):
    response = client.get(SEASONS_URL, headers={"Authorization": f"Token {token}"})

    assert response.status_code == 200
    assert_logged(response, user, "token")
    header_values = " ".join(value for _, value in response.items())
    assert token not in header_values
    assert token[: CONSTANTS.TOKEN_KEY_LENGTH] not in header_values


def test_basic_auth_login_logs_user_id(client: Client, user: User):
    response = client.post("/auth/login/", headers={"Authorization": basic_credentials("someone", "secret-password")})

    assert response.status_code == 200
    assert_logged(response, user, "basic")


@pytest.mark.parametrize("token", ["jolpnot-a-real-token", "jolp\xff\xfe"])
def test_invalid_token_is_not_logged(client: Client, db, token: str):
    response = client.get(SEASONS_URL, headers={"Authorization": f"Token {token}"})

    assert response.status_code == 401
    assert_not_logged(response)


def test_invalid_basic_credentials_are_not_logged(client: Client, user: User):
    response = client.post("/auth/login/", headers={"Authorization": basic_credentials("someone", "wrong")})

    assert response.status_code == 401
    assert_not_logged(response)


@pytest.mark.parametrize(
    ("query", "headers", "expected_status"),
    [
        ("?format=bogus", {}, 404),
        ("", {"Accept": "application/bogus"}, 406),
    ],
)
def test_view_failing_before_authentication_is_not_authenticated_again(
    client: Client, token: str, query: str, headers: dict[str, str], expected_status: int
):
    with CaptureQueriesContext(connection) as queries:
        response = client.get(SEASONS_URL + query, headers={**headers, "Authorization": f"Token {token}"})

    assert response.status_code == expected_status
    assert len(queries) == 0
    assert_not_logged(response)


def test_undecodable_token_on_a_failing_view_does_not_error(client: Client, db):
    response = client.get(f"{SEASONS_URL}?format=bogus", HTTP_AUTHORIZATION="Token jolp\xff\xfe")

    assert response.status_code == 404
    assert_not_logged(response)


def test_login_failing_before_authentication_does_not_check_the_password(client: Client, user: User):
    with patch.object(User, "check_password") as check_password:
        response = client.post(
            "/auth/login/?format=bogus", headers={"Authorization": basic_credentials("someone", "secret-password")}
        )

    assert response.status_code == 404
    check_password.assert_not_called()
    assert_not_logged(response)


@pytest.mark.parametrize("url", ["/data/dumps/download/latest/", "/data/dumps/download/delayed/"])
def test_token_authenticated_redirect_is_logged(client: Client, user: User, token: str, url: str):
    user.user_permissions.add(Permission.objects.get(codename="can_download_latest_dump"))
    Dump.objects.create(
        dump_type="csv",
        file_hash="a" * 64,
        key="dump.zip",
        file_size=1000,
        upload_status="completed",
        uploaded_at=timezone.now() - timedelta(days=30),
    )

    with patch("jolpica_api.dumps.views.generate_download_presigned_url", return_value="https://s3.example/dump"):
        response = client.get(url, headers={"Authorization": f"Token {token}"})

    assert response.status_code == 302
    assert_logged(response, user, "token")


def test_ergast_cache_hits_are_not_logged(client: Client, user: User, token: str):
    headers = {"Authorization": f"Token {token}"}

    miss = client.get(SEASONS_URL, headers=headers)
    hit = client.get(SEASONS_URL, headers=headers)

    assert miss.status_code == hit.status_code == 200
    assert_logged(miss, user, "token")
    assert_not_logged(hit)


@pytest.mark.parametrize("from_cache", [False, True])
def test_session_cookie_on_ergast_is_ignored_without_extra_work(client: Client, user: User, from_cache: bool):
    if from_cache:
        client.get(SEASONS_URL)
    client.force_login(user)

    with CaptureQueriesContext(connection) as queries:
        response = client.get(SEASONS_URL)

    assert response.status_code == 200
    if from_cache:
        assert len(queries) == 0
    else:
        assert not any("django_session" in query["sql"] for query in queries.captured_queries)
    assert "Cookie" not in response.get("Vary", "")
    assert_not_logged(response)


def test_bogus_session_cookie_on_ergast_cache_hit_is_left_alone(client: Client, db):
    client.get(SEASONS_URL)
    client.cookies[settings.SESSION_COOKIE_NAME] = "not-a-real-session"

    with CaptureQueriesContext(connection) as queries:
        response = client.get(SEASONS_URL)

    assert response.status_code == 200
    assert len(queries) == 0
    assert "Set-Cookie" not in response
    assert "Cookie" not in response.get("Vary", "")
    assert_not_logged(response)


def test_session_cookie_on_404_page_is_ignored_without_extra_work(client: Client, user: User):
    client.force_login(user)

    with CaptureQueriesContext(connection) as queries:
        response = client.get("/no-such-page/")

    assert response.status_code == 404
    assert len(queries) == 0
    assert "Cookie" not in response.get("Vary", "")
    assert_not_logged(response)


def test_admin_with_session_is_logged(client: Client, db):
    admin = User.objects.create_superuser(username="admin", password="admin-password")
    client.force_login(admin)

    response = client.get("/admin/")

    assert response.status_code == 200
    assert_logged(response, admin, "session")


def test_admin_without_session_is_not_logged(client: Client, db):
    response = client.get("/admin/")

    assert response.status_code == 302
    assert_not_logged(response)


def test_plain_view_reading_the_session_user_is_logged(client: Client, user: User):
    client.force_login(user)

    response = client.get("/test/")

    assert response.status_code == 200
    assert_logged(response, user, "session")


def test_cached_header_values_are_replaced(db):
    def view(request: HttpRequest) -> HttpResponse:
        response = HttpResponse()
        response[USER_ID_HEADER] = "1"
        response[AUTH_METHOD_HEADER] = "jwt"
        response[TIER_HEADER] = "gold"
        return response

    response = auth_logging_middleware(view)(RequestFactory().get("/"))

    assert_not_logged(response)


@pytest.mark.parametrize(
    ("url", "method", "credentials"),
    [
        (SEASONS_URL, "token", None),
        ("/auth/login/", "basic", ("someone", "secret-password")),
    ],
)
def test_logging_adds_no_queries(user: User, token: str, url: str, method: str, credentials: tuple[str, str] | None):
    authorization = basic_credentials(*credentials) if credentials else f"Token {token}"
    # Clients are created after each override because the test client caches the middleware chain.
    with override_settings(MIDDLEWARE=[path for path in settings.MIDDLEWARE if path != MIDDLEWARE_PATH]):
        with CaptureQueriesContext(connection) as without_logging:
            Client().generic("POST" if credentials else "GET", url, HTTP_AUTHORIZATION=authorization)
    cache.clear()  # so the second request also misses cache_page
    with CaptureQueriesContext(connection) as with_logging:
        response = Client().generic("POST" if credentials else "GET", url, HTTP_AUTHORIZATION=authorization)

    assert_logged(response, user, method)
    assert len(with_logging) == len(without_logging)


def test_authentication_classes_are_the_recording_subclasses():
    assert settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] == (
        "jolpica_api.authentication.authentication.TokenAuthentication",
        "jolpica_api.authentication.authentication.JWTAuthentication",
    )
    assert ErgastModelViewSet.authentication_classes == [TokenAuthentication, JWTAuthentication]
    assert LoginView.authentication_classes == [BasicAuthentication]
    assert issubclass(BasicAuthentication, DRFBasicAuthentication)
    assert issubclass(JWTAuthentication, BaseAuthentication)


@pytest.mark.parametrize("scheme", ["knoxApiToken", "jwtAuth"])
def test_openapi_schema_keeps_the_security_schemes(scheme: str):
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert scheme in schema["components"]["securitySchemes"]
    security = [op["security"] for path in schema["paths"].values() for op in path.values() if "security" in op]
    assert {scheme: []} in [entry for ops in security for entry in ops]


@pytest.mark.parametrize("url", ["/auth/logout/", "/auth/logoutall/"])
def test_token_logout_is_logged(client: Client, user: User, token: str, url: str):
    response = client.post(url, HTTP_AUTHORIZATION=f"Token {token}")

    assert response.status_code == 204
    assert_logged(response, user, "token")
