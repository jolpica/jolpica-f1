from __future__ import annotations

import re
from typing import TYPE_CHECKING

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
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
    # Token-only, never a profile's tier: for tokens embedded where anyone can copy them (an app or a page with
    # no backend), so they get anonymous rate limits and access.
    PUBLIC = "public", "Public"


# Issuing a JWT for another user is a separate permission from adding knox tokens.
GENERATE_JWT_CODENAME = "generate_jwt"
GENERATE_JWT_PERMISSION = f"authentication.{GENERATE_JWT_CODENAME}"

PROFILE_TIERS = [(tier.value, tier.label) for tier in Tier if tier is not Tier.PUBLIC]


def validate_origin(origin: str) -> None:
    if not ORIGIN_RE.fullmatch(origin):
        raise ValidationError(f"{origin!r} is not a valid origin: use lowercase http(s)://host[:port].")
    if any(origin.startswith(scheme) and origin.endswith(port) for scheme, port in DEFAULT_PORT_SUFFIXES.items()):
        raise ValidationError(f"{origin!r} must not include the default port.")


def validate_unique_origins(origins: list[str]) -> None:
    if len(set(origins)) != len(origins):
        raise ValidationError("Origins must not repeat.")


class UserProfile(models.Model):
    """API settings for a user that are carried in their JWTs.

    They are copied into each JWT when it is issued, so changes only apply to tokens issued afterwards.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_profile")
    tier = models.CharField(max_length=16, choices=PROFILE_TIERS, default=Tier.FREE)
    allowed_origins = ArrayField(
        models.CharField(max_length=255, validators=[validate_origin]),
        default=list,
        blank=True,
        validators=[validate_unique_origins],
        help_text="Comma-separated browser origins allowed to use this user's JWTs, e.g. https://example.com. "
        "Empty = any.",
    )

    class Meta:
        permissions = [(GENERATE_JWT_CODENAME, "Can generate a JWT for any user in the admin")]

    def __str__(self) -> str:
        return f"{self.user} ({self.tier})"


def get_profile(user: AbstractBaseUser) -> UserProfile:
    """Return the user's profile, creating a free-tier one if they don't have one yet."""
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile
