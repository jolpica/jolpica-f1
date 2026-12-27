"""Caddy only lets a Bearer token reach caddy-jwt when its JOSE header segment is one ``export_jwks --caddy-headers``
printed (JWT_TOKEN_HEADERS in jolpica-f1-deploy). If a PyJWT or simplejwt upgrade changes how the header is encoded
(key order, spacing, extra fields), these tests fail instead of Caddy rejecting every newly issued token."""

from collections.abc import Iterator
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, override_settings
from knox.models import AuthToken

from .conftest import KeyPair


@pytest.fixture
def two_published_keys(key_pair: KeyPair, other_key_pair: KeyPair) -> Iterator[KeyPair]:
    """The signing key plus an additional published key, as during a rotation."""
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=other_key_pair.public_pem):
        yield key_pair


def _caddy_headers() -> list[str]:
    out = StringIO()
    call_command("export_jwks", "-", "--caddy-headers", stdout=out)
    return out.getvalue().removesuffix("\n").split("|")


def _header_segment(token: str) -> str:
    return token.split(".")[0]


@pytest.mark.django_db
def test_exchanged_token_header_is_exported(two_published_keys: KeyPair):
    user = User.objects.create_user(username="contract_exchange")
    _, knox_token = AuthToken.objects.create(user=user)

    access = Client().post("/auth/jwt/", HTTP_AUTHORIZATION=f"Token {knox_token}").json()["access"]

    headers = _caddy_headers()
    assert len(headers) == 2
    assert _header_segment(access) == headers[0]


@pytest.mark.django_db
def test_admin_token_header_is_exported(two_published_keys: KeyPair):
    admin = User.objects.create_superuser(username="contract_admin", password="pw")
    client = Client()
    client.force_login(admin)

    response = client.post("/admin/knox/authtoken/generate-jwt/", {"user": admin.pk, "expires_in_days": 30})

    headers = _caddy_headers()
    assert len(headers) == 2
    assert _header_segment(response.context["token"]) == headers[0]
