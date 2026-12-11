from __future__ import annotations

from django.contrib.auth.models import User
from django.db import models


class DataImportLog(models.Model):
    id = models.BigAutoField(primary_key=True)
    description = models.CharField(max_length=255)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    dry_run = models.BooleanField(default=True)
    is_success = models.BooleanField(default=False)
    completed_at = models.DateTimeField(auto_now_add=True)
    total_records = models.PositiveIntegerField(null=True, blank=True)
    import_result = models.JSONField(null=True, blank=True)
    error_type = models.CharField(max_length=255, null=True, blank=True)
    errors = models.JSONField(null=True, blank=True)
    api_version = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        permissions = [
            ("can_import_f1_data", "Can import Formula 1 data"),
            ("can_dry_run_import_f1_data", "Can dry run import Formula 1 data"),
        ]
