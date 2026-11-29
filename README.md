# querypulse

Takes output from Postgres EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON), or SQLite EXPLAIN QUERY PLAN, and identifies common inefficiencies. For example, large differences between estimated and actual number of rows returned, sorting on disk, or sequential table scans. Proposes one or more indexes combining equality, ordering, and range columns, and warns if any indexes have been removed or column data types changed since the last schema snapshot. Written with FastAPI and React.

## Quick Start

### Backend

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/seed_samples.py
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```

### Frontend

```bash
cd web
npm install --no-package-lock
npm run dev
```

### Docker

```bash
docker compose up --build
```

## HTTP Routes

- `GET /api/health`
- `POST /api/plans/analyze`
- `GET /api/plans` / `GET /api/plans/{plan_id}`
- `POST /api/plans/compare`
- `POST /api/schema/snapshots` / `GET /api/schema/snapshots`
- `POST /api/schema/diff`

## Tests

```bash
.venv/bin/pytest -v
cd web && npm test && npx tsc --noEmit
```

## License

MIT
