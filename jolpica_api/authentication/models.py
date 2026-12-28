from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser

# Caddy compares the browser's Origin header to these exactly, so they must be lowercase scheme://host[:port]
# with no path and no default port (browsers omit it). Anything else can never match.
ORIGIN_RE = re.compile(r"https?://[a-z0-9.-]+(:[0-9]+)?")
DEFAULT_PORT_SUFFIXES = {"http://": ":80", "https://": ":443"}


class Tier(models.TextChoices):
    FREE = "free", "Free"
    BRONZE = "bronze", "Bronze"
    SILVER = "silver", "Silver"
    GOLD = "gold", "Gold"


def validate_allowed_origins(value: Any) -> None:
    if not isinstance(value, list):
        raise ValidationError('Must be a list of origins, e.g. ["https://example.com"]')
    for origin in value:
        if not isinstance(origin, str) or not ORIGIN_RE.fullmatch(origin):
            raise ValidationError(f"{origin!r} is not a valid origin: use lowercase http(s)://host[:port].")
        if any(origin.startswith(scheme) and origin.endswith(port) for scheme, port in DEFAULT_PORT_SUFFIXES.items()):
            raise ValidationError(f"{origin!r} must not include the default port.")
    if len(set(value)) != len(value):
        raise ValidationError("Origins must not repeat.")


class UserProfile(models.Model):
    """API settings for a user that are carried in their JWTs.

    They are copied into each JWT when it is issued, so changes only apply to tokens issued afterwards.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_profile")
    tier = models.CharField(max_length=16, choices=Tier.choices, default=Tier.FREE)
    allowed_origins = models.JSONField(
        default=list,
        blank=True,
        validators=[validate_allowed_origins],
        help_text='Browser origins allowed to use this user\'s JWTs, e.g. ["https://example.com"]. Empty = any.',
    )

    def __str__(self) -> str:
        return f"{self.user} ({self.tier})"

    def clean(self) -> None:
        # A cleared (or "null") admin field cleans to None, which the NOT NULL column would reject.
        if self.allowed_origins is None:
            self.allowed_origins = []


def get_profile(user: AbstractBaseUser) -> UserProfile:
    """Return the user's profile, creating a free-tier one if they don't have one yet."""
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile
