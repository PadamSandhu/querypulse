# querypulse

![FastAPI](https://img.shields.io/badge/FastAPI-075985?style=for-the-badge&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-0284c7?style=for-the-badge&logo=postgresql&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-0f273c?style=for-the-badge&logo=sqlite&logoColor=white)
![React](https://img.shields.io/badge/React-14b8a6?style=for-the-badge&logo=react&logoColor=white)

A 400-line output from `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` can be quite hard to read through manually, especially if some loops have row estimates out by a factor of 100, or there are any disk-based sorts. `querypulse` provides a FastAPI API and associated React app to process these outputs (or execute `EXPLAIN QUERY PLAN` on an SQLite database), identify significant under- or over-estimates and full table scans, and recommend multi-column indices. As a bonus, it will record details about your current database schema, allowing you to compare 2 schemas and identify, for example, missing indices and reduced column widths.

![QueryPulse execution-plan inspector, regression diff, and schema drift walkthrough](./docs/demo.gif)

## Running via Docker Compose or a local venv

All components can most easily be run via Docker Compose, which will pre-populate some example data:

```bash
docker compose up --build
```

Otherwise, if running natively, you'll want to create and activate a Python venv to run the FastAPI app listening on 8000, and run Vite in the `web` directory:

<details>
<summary><code>python3 -m venv .venv</code> &amp; local Vite commands</summary>

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/seed_samples.py
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```

```bash
cd web && npm install && npm run dev
```

```bash
.venv/bin/pytest -v
cd web && npm test && npm run typecheck
```

</details>

## Plan & schema comparison

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/architecture-light.svg">
  <img alt="QueryPulse execution-plan and schema drift architecture" src="./docs/architecture-light.svg" width="100%">
</picture>

You can POST to `/api/plans/analyze` to get a canonicalized representation of a plan tree, allowing 2 plans to be compared via POST to `/api/plans/compare` to identify, for example, increased costs, worse estimates, additional full-table scans. Of course, no timing information is available for plans from `EXPLAIN QUERY PLAN`, so various stats relating to buffer usage and disk spills are only relevant to `ANALYZE, BUFFERS` plans. Various endpoints under `/api/schema/snapshots` and `POST /api/schema/diff` deal with recording and comparing schemas.
