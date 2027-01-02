from __future__ import annotations

import datetime

from pydantic import BaseModel, ConfigDict


class AccessTokenResponse(BaseModel):
    """A newly issued JWT access token."""

    model_config = ConfigDict(extra="forbid")

    access: str
    expires_at: datetime.datetime
