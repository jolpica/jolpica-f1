from typing import Any

from django.core.management.base import BaseCommand, CommandError

from jolpica_api.authentication.models import UserProfile, allowed_origins_errors


class Command(BaseCommand):
    help = (
        "Report UserProfile.allowed_origins values that fail validation, e.g. ones saved before the rules were "
        "tightened. The proxy compares origins exactly, so these never match a browser's Origin header. "
        "Exits non-zero if any are found; fix them in the admin."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        total = 0
        invalid = 0
        for profile in UserProfile.objects.select_related("user").order_by("pk").iterator():
            total += 1
            if errors := allowed_origins_errors(profile.allowed_origins):
                invalid += 1
                self.stdout.write(f"{profile.user} (user id {profile.user_id}): {profile.allowed_origins!r}")
                for error in errors:
                    self.stdout.write(f"  - {error}")
        if invalid:
            raise CommandError(f"{invalid} of {total} profiles have invalid allowed_origins")
        self.stdout.write(self.style.SUCCESS(f"All {total} profiles have valid allowed_origins"))
