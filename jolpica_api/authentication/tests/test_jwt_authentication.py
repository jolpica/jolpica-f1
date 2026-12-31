import os
import subprocess
import sys
from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission, User
from django.test import Client
from knox.models import AuthToken
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView

from jolpica_api.authentication.authentication import JWTAuthentication
from jolpica_api.authentication.middleware import AUTH_METHOD_HEADER, TIER_HEADER, USER_ID_HEADER
from jolpica_api.authentication.models import Tier
from jolpica_api.authentication.tokens import issue_access_token

from .conftest import KeyPair


@pytest.fixture
def access_token(user: User, jwt_key: KeyPair) -> str:
    return issue_access_token(user).encoded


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
    token = issue_access_token(user, lifetime=timedelta(seconds=-1)).encoded
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 401
    assert response.json() == {"detail": "Token is expired", "code": "token_not_valid"}


@pytest.mark.parametrize("header", ["Bearer", "Bearer a b"])
def test_bearer_header_without_exactly_one_token_is_rejected(jwt_key: KeyPair, header: str):
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=header)
    assert response.status_code == 400
    assert response["WWW-Authenticate"] == (
        'Bearer realm="api", error="invalid_request", '
        'error_description="Authorization header must contain two space-delimited values"'
    )
    assert response.json() == {
        "detail": "Authorization header must contain two space-delimited values",
        "code": "bad_authorization_header",
    }


def test_other_scheme_is_left_to_other_authenticators(db: None, jwt_key: KeyPair):
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION="Basic Zm9vOmJhcg==")
    assert response.status_code == 200
    assert response.json() == {"user": "AnonymousUser"}


def test_jwt_for_inactive_user_is_rejected(user: User, access_token: str):
    user.is_active = False
    user.save()
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {access_token}")
    assert response.status_code == 401
    assert response.json() == {"detail": "User is inactive", "code": "user_inactive"}


def test_jwt_for_deleted_user_is_rejected(user: User, access_token: str):
    user.delete()
    response = APIClient().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {access_token}")
    assert response.status_code == 401
    assert response.json() == {"detail": "User not found", "code": "user_not_found"}


class _JWTOnlyView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response()


def test_401_without_credentials_names_the_bearer_scheme(jwt_key: KeyPair):
    # DRF sends the first authenticator's header, so only views that list JWTAuthentication first send this.
    response = _JWTOnlyView.as_view()(APIRequestFactory().get("/"))
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == 'Bearer realm="api"'


@pytest.mark.parametrize("deactivate", [False, True])
def test_jwt_failure_sends_a_bearer_invalid_token_challenge(user: User, access_token: str, deactivate: bool):
    # On default views knox is the first authenticator, whose challenge DRF would otherwise send.
    if deactivate:
        user.is_active = False
        user.save()
    token = access_token if deactivate else "not-a-jwt"
    response = APIClient().get("/ergast/f1/seasons/", HTTP_AUTHORIZATION=f"Bearer {token}")
    description = "User is inactive" if deactivate else "Token is invalid"
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == (
        f'Bearer realm="api", error="invalid_token", error_description="{description}"'
    )


class _PrivateView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response({})


def test_public_jwt_is_denied_where_anonymous_is(user: User, jwt_key: KeyPair):
    token = issue_access_token(user, tier=Tier.PUBLIC).encoded
    request = APIRequestFactory().get("/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert _PrivateView.as_view()(request).status_code == 403
    assert Client().get("/auth/", HTTP_AUTHORIZATION=f"Bearer {token}").json() == {"user": "AnonymousUser"}


@pytest.mark.parametrize("tier", [Tier.PUBLIC, Tier.GOLD])
def test_jwt_is_recorded_as_its_user_and_tier(user: User, jwt_key: KeyPair, tier: Tier):
    token = issue_access_token(user, tier=tier).encoded
    response = Client().get("/ergast/f1/seasons/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 200
    assert (response[USER_ID_HEADER], response[AUTH_METHOD_HEADER], response[TIER_HEADER]) == (
        str(user.pk),
        "jwt",
        tier.value,
    )


def test_public_jwt_for_inactive_user_is_rejected(user: User, jwt_key: KeyPair):
    token = issue_access_token(user, tier=Tier.PUBLIC).encoded
    user.is_active = False
    user.save()
    response = APIClient().get("/ergast/f1/seasons/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert (response.status_code, response.json()["code"]) == (401, "user_inactive")


@pytest.mark.parametrize(("scheme", "expected_status"), [("Bearer", 401), ("Token", 400)])
def test_data_import_accepts_knox_tokens_but_not_jwts(user: User, jwt_key: KeyPair, scheme: str, expected_status: int):
    user.user_permissions.add(Permission.objects.get(codename="can_dry_run_import_f1_data"))
    token = issue_access_token(user).encoded if scheme == "Bearer" else AuthToken.objects.create(user=user)[1]
    response = APIClient().put("/data/import/", {"dry_run": "x"}, format="json", HTTP_AUTHORIZATION=f"{scheme} {token}")
    assert response.status_code == expected_status


def test_authentication_module_can_be_imported_first():
    # DRF's APIView loads DEFAULT_AUTHENTICATION_CLASSES, i.e. this module, so this module must not import DRF's views.
    code = "import django; django.setup(); import jolpica_api.authentication.authentication"
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "tests.settings"}
    subprocess.run([sys.executable, "-c", code], check=True, env=env, capture_output=True)
