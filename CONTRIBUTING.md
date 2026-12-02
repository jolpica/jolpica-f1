# Contributing
## Contributor License Agreement

By contributing to this project, you agree that your contributions will be licensed under the same license as the project, the Apache License 2.0.

Specifically:
- You grant us (and everyone else) a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable license to use, reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute your contributions and such derivative works under the terms of the Apache License 2.0.
- You represent that you have the right to grant this license for your contributions.
- You agree to share non-exclusive copyright ownership of your contributions with the project owners.
- The project owners reserve the right to change the license of the project at their discretion. Any changes will be communicated to contributors and users through the appropriate channels.

If you do not agree to these terms, please do not submit contributions to this project.

## How to contribute

### Did you find a bug?

* **Ensure the bug was not already reported** by searching on GitHub under [Issues](https://github.com/jolpica/jolpica-f1/issues).

* If you're unable to find an open issue addressing the problem, [open a new one](https://github.com/jolpica/jolpica-f1/issues/new). Be sure to include a **title and clear description**, as much relevant information as possible, the endpoint returning an unexpected result alongside the expected result.

### Did you write a patch that fixes a bug?

- Open a new GitHub pull request with the patch.

- Ensure the PR description clearly describes the problem and solution. Include the relevant issue number if applicable.

- Include a minimal test case which would fail before your bugfix, and succeeds afterwards.

- Before submitting, please read the [License](/LICENSE) and [Contributor License Agreement](#contributor-license-agreement) as by contributing and submitting a PR you agree to follow both.

### Do you intend to add a new feature or change an existing one?

- Suggest your change on GitHub under [Issues](https://github.com/jolpica/jolpica-f1/issues) before writing code, specifying what you intend to contribute.

- We will not accept changes to the ergast compatible api that add new features or break backwards compatibility. 

- Generally we will not accept additions to the database model before a source for the data has been found with an automated ingestion method developed. 

- Before submitting, please read the [License](/LICENSE) and [Contributor License Agreement](#contributor-license-agreement) as by contributing and submitting a PR you agree to follow both. 

# Developing
How to setup the project locally for development.

## Initial Setup
### Prerequisites
- [uv](https://docs.astral.sh/uv/) at the version required in `pyproject.toml` (or pass `UV="uvx uv@<version>"` to `make setup`).
- `psql` for Postgres 17 or newer (the server version in `.devcontainer/docker-compose.yml`).
- `unzip`.
- Docker with Docker Compose (or use the devcontainer, which provides postgres and redis).

### One-time setup
1. Start postgres and redis in docker (skip if using the devcontainer): `make db-up`
2. Install dependencies, pre-push hooks and create the database tables: `make setup`
3. Download the latest delayed CSV dump and import it: `make db-restore`

### Every time
- Start postgres and redis if they aren't running: `make db-up`
- Activate the virtual environment (skip if using the devcontainer): `source .venv/bin/activate`

## Running the Server
Start the API on http://localhost:8000:
```bash
make run
```
Once it is running you can access the API via browser, curl or any other tool, e.g. `http://localhost:8000/ergast/f1/`. Source code changes are picked up automatically while it is running.

## Running Tests, formatting & linting
Run the formatters, linters and tests:
```bash
make test
```

The first run takes up to 2 minutes to populate the test database; pytest reuses it on later runs, so they are much faster. After a migration change, recreate the test database with `make test PYTEST_ARGS=--create-db`.

Just run formatters:
```bash
make format
```

## Other commands
- Refresh the data with the latest delayed dump: `make db-restore` (set `JF1_FRESH_DUMP=1` to download a fresh dump or `JF1_FRESH_DUMP=0` to reuse `jolpica-f1-csv.zip` without being asked).
- Stop the containers: `make db-down`
- Delete the containers and their data: `docker compose -p jolpica-f1 -f .devcontainer/docker-compose.yml down -v`
- To use a different database, set `DATABASE_SECRET_URL` (in `.env` or the environment) and run `bash scripts/restore_from_csv_dump.sh <host> <db name> <user>` with `PGPASSWORD` set.
- If the import fails with a schema mismatch / constraint violation, see the FAQs [here](/docs/database_dumps.md).

### Docker data volumes
`make db-up` stores data in the `jolpica-f1_postgres-data` volume. The VS Code devcontainer uses a separate volume (`<folder name>_devcontainer_postgres-data`, e.g. `jolpica-f1_devcontainer_postgres-data`), so switching between the two gives you different data; run the one-time setup in each.

