from django.apps import AppConfig
from django.core import checks


class ApiAuthConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "jolpica_api.authentication"

    def ready(self) -> None:
        # models can't be imported at file init
        from .checks import check_jwt_keys

        checks.register(check_jwt_keys)
