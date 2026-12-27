from __future__ import annotations

import ipaddress
import re
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser

# Caddy compares each browser `Origin` header exactly (case- and port-sensitive) against the comma-split
# `origins` claim, so stored origins must be byte-for-byte what a browser sends: lowercase scheme://host[:port],
# no path, no default port. Anything else can never match and would silently 403.
# Patterns are used with fullmatch(): `$` would also accept a trailing newline.
ORIGIN_RE = re.compile(r"(?P<scheme>https?)://(?P<host>[^:/]*)(?::(?P<port>[^/]*))?")
HOST_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
PORT_RE = re.compile(r"[1-9][0-9]{0,4}")
DEFAULT_PORTS = {"http": "80", "https": "443"}
MAX_HOST_LENGTH = 253


def _host_error(host: str) -> str | None:
    if len(host) > MAX_HOST_LENGTH:
        return f"host is longer than {MAX_HOST_LENGTH} characters"
    labels = host.split(".")
    if not all(HOST_LABEL_RE.fullmatch(label) for label in labels):
        return (
            "host must be dot-separated labels of 1-63 characters from a-z, 0-9 and '-', "
            "not starting or ending with '-', with no empty labels or trailing dot"
        )
    # A numeric final label can only be an IPv4 address (TLDs are never all digits).
    if labels[-1].isdigit():
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return "host is not a valid IPv4 address"
    return None


def origin_error(origin: object) -> str | None:
    """Return why `origin` would never equal a browser's Origin header, or None if it is valid."""
    if not isinstance(origin, str):
        return "must be a string"
    if "," in origin:
        return "must not contain a comma"
    if origin != origin.lower():
        return "must be lowercase"
    match = ORIGIN_RE.fullmatch(origin)
    if not match:
        scheme, sep, rest = origin.partition("://")
        if not sep or scheme not in DEFAULT_PORTS:
            return "must start with http:// or https://"
        if "/" in rest:
            return "must not have a path or trailing slash"
        if rest.startswith("["):
            return "host must be a hostname or IPv4 address; IPv6 is not supported"
        return "host is not valid"
    scheme, host, port = match["scheme"], match["host"], match["port"]
    if host_error := _host_error(host):
        return host_error
    if port is not None:
        if not PORT_RE.fullmatch(port) or int(port) > 65535:
            return "port must be a number from 1 to 65535 without leading zeros"
        if port == DEFAULT_PORTS[scheme]:
            return f"must not include the default port :{port}; browsers omit it, so remove it"
    return None


class Tier(models.TextChoices):
    FREE = "free", "Free"
    BRONZE = "bronze", "Bronze"
    SILVER = "silver", "Silver"
    GOLD = "gold", "Gold"


def allowed_origins_errors(value: object) -> list[str]:
    """Return a message for each problem with an allowed_origins value; empty if it is valid."""
    if not isinstance(value, list):
        return ['Must be a list of origins, e.g. ["https://example.com"]']
    errors = [f"{origin!r} is not a valid origin: {reason}." for origin in value if (reason := origin_error(origin))]
    if not errors and len(set(value)) != len(value):
        errors.append("Origins must not repeat")
    return errors


def validate_allowed_origins(value: Any) -> None:
    if errors := allowed_origins_errors(value):
        raise ValidationError([ValidationError(error) for error in errors])


class UserProfile(models.Model):
    """API settings for a user that are carried in their JWTs."""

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


def get_profile(user: AbstractBaseUser) -> UserProfile:
    """Return the user's profile, creating a free-tier one if they don't have one yet."""
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile
