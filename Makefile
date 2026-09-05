.PHONY: setup test dev build seed

setup:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt
	cd web && npm install --no-package-lock

test:
	.venv/bin/pytest -v
	cd web && npm test && npx tsc --noEmit

seed:
	.venv/bin/python scripts/seed_samples.py

dev:
	.venv/bin/uvicorn backend.app.main:app --reload --port 8000

build:
	cd web && npm run build
