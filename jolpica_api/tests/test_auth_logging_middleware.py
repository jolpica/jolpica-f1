from __future__ import annotations

import base64
import pickle

import knox.auth
import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory, override_settings
from knox.models import AuthToken
from knox.settings import CONSTANTS
from rest_framework.authentication import BaseAuthentication, BasicAuthentication
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from jolpica_api.authentication.middleware import (
    ANONYMOUS,
    AUTH_METHOD_HEADER,
    USER_ID_HEADER,
    auth_logging_middleware,
    auth_method_name,
)


class AuthView(APIView):
    authentication_classes = [knox.auth.TokenAuthentication, BasicAuthentication]
    permission_classes = []

    def get(self, request):
        return Response({})


def call(request: HttpRequest, view=AuthView.as_view()):
    response = auth_logging_middleware(view)(request)
    response.render()
    return response


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="someone", password="secret-password")


def test_anonymous_request_is_marked_anonymous():
    response = call(APIRequestFactory().get("/"))

    assert response[AUTH_METHOD_HEADER] == ANONYMOUS
    assert USER_ID_HEADER not in response


def test_token_request_logs_user_id_without_the_token(user):
    _, token = AuthToken.objects.create(user=user)

    response = call(APIRequestFactory().get("/", HTTP_AUTHORIZATION=f"Token {token}"))

    assert response[AUTH_METHOD_HEADER] == "token"
    assert response[USER_ID_HEADER] == str(user.pk)
    header_values = " ".join(value for _, value in response.items())
    assert token not in header_values
    assert token[: CONSTANTS.TOKEN_KEY_LENGTH] not in header_values


def test_basic_auth_request_logs_user_id(user):
    credentials = base64.b64encode(b"someone:secret-password").decode()

    response = call(APIRequestFactory().get("/", HTTP_AUTHORIZATION=f"Basic {credentials}"))

    assert response[AUTH_METHOD_HEADER] == "basic"
    assert response[USER_ID_HEADER] == str(user.pk)


def test_invalid_token_is_marked_anonymous(db):
    response = call(APIRequestFactory().get("/", HTTP_AUTHORIZATION="Token jolpnot-a-real-token"))

    assert response.status_code == 401
    assert response[AUTH_METHOD_HEADER] == ANONYMOUS
    assert USER_ID_HEADER not in response


def test_cached_response_has_no_auth_headers(user):
    # cache_page pickles responses, which drops the DRF request, and serves them without running the view.
    _, token = AuthToken.objects.create(user=user)
    fresh = call(APIRequestFactory().get("/", HTTP_AUTHORIZATION=f"Token {token}"))
    cached = pickle.loads(pickle.dumps(fresh))

    response = auth_logging_middleware(lambda request: cached)(APIRequestFactory().get("/"))

    assert AUTH_METHOD_HEADER not in response
    assert USER_ID_HEADER not in response


def test_values_set_by_the_view_are_replaced():
    def view(request: HttpRequest) -> HttpResponse:
        response = HttpResponse()
        response[USER_ID_HEADER] = "1"
        response[AUTH_METHOD_HEADER] = "token"
        return response

    request = RequestFactory().get("/")
    response = auth_logging_middleware(view)(request)

    assert USER_ID_HEADER not in response
    assert AUTH_METHOD_HEADER not in response


def test_non_drf_view_logs_session_user(user):
    request = RequestFactory().get("/admin/")
    request.COOKIES[settings.SESSION_COOKIE_NAME] = "session-key"
    request.user = user

    response = auth_logging_middleware(lambda request: HttpResponse())(request)

    assert response[AUTH_METHOD_HEADER] == "session"
    assert response[USER_ID_HEADER] == str(user.pk)


def test_non_drf_view_without_session_cookie_does_not_read_the_user():
    class UnreadableUser:
        @property
        def is_authenticated(self):
            raise AssertionError("request.user should not be read without a session cookie")

    request = RequestFactory().get("/admin/")
    request.user = UnreadableUser()  # ty: ignore[invalid-assignment]  # stands in for the lazy user

    response = auth_logging_middleware(lambda request: HttpResponse())(request)

    assert AUTH_METHOD_HEADER not in response
    assert USER_ID_HEADER not in response


def test_non_drf_view_with_anonymous_session_has_no_auth_headers():
    request = RequestFactory().get("/admin/")
    request.COOKIES[settings.SESSION_COOKIE_NAME] = "session-key"
    request.user = AnonymousUser()

    response = auth_logging_middleware(lambda request: HttpResponse())(request)

    assert AUTH_METHOD_HEADER not in response


def test_unknown_authenticator_uses_its_class_name():
    class CustomAuthentication(BasicAuthentication):
        pass

    class OtherAuthentication(BaseAuthentication):
        pass

    assert auth_method_name(CustomAuthentication()) == "basic"
    assert auth_method_name(OtherAuthentication()) == "OtherAuthentication"


def test_middleware_is_installed():
    assert "jolpica_api.authentication.middleware.auth_logging_middleware" in settings.MIDDLEWARE


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "auth-logging"}}
)
def test_ergast_cache_hits_skip_authentication(client, user):
    _, token = AuthToken.objects.create(user=user)
    headers = {"Authorization": f"Token {token}"}

    miss = client.get("/ergast/f1/seasons/", headers=headers)
    hit = client.get("/ergast/f1/seasons/", headers=headers)

    assert miss.status_code == hit.status_code == 200
    assert miss[AUTH_METHOD_HEADER] == "token"
    assert miss[USER_ID_HEADER] == str(user.pk)
    assert AUTH_METHOD_HEADER not in hit
    assert USER_ID_HEADER not in hit
