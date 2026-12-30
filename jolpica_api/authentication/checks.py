from collections.abc import Sequence
from typing import Any

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import CheckMessage, Error
from django.core.exceptions import ImproperlyConfigured

from .tokens import published_keys


def check_jwt_keys(app_configs: Sequence[AppConfig] | None, **kwargs: Any) -> list[CheckMessage]:
    """Fail ``check`` and ``migrate`` on JWT key settings that can't be loaded, instead of the first JWT request.

    Outside production an unset signing key passes, and issuance returns 503.
    """
    try:
        published_keys()
    except ImproperlyConfigured as exc:
        return [Error(str(exc), id="authentication.E001")]
    if settings.DEPLOYMENT_ENV == "PROD" and not settings.JWT_PRIVATE_KEY:
        return [Error("JWT_PRIVATE_KEY must be set in production.", id="authentication.E002")]
    return []
