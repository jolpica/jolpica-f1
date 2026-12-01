---
name: run-locally
description: Use when you need to run the jolpica-f1 API locally, populate the local postgres database with real F1 data, make requests against localhost:8000, or run `make test` outside the devcontainer. Also use for errors like "connection refused" on port 5432, "Required uv version", "psql: not found", or tests failing because fixture data is missing.
---

# Running jolpica-f1 locally

Postgres + redis run in plain docker (no compose / devcontainer needed). Data comes from the public delayed CSV dump. Run everything from the repo root.

Requires `psql` on the host, matching the postgres image major version in `scripts/local_services.sh`; if missing, stop and ask the user to install it.

## One-time setup

```bash
make db-up                      # start jolpica-db (postgres, :5432) + jolpica-redis (:6379)
make setup                      # uv sync, pre-push hooks, migrate. If uv is the wrong version: make setup UV="uvx uv@<version>"
make db-restore                 # download the delayed dump to jolpica-f1-csv.zip and import it (~1 min)
```

## Every time

```bash
make db-up                      # no-op if already running
source .venv/bin/activate       # make run/test call python/ruff/pytest directly
make run > /tmp/jolpica-run.log 2>&1 &   # API on http://localhost:8000 (run it in the background so it doesn't block)
make test                       # format + lint + pytest; expect all tests to pass
```

Smoke test once the server is up:

```bash
curl -s "localhost:8000/ergast/f1/current/last/results/?limit=3"
curl -s "localhost:8000/f1/alpha/core/seasons/"   # f1/alpha rejects unknown query params like ?limit= (HTTP 400)
```

## Quick reference

| Situation | Do |
|---|---|
| Containers stopped (e.g. after reboot) | `make db-up` (data persists in the `jolpica-db-data` volume) |
| Stop / wipe everything | `make db-down` / `scripts/local_services.sh destroy` |
| `Required uv version ...` | Use `uvx uv@<version> <cmd>` (version from `required-version` in `pyproject.toml` or `.devcontainer/Dockerfile`) instead of `uv <cmd>`; don't change the global uv install |
| psql prompts for a password outside make | `export PGPASSWORD=postgres` (the Makefile sets this for its targets) |
| Postgres container exits with "database files are incompatible with server" | Volume was created by another major version: `scripts/local_services.sh destroy`, then redo the one-time setup |
| Tests fail with empty querysets / missing data after a failed or interrupted run | The reused test DB is stale: `make test PYTEST_ARGS=--create-db` |
| Tests error with "connection refused" on 5432 | Postgres isn't running: `make db-up` |
| Restore fails with schema mismatch / constraint violation | Dump predates a migration; see `docs/database_dumps.md` FAQ |
| Re-import without re-downloading | `PGPASSWORD=postgres bash scripts/restore_from_csv_dump.sh` (reuses `jolpica-f1-csv.zip` when non-interactive) |

## Notes

- Settings defaults already point to `postgres://postgres:postgres@localhost/jolpica` and `redis://127.0.0.1:6379/1`; no `.env` is needed.
- Port 5432/6379 must be free; a devcontainer DB already on 5432 can be used instead of `make db-up`.
- `make run` runs `ruff format` first and may reformat files.
- Don't change the Python API to make local runs work; adjust scripts/Makefile instead.
