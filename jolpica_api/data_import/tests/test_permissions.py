from importlib import import_module

import pytest
from django.apps import apps as django_apps
from django.contrib.auth.models import Group, Permission, User
from rest_framework import status
from rest_framework.test import APIClient

from jolpica_api.data_import.models import DataImportLog

migration = import_module("jolpica_api.data_import.migrations.0005_add_dry_run_import_permission")

IMPORT_DATA = [
    {
        "object_type": "RoundEntry",
        "foreign_keys": {
            "year": 2023,
            "round": 18,
            "driver_reference": "max_verstappen",
            "team_reference": "red_bull",
        },
        "objects": [{"car_number": 1}],
    }
]


def make_client(*codenames: str) -> APIClient:
    user = User.objects.create_user(username="importer")
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label="data_import", codename__in=codenames))
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.parametrize(
    ["permissions", "dry_run", "expected_status"],
    [
        ((), True, status.HTTP_403_FORBIDDEN),
        ((), False, status.HTTP_403_FORBIDDEN),
        (("can_import_f1_data",), True, status.HTTP_403_FORBIDDEN),
        (("can_import_f1_data",), False, status.HTTP_200_OK),
        (("can_dry_run_import_f1_data",), True, status.HTTP_200_OK),
        (("can_dry_run_import_f1_data",), False, status.HTTP_403_FORBIDDEN),
        (("can_import_f1_data", "can_dry_run_import_f1_data"), True, status.HTTP_200_OK),
        (("can_import_f1_data", "can_dry_run_import_f1_data"), False, status.HTTP_200_OK),
    ],
)
@pytest.mark.django_db
def test_import_permissions(permissions, dry_run, expected_status):
    client = make_client(*permissions)
    response = client.put("/data/import/", {"dry_run": dry_run, "data": IMPORT_DATA}, format="json")
    assert response.status_code == expected_status
    assert DataImportLog.objects.count() == (1 if expected_status == status.HTTP_200_OK else 0)


@pytest.mark.django_db
def test_dry_run_only_user_cannot_bypass_with_coerced_value():
    """pydantic coerces 0 to False, so this must be treated as a live import."""
    client = make_client("can_dry_run_import_f1_data")
    response = client.put("/data/import/", {"dry_run": 0, "data": IMPORT_DATA}, format="json")
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_dry_run_is_default_and_needs_dry_run_permission():
    client = make_client("can_import_f1_data")
    response = client.put("/data/import/", {"data": IMPORT_DATA}, format="json")
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_anonymous_user_is_rejected():
    response = APIClient().put("/data/import/", {"dry_run": True, "data": IMPORT_DATA}, format="json")
    assert response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


def group_codenames(name: str) -> set[str]:
    return set(Group.objects.get(name=name).permissions.values_list("codename", flat=True))


@pytest.mark.django_db
def test_migration_adds_dry_run_permission_to_existing_upload_group():
    Group.objects.filter(name__in=[migration.UPLOAD_GROUP_NAME, migration.DRY_RUN_GROUP_NAME]).delete()
    upload_group = Group.objects.create(name=migration.UPLOAD_GROUP_NAME)
    upload_group.permissions.add(Permission.objects.get(codename="can_import_f1_data"))

    migration.add_dry_run_permission_to_groups(django_apps, None)
    migration.add_dry_run_permission_to_groups(django_apps, None)  # idempotent

    assert group_codenames(migration.UPLOAD_GROUP_NAME) == {"can_import_f1_data", "can_dry_run_import_f1_data"}
    assert group_codenames(migration.DRY_RUN_GROUP_NAME) == {"can_dry_run_import_f1_data"}

    migration.remove_dry_run_permission_from_groups(django_apps, None)
    assert group_codenames(migration.UPLOAD_GROUP_NAME) == {"can_import_f1_data"}
    assert not Group.objects.filter(name=migration.DRY_RUN_GROUP_NAME).exists()


@pytest.mark.django_db
def test_migration_creates_dry_run_group_without_upload_group():
    Group.objects.filter(name__in=[migration.UPLOAD_GROUP_NAME, migration.DRY_RUN_GROUP_NAME]).delete()

    migration.add_dry_run_permission_to_groups(django_apps, None)

    assert not Group.objects.filter(name=migration.UPLOAD_GROUP_NAME).exists()
    assert group_codenames(migration.DRY_RUN_GROUP_NAME) == {"can_dry_run_import_f1_data"}
