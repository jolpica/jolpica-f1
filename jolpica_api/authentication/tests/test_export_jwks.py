import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.test import Client

from .conftest import KeyPair


@pytest.mark.django_db
def test_export_jwks_matches_endpoint(tmp_path: Path, jwt_key: KeyPair):
    path = tmp_path / "jwks.json"
    call_command("export_jwks", str(path), stdout=StringIO())
    assert json.loads(path.read_text()) == Client().get("/.well-known/jwks.json").json()


def test_export_jwks_to_stdout(jwt_key: KeyPair):
    out = StringIO()
    call_command("export_jwks", "-", stdout=out)
    assert json.loads(out.getvalue())["keys"][0]["kid"] == jwt_key.kid


def test_export_jwks_refuses_empty_set(tmp_path: Path, no_jwt_key: None):
    path = tmp_path / "jwks.json"
    with pytest.raises(CommandError):
        call_command("export_jwks", str(path), stdout=StringIO())
    call_command("export_jwks", str(path), "--allow-empty", stdout=StringIO())
    assert json.loads(path.read_text()) == {"keys": []}
