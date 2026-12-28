from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.test import override_settings
from rest_framework_simplejwt.settings import api_settings

from jolpica_api.authentication.tokens import ALGORITHM, thumbprint


@dataclass(frozen=True)
class KeyPair:
    private_pem: str
    public_pem: str
    kid: str

    def decode(self, token: str) -> dict[str, Any]:
        """Verify ``token`` with this key and the configured audience and issuer, and return its claims."""
        return jwt.decode(
            token, self.public_pem, algorithms=[ALGORITHM], audience=api_settings.AUDIENCE, issuer=api_settings.ISSUER
        )


def _generate_key_pair() -> KeyPair:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public_pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return KeyPair(private_pem=private_pem, public_pem=public_pem, kid=thumbprint(key.public_key()))


@pytest.fixture
def user(db: None) -> User:
    return User.objects.create_user(username="jwt_user")


@pytest.fixture(scope="session")
def key_pair() -> KeyPair:
    return _generate_key_pair()


@pytest.fixture(scope="session")
def other_key_pair() -> KeyPair:
    return _generate_key_pair()


@pytest.fixture
def jwt_key(key_pair: KeyPair) -> Iterator[KeyPair]:
    """Configure a signing key with no additional public keys."""
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=""):
        yield key_pair


@pytest.fixture
def no_jwt_key() -> Iterator[None]:
    with override_settings(JWT_PRIVATE_KEY="", JWT_ADDITIONAL_PUBLIC_KEYS=""):
        yield
