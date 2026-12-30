from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from jolpica.formula_one.importer.deserialisers import DeserialisationResult
from jolpica.formula_one.importer.importer import JSONModelImporter
from jolpica_api.authentication.authentication import TokenAuthentication
from jolpica_schemas.data_import import F1Import

from .models import DataImportLog


class ImportDataRequestData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # If True, the data will be validated but not saved to the database
    dry_run: bool = True

    # If True, provisions to be compatible with legacy existing data will be used.
    # Should never be used for data from 2025 onwards.
    legacy_import: bool = False

    # Short description of what the import contains
    description: str = Field("", max_length=255)

    data: list[F1Import] = Field(min_length=1)


IMPORT_PERMISSION = "data_import.can_import_f1_data"
DRY_RUN_IMPORT_PERMISSION = "data_import.can_dry_run_import_f1_data"


def user_can_import(user, dry_run: bool) -> bool:
    """Live imports need 'can_import_f1_data'; dry runs need 'can_dry_run_import_f1_data'."""
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return user.has_perm(DRY_RUN_IMPORT_PERMISSION if dry_run else IMPORT_PERMISSION)


class CanImportDataPermission(BasePermission):
    """
    Allows PUT requests only from users with either the 'can_import_f1_data' or
    'can_dry_run_import_f1_data' permission, or site admins (is_superuser).

    Whether the specific import mode (dry run or live) is allowed is checked by the view
    once the request body has been validated.
    """

    def has_permission(self, request, view):
        if request.method == "PUT":
            return user_can_import(request.user, dry_run=True) or user_can_import(request.user, dry_run=False)
        return False


class ImportData(APIView):
    # Knox only: JWTs are disallowed here until they carry a scope that limits what each token may do, as a JWT
    # can't be revoked on its own and may be handed to browsers and apps.
    authentication_classes = [TokenAuthentication]
    permission_classes = [CanImportDataPermission]

    def put(self, request: Request) -> Response:
        if request.user.is_anonymous:
            return Response({"detail": "Authentication credentials were not provided."}, status=401)
        try:
            request_data = ImportDataRequestData.model_validate(request.data)
        except ValidationError as ex:
            errors: list = ex.errors(include_url=False)
            dry_run = request.data.get("dry_run", True)
            log_data_import_result(
                request.user,
                dry_run=dry_run if isinstance(dry_run, bool) else True,
                error_type="VALIDATION",
                errors=errors,
            )
            return Response({"errors": errors}, status=400)

        if not user_can_import(request.user, dry_run=request_data.dry_run):
            mode = "dry run" if request_data.dry_run else "live"
            self.permission_denied(request, message=f"You do not have permission to perform a {mode} data import.")

        model_importer = JSONModelImporter(legacy_import=request_data.legacy_import)
        result = model_importer.deserialise_all(request.data["data"])

        if not result.success:
            log_data_import_result(
                request.user,
                dry_run=request_data.dry_run,
                description=request_data.description,
                error_type="DESERIALISATION",
                errors=result.errors,
            )
            return Response({"errors": result.errors}, status=400)

        try:
            import_stats = save_deserialisation_result_to_db(result, request_data.dry_run)
        except Exception as ex:
            errors = [{"type": "import_error", "message": repr(ex), "notes": getattr(ex, "__notes__", None)}]
            log_data_import_result(
                request.user,
                dry_run=request_data.dry_run,
                description=request_data.description,
                error_type="IMPORT",
                errors=errors,
            )
            return Response({"errors": errors}, status=400)

        log_data_import_result(
            request.user, dry_run=request_data.dry_run, description=request_data.description, import_stats=import_stats
        )
        return Response(import_stats)


def save_deserialisation_result_to_db(result: DeserialisationResult, dry_run: bool) -> dict[str, Any]:
    with transaction.atomic():
        import_stats = JSONModelImporter.save_deserialisation_result_to_db(result)
        if dry_run:
            # Roll back the transaction on exit, but keep import_stats
            transaction.set_rollback(True)
    return import_stats


def log_data_import_result(
    user: User,
    dry_run: bool,
    description: str = "",
    import_stats: dict | None = None,
    error_type: str | None = None,
    errors: list | None = None,
):
    DataImportLog(
        is_success=False if error_type else True,
        dry_run=dry_run,
        user=user,
        description=description,
        total_records=import_stats.get("total_count") if import_stats else None,
        import_result=import_stats,
        error_type=error_type,
        errors=errors,
        api_version=settings.VERSION,
    ).save()
