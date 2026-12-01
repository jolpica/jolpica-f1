# Override if your uv version doesn't match pyproject.toml, e.g. make setup UV="uvx uv@<version>"
UV ?= uv
# Password for the local postgres (used by psql in scripts and test setup)
export PGPASSWORD ?= postgres

setup:
	$(UV) sync --locked
	$(UV) run prek install --hook-type pre-push # Install pre-push hooks
	@command -v psql > /dev/null 2>&1 || (sudo apt-get update && sudo apt-get install -y postgresql-client)
	$(UV) run python manage.py migrate

update:
	uv sync --upgrade

format:
	ruff format .
	ruff check --fix-only .

lint:
	ruff check . --no-fix
	ruff format . --check
	mypy --ignore-missing-imports .

test: format lint
	pytest $(PYTEST_ARGS)
	
run: format
	python manage.py runserver
	
dbml:
	python manage.py dbml \
      --add_project_name jolpica-f1 --add_project_notes "jolpica-f1 Database Structure" --disable_update_timestamp \
      --output_file jolpica/formula_one/models/models.dbml formula_one
	# Remove the time_zone_session_timezone enum as it makes the visualisation hard to read
	sed '/^enum formula_one\.time_zone_session_timezone {$$/,/^}$$/d' \
      jolpica/formula_one/models/models.dbml > jolpica/formula_one/models/models.filtered.dbml
	npx --yes @softwaretechnik/dbml-renderer -i jolpica/formula_one/models/models.filtered.dbml -o docs/database.svg
	rm jolpica/formula_one/models/models.filtered.dbml

test-fixtures:
	tests/create_data_fixtures.sh
	pytest --create-db

# Start postgres + redis in plain docker (alternative to the devcontainer)
db-up:
	scripts/local_services.sh up

db-down:
	scripts/local_services.sh down

# Download the latest delayed CSV dump and import it into the database
db-restore:
	$(UV) run python manage.py migrate
	JF1_FRESH_DUMP=1 bash scripts/restore_from_csv_dump.sh

up:
	docker compose -f .devcontainer/docker-compose.yml up db redis