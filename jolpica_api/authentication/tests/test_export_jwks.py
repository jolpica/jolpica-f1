import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.test import Client, override_settings

from jolpica_api.authentication.tokens import public_key_thumbprint

from .conftest import KeyPair


@pytest.mark.django_db
def test_export_jwks_matches_endpoint(tmp_path: Path, jwt_key: KeyPair):
    path = tmp_path / "proxy" / "jwks.json"
    path.parent.mkdir()

    call_command("export_jwks", str(path), stdout=StringIO())

    assert json.loads(path.read_text()) == Client().get("/.well-known/jwks.json").json()
    assert path.read_text().endswith("\n")


def test_export_jwks_with_two_keys(tmp_path: Path, key_pair: KeyPair, other_key_pair: KeyPair):
    path = tmp_path / "jwks.json"
    with override_settings(JWT_PRIVATE_KEY=key_pair.private_pem, JWT_ADDITIONAL_PUBLIC_KEYS=other_key_pair.public_pem):
        call_command("export_jwks", str(path), stdout=StringIO())
    kids = [k["kid"] for k in json.loads(path.read_text())["keys"]]
    assert kids == [public_key_thumbprint(key_pair.public_pem), public_key_thumbprint(other_key_pair.public_pem)]


def test_export_jwks_overwrites_existing_file(tmp_path: Path, jwt_key: KeyPair):
    path = tmp_path / "jwks.json"
    path.write_text('{"keys": ["stale"]}')
    call_command("export_jwks", str(path), stdout=StringIO())
    assert json.loads(path.read_text())["keys"][0]["kid"] == public_key_thumbprint(jwt_key.public_pem)
    assert list(tmp_path.iterdir()) == [path]


def test_export_jwks_to_stdout(jwt_key: KeyPair):
    out = StringIO()
    call_command("export_jwks", "-", stdout=out)
    assert json.loads(out.getvalue())["keys"][0]["kid"] == public_key_thumbprint(jwt_key.public_pem)


def test_export_jwks_refuses_empty_set(tmp_path: Path, no_jwt_key: None):
    """An empty JWKS would make the proxy reject every JWT, so it must be asked for explicitly."""
    path = tmp_path / "jwks.json"
    with pytest.raises(CommandError):
        call_command("export_jwks", str(path), stdout=StringIO())
    assert not path.exists()

    call_command("export_jwks", str(path), "--allow-empty", stdout=StringIO())
    assert json.loads(path.read_text()) == {"keys": []}
