from django.apps import AppConfig


class ApiAuthConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "jolpica_api.authentication"

    def ready(self) -> None:
        from django.core import checks

        from .checks import check_jwt_keys

        checks.register(check_jwt_keys)
