import json
from io import StringIO
from pathlib import Path

import jwt
import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from rest_framework_simplejwt.settings import api_settings

from jolpica_api.authentication.tokens import ALGORITHM, JolpicaAccessToken, jwks

from .conftest import KeyPair


def test_export_jwks_writes_the_key_set_that_verifies_issued_tokens(tmp_path: Path, user: User, jwt_key: KeyPair):
    path = tmp_path / "jwks.json"
    call_command("export_jwks", str(path), stdout=StringIO())
    exported = json.loads(path.read_text())
    assert exported == jwks().model_dump(mode="json")

    token = str(JolpicaAccessToken.for_user(user))
    key = jwt.PyJWKSet.from_dict(exported)[jwt_key.kid]
    claims = jwt.decode(token, key, algorithms=[ALGORITHM], audience=api_settings.AUDIENCE, issuer=api_settings.ISSUER)
    assert claims["sub"] == str(user.pk)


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
