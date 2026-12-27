import json
import os
import tempfile
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from jolpica_api.authentication.tokens import jwks, token_headers


class Command(BaseCommand):
    help = (
        "Write the JWKS served at /.well-known/jwks.json to a file, e.g. the proxy's proxy/jwks/jwks.json. "
        "Publish a new key this way at least 15 minutes before signing with it (see docs/jwt.md). "
        "With --caddy-headers, write the proxy's JWT_TOKEN_HEADERS value instead."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("path", help="File to write, or - for stdout")
        parser.add_argument(
            "--allow-empty",
            action="store_true",
            help="Write the file even when no keys are configured (the proxy then rejects every JWT)",
        )
        parser.add_argument(
            "--caddy-headers",
            action="store_true",
            help=(
                "Write the |-joined base64url JOSE header segment of each published key, in JWKS order, for the "
                "proxy's JWT_TOKEN_HEADERS. The proxy rejects Bearer tokens with any other header before caddy-jwt."
            ),
        )

    def handle(self, *args: Any, **options: Any) -> None:
        key_set = jwks()
        if not key_set.keys and not options["allow_empty"]:
            raise CommandError(
                "No JWT keys are configured (JWT_PRIVATE_KEY / JWT_ADDITIONAL_PUBLIC_KEYS). "
                "Pass --allow-empty to write an empty key set anyway."
            )
        if options["caddy_headers"]:
            content = "|".join(token_headers()) + "\n"
            what = "token header(s)"
        else:
            content = json.dumps(key_set.model_dump(mode="json"), indent=2) + "\n"
            what = "key(s)"

        if options["path"] == "-":
            self.stdout.write(content, ending="")
            return

        path = Path(options["path"])
        # Write then rename so a proxy reading the file never sees it half-written
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as tmp:
                tmp.write(content)
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        kids = ", ".join(key.kid for key in key_set.keys) or "none"
        self.stdout.write(f"Wrote {len(key_set.keys)} {what} to {path} (kid: {kids})")
