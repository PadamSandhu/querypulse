# QueryPulse

SQL execution-plan visualizer, composite B-tree index advisor, and schema drift analyzer built with FastAPI and React 19.

## Features

- **Execution Plan Normalization**: Parses PostgreSQL `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` trees and runs live SQLite `EXPLAIN QUERY PLAN` against user DDL/seed SQL into a unified `PlanNode` hierarchy with exclusive/inclusive timing, buffer hits/reads, and cardinality skew (`actual_rows / max(1, plan_rows)`).
- **Hotspot Diagnostics**: Flags 10x+ cardinality estimation skew, high-row sequential scans with selective filters, external disk sorts (`Sort Method: external merge`), nested-loop row amplification, and heap-fetch heavy index scans.
- **ESR Composite B-Tree Advisor**: Extracts equality, sort/group, range, and projected columns to synthesize ranked `CREATE INDEX CONCURRENTLY ... INCLUDE (...)` DDL following the Equality-Sort-Range rule while deduplicating prefix-covered existing indexes.
- **Plan Regression Diff**: Compares baseline and candidate plans for cost delta, latency delta, shared buffer read spikes, and scan transitions such as `Index Scan -> Seq Scan`.
- **Schema Drift Analyzer**: Diffs two schema snapshots for dropped or modified indexes, narrowed/widened column types, nullability tightening, and unindexed foreign keys.

## Quickstart

### Backend (FastAPI + SQLite)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/seed_samples.py
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```

### Frontend (React 19 + Vite)

```bash
cd web
npm install --no-package-lock
npm run dev
```

### Verification

```bash
.venv/bin/pytest -v
cd web && npm test && npx tsc --noEmit
```

### Docker

```bash
docker compose up --build
```

