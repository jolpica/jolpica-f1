"""Application version, read from the VERSION file written at build time."""

from __future__ import annotations

from pathlib import Path


def _read_version() -> str:
    version_file = Path("VERSION")
    if version_file.exists():
        return version_file.read_text().strip()
    return "dev"


VERSION = _read_version()
