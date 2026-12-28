from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import override_settings

from jolpica_api.authentication.tokens import thumbprint


@dataclass(frozen=True)
class KeyPair:
    private_pem: str
    public_pem: str

    @property
    def kid(self) -> str:
        return thumbprint(serialization.load_pem_public_key(self.public_pem.encode()))  # ty: ignore[invalid-argument-type]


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
    return KeyPair(private_pem=private_pem, public_pem=public_pem)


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
