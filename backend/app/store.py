import sqlite3
from pathlib import Path
from typing import Optional

from backend.app.models import (
    PlanAnalysisResponse,
    PlanSummary,
    SchemaSnapshotRecord,
)


class QueryPulseStore:
    def __init__(self, db_path: str = "querypulse.db") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS plan_analyses (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    sql TEXT,
                    execution_time_ms REAL NOT NULL,
                    planning_time_ms REAL NOT NULL,
                    total_cost REAL NOT NULL,
                    total_shared_hits INTEGER NOT NULL,
                    total_shared_reads INTEGER NOT NULL,
                    diagnostic_count INTEGER NOT NULL,
                    recommendation_count INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS schema_snapshots (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_plan(self, record: PlanAnalysisResponse) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO plan_analyses (
                    id, name, engine, sql, execution_time_ms, planning_time_ms,
                    total_cost, total_shared_hits, total_shared_reads,
                    diagnostic_count, recommendation_count, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.name,
                    record.engine,
                    record.sql,
                    record.execution_time_ms,
                    record.planning_time_ms,
                    record.total_cost,
                    record.total_shared_hits,
                    record.total_shared_reads,
                    len(record.diagnostics),
                    len(record.recommendations),
                    record.model_dump_json(),
                    record.created_at,
                ),
            )

    def list_plans(self, limit: int = 50) -> list[PlanSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, name, engine, execution_time_ms, total_cost,
                       diagnostic_count, recommendation_count, created_at
                FROM plan_analyses
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            PlanSummary(
                id=row["id"],
                name=row["name"],
                engine=row["engine"],
                execution_time_ms=row["execution_time_ms"],
                total_cost=row["total_cost"],
                diagnostic_count=row["diagnostic_count"],
                recommendation_count=row["recommendation_count"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def get_plan(self, plan_id: str) -> Optional[PlanAnalysisResponse]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM plan_analyses WHERE id = ?",
                (plan_id,),
            ).fetchone()
        if not row:
            return None
        return PlanAnalysisResponse.model_validate_json(row["payload_json"])

    def save_schema_snapshot(self, record: SchemaSnapshotRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO schema_snapshots (id, label, engine, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.label,
                    record.engine,
                    record.model_dump_json(),
                    record.created_at,
                ),
            )

    def list_schema_snapshots(self, limit: int = 50) -> list[SchemaSnapshotRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM schema_snapshots ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [SchemaSnapshotRecord.model_validate_json(row["payload_json"]) for row in rows]

    def get_schema_snapshot(self, snapshot_id: str) -> Optional[SchemaSnapshotRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM schema_snapshots WHERE id = ?",
                (snapshot_id,),
            ).fetchone()
        if not row:
            return None
        return SchemaSnapshotRecord.model_validate_json(row["payload_json"])
