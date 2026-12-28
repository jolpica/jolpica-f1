import json
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from jolpica_api.authentication.tokens import jwks


class Command(BaseCommand):
    help = "Write the JWKS (the public keys that verify issued JWTs) to a file, or - for stdout."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("path", help="File to write, or - for stdout")
        parser.add_argument(
            "--allow-empty",
            action="store_true",
            help="Write the file even when no keys are configured (the proxy then rejects every JWT)",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        key_set = jwks()
        if not key_set.keys and not options["allow_empty"]:
            raise CommandError(
                "No JWT keys are configured (JWT_PRIVATE_KEY / JWT_ADDITIONAL_PUBLIC_KEYS). "
                "Pass --allow-empty to write an empty key set anyway."
            )
        content = json.dumps(key_set.model_dump(mode="json"), indent=2) + "\n"
        if options["path"] == "-":
            self.stdout.write(content, ending="")
            return
        Path(options["path"]).write_text(content)
        self.stdout.write(f"Wrote {len(key_set.keys)} key(s) to {options['path']}")
