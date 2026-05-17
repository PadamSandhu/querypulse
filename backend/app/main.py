import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.app.diagnostics import analyze_diagnostics
from backend.app.index_advisor import recommend_indexes
from backend.app.models import (
    AnalyzePlanRequest,
    PlanAnalysisResponse,
    PlanCompareRequest,
    PlanRegressionReport,
    PlanSummary,
    SchemaDiffReport,
    SchemaDiffRequest,
    SchemaSnapshotInput,
    SchemaSnapshotRecord,
)
from backend.app.plan_diff import compare_plans
from backend.app.plan_parser import ParsedPlanEnvelope, parse_postgres_plan, parse_sqlite_plan
from backend.app.schema_drift import diff_schemas
from backend.app.store import QueryPulseStore


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def create_app(db_path: Optional[str] = None) -> FastAPI:
    resolved_db = db_path or os.environ.get("QUERYPULSE_DB_PATH", "querypulse.db")
    store = QueryPulseStore(resolved_db)

    application = FastAPI(title="QueryPulse", version="0.1.0")
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.state.store = store

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "querypulse"}

    @application.post("/api/plans/analyze", response_model=PlanAnalysisResponse)
    def analyze_plan(payload: AnalyzePlanRequest) -> PlanAnalysisResponse:
        try:
            if payload.engine == "postgres":
                if payload.plan_json is None:
                    raise ValueError("plan_json is required when engine is 'postgres'")
                parsed = parse_postgres_plan(payload.plan_json)
            else:
                if not payload.sql:
                    raise ValueError("sql is required when engine is 'sqlite'")
                parsed = parse_sqlite_plan(
                    sql=payload.sql,
                    sqlite_ddl=payload.sqlite_ddl,
                    sqlite_seed_sql=payload.sqlite_seed_sql,
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        diagnostics = analyze_diagnostics(parsed.root, engine=payload.engine, sql=payload.sql)
        recommendations = recommend_indexes(
            parsed.root,
            sql=payload.sql,
            existing_indexes=payload.existing_indexes,
        )
        record = PlanAnalysisResponse(
            id=f"plan_{uuid.uuid4().hex[:10]}",
            name=payload.name.strip() or "Untitled Query Plan",
            engine=payload.engine,
            sql=payload.sql,
            execution_time_ms=parsed.execution_time_ms,
            planning_time_ms=parsed.planning_time_ms,
            total_cost=parsed.total_cost,
            total_shared_hits=parsed.total_shared_hits,
            total_shared_reads=parsed.total_shared_reads,
            root=parsed.root,
            diagnostics=diagnostics,
            recommendations=recommendations,
            created_at=_utc_now_iso(),
        )
        store.save_plan(record)
        return record

    @application.get("/api/plans", response_model=list[PlanSummary])
    def list_plans() -> list[PlanSummary]:
        return store.list_plans()

    @application.get("/api/plans/{plan_id}", response_model=PlanAnalysisResponse)
    def get_plan(plan_id: str) -> PlanAnalysisResponse:
        record = store.get_plan(plan_id)
        if not record:
            raise HTTPException(status_code=404, detail=f"Plan '{plan_id}' not found")
        return record

    return application


app = create_app()
