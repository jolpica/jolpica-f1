setup:
	uv sync --locked
	uv run prek install --hook-type pre-push # Install pre-push hooks
	@command -v psql > /dev/null 2>&1 || (sudo apt-get update && sudo apt-get install -y postgresql-client)
	uv run python manage.py migrate

update:
	uv sync --upgrade

format:
	ruff format .
	ruff check --fix-only .

lint:
	ruff check . --no-fix
	ruff format . --check
	ty check --error-on-warning --exclude-scripts
	# PEP 723 scripts are type-checked against their own inline-dependency environments
	for script in $$(grep -l '^# /// script' scripts/*.py); do \
		$${UV:-uv} sync --quiet --script $$script && \
		ty check --error-on-warning --python "$$($${UV:-uv} python find --script $$script)" $$script || exit 1; \
	done

test: format lint
	pytest
	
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

up:
	docker compose -f .devcontainer/docker-compose.yml up db redis