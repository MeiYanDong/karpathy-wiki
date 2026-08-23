.PHONY: format lint type test skills shell secret-scan check

format:
	ruff format .
	ruff check --fix .

lint:
	ruff format --check .
	ruff check .

type:
	mypy

test:
	pytest

skills:
	python3 scripts/validate_skills.py . skills/personal-memory

shell:
	zsh -n runtime/run_memory_maintenance.sh

secret-scan:
	python3 runtime/secret_scan.py .

check: lint type test skills shell secret-scan
