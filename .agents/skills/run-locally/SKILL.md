---
name: run-locally
description: Use when you need to run the jolpica-f1 API locally, populate the local postgres database with real F1 data, make requests against localhost:8000, or run `make test` outside the devcontainer.
---

# Running jolpica-f1 locally

Postgres + redis run via docker compose using the `db` and `redis` services from `.devcontainer/docker-compose.yml` (no devcontainer needed). Data comes from the public delayed CSV dump. Run everything from the repo root.

Requires `psql` (Postgres 17 or newer, the server version in `.devcontainer/docker-compose.yml`), `unzip` and docker compose on the host; if missing, stop and ask the user to install them.
psql version: !`psql --version 2>/dev/null || echo "psql unavailable"`

Set `JF1_FRESH_DUMP` when running `make db-restore`: `1` downloads a fresh dump, `0` reuses `jolpica-f1-csv.zip`. If unset, a non-interactive run reuses an existing file.

## One-time setup

```bash
make db-up                      # docker compose up db (postgres, :5432) + redis (:6379), waits until healthy
make setup                      # uv sync, pre-push hooks, migrate. If uv is the wrong version: make setup UV="uvx uv@<version>"
JF1_FRESH_DUMP=1 make db-restore   # download the delayed dump to jolpica-f1-csv.zip and import it (~1 min)
```

## Every time

```bash
make db-up                      # no-op if already running
source .venv/bin/activate       # make run/test call python/ruff/pytest directly
```

You may then run the development server:
```bash
make run > /tmp/jolpica-run.log 2>&1 &   # API on http://localhost:8000 (run it in the background so it doesn't block)
```

Or run the tests, formatting & linting
```bash
make test                       # format + lint + pytest; expect all tests to pass
```

## Debugging
Smoke test once the server is up:

```bash
curl -s "localhost:8000/ergast/f1/current/last/results/?limit=3"
curl -s "localhost:8000/f1/alpha/core/seasons/"
```

## Quick reference

| Situation | Do |
|---|---|
| Containers stopped (e.g. after reboot) | `make db-up` (data persists in the `jolpica-f1_postgres-data` volume) |
| Stop / wipe everything | `make db-down` / `docker compose -p jolpica-f1 -f .devcontainer/docker-compose.yml down -v` |
| `Required uv version ...` | Use `uvx uv@<version> <cmd>` (version from `required-version` in `pyproject.toml` or `.devcontainer/Dockerfile`) instead of `uv <cmd>`; don't change the global uv install, but prompt to update if outdated |
| psql prompts for a password when run manually | `export PGPASSWORD=postgres` (the restore script and test setup set it themselves) |
| Postgres container exits with "database files are incompatible with server" | Volume was created by another major version: `docker compose -p jolpica-f1 -f .devcontainer/docker-compose.yml down -v`, then redo the one-time setup |
| Tests fail with empty querysets / missing data after a failed or interrupted run | The reused test DB is stale: `make test PYTEST_ARGS=--create-db` |
| Tests error with "connection refused" on 5432 | Postgres isn't running: `make db-up` |
| Restore fails with schema mismatch / constraint violation | Dump predates a migration; see `docs/database_dumps.md` FAQ |
| Re-import without re-downloading | `JF1_FRESH_DUMP=0 make db-restore` |

## Notes

- Settings defaults already point to `postgres://postgres:postgres@localhost/jolpica` and `redis://127.0.0.1:6379/1`; no `.env` is needed.
- Port 5432/6379 must be free; a devcontainer DB already on 5432 can be used instead of `make db-up` (it has a separate data volume, so it may need its own `make db-restore`).
- `make run` runs `ruff format` first and may reformat files.
