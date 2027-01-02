from collections.abc import Sequence
from typing import Any

from django.apps import AppConfig
from django.conf import settings
from django.core import checks
from django.core.exceptions import ImproperlyConfigured


def check_jwt_keys(app_configs: Sequence[AppConfig] | None, **kwargs: Any) -> list[checks.CheckMessage]:
    """Fail ``check`` and ``migrate`` on JWT key settings that can't be loaded, instead of the first JWT request."""
    # tokens imports the models, which can't be imported while the app registry loads this module.
    from .tokens import published_keys

    try:
        published_keys()
    except ImproperlyConfigured as exc:
        return [checks.Error(str(exc), id="authentication.E001")]
    if settings.DEPLOYMENT_ENV == "PROD" and not settings.JWT_PRIVATE_KEY:
        return [checks.Error("JWT_PRIVATE_KEY must be set in production.", id="authentication.E002")]
    return []


class ApiAuthConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "jolpica_api.authentication"

    def ready(self) -> None:
        checks.register(check_jwt_keys)
