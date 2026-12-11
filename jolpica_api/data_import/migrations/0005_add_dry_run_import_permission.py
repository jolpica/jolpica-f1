from django.db import migrations

UPLOAD_GROUP_NAME = "Upload F1 Data"
DRY_RUN_GROUP_NAME = "Dry Run Upload F1 Data"
DRY_RUN_CODENAME = "can_dry_run_import_f1_data"
DRY_RUN_NAME = "Can dry run import Formula 1 data"


def add_dry_run_permission_to_groups(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    Group = apps.get_model("auth", "Group")

    # Permissions are normally created by the post_migrate signal, which runs after
    # all migrations, so create it here to be able to assign it to groups.
    content_type, _ = ContentType.objects.get_or_create(app_label="data_import", model="dataimportlog")
    permission, _ = Permission.objects.get_or_create(
        content_type=content_type, codename=DRY_RUN_CODENAME, defaults={"name": DRY_RUN_NAME}
    )

    # Existing uploaders keep the ability to dry run
    upload_group = Group.objects.filter(name=UPLOAD_GROUP_NAME).first()
    if upload_group is not None:
        upload_group.permissions.add(permission)

    dry_run_group, _ = Group.objects.get_or_create(name=DRY_RUN_GROUP_NAME)
    dry_run_group.permissions.add(permission)


def remove_dry_run_permission_from_groups(apps, schema_editor):
    Permission = apps.get_model("auth", "Permission")
    Group = apps.get_model("auth", "Group")

    Group.objects.filter(name=DRY_RUN_GROUP_NAME).delete()
    permission = Permission.objects.filter(
        content_type__app_label="data_import", codename=DRY_RUN_CODENAME
    ).first()
    if permission is not None:
        for group in Group.objects.filter(name=UPLOAD_GROUP_NAME):
            group.permissions.remove(permission)


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("data_import", "0004_alter_dataimportlog_options"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="dataimportlog",
            options={
                "permissions": [
                    ("can_import_f1_data", "Can import Formula 1 data"),
                    ("can_dry_run_import_f1_data", "Can dry run import Formula 1 data"),
                ]
            },
        ),
        migrations.RunPython(add_dry_run_permission_to_groups, remove_dry_run_permission_from_groups),
    ]
