from __future__ import annotations

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class JWK(BaseModel):
    """An RSA public signing key (RFC 7517)."""

    model_config = ConfigDict(extra="forbid")

    kty: Literal["RSA"] = "RSA"
    n: str
    e: str
    kid: str
    alg: Literal["RS256"] = "RS256"
    use: Literal["sig"] = "sig"


class JWKS(BaseModel):
    """A JSON Web Key Set (RFC 7517), as written by ``manage.py export_jwks``."""

    model_config = ConfigDict(extra="forbid")

    keys: list[JWK]


class AccessTokenResponse(BaseModel):
    """A newly issued JWT access token."""

    model_config = ConfigDict(extra="forbid")

    access: str
    expires_at: datetime.datetime
