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

    @application.post("/api/plans/compare", response_model=PlanRegressionReport)
    def compare_plan_endpoint(payload: PlanCompareRequest) -> PlanRegressionReport:
        base_env: Optional[ParsedPlanEnvelope] = None
        cand_env: Optional[ParsedPlanEnvelope] = None
        base_id = payload.baseline_plan_id
        cand_id = payload.candidate_plan_id

        if payload.baseline_plan_id:
            saved = store.get_plan(payload.baseline_plan_id)
            if not saved:
                raise HTTPException(status_code=404, detail=f"Baseline plan '{payload.baseline_plan_id}' not found")
            base_env = ParsedPlanEnvelope(
                root=saved.root,
                execution_time_ms=saved.execution_time_ms,
                planning_time_ms=saved.planning_time_ms,
                total_cost=saved.total_cost,
                total_shared_hits=saved.total_shared_hits,
                total_shared_reads=saved.total_shared_reads,
            )
        elif payload.baseline_plan_json is not None:
            try:
                base_env = parse_postgres_plan(payload.baseline_plan_json)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid baseline plan: {exc}") from exc
        else:
            raise HTTPException(status_code=400, detail="Provide baseline_plan_id or baseline_plan_json")

        if payload.candidate_plan_id:
            saved = store.get_plan(payload.candidate_plan_id)
            if not saved:
                raise HTTPException(status_code=404, detail=f"Candidate plan '{payload.candidate_plan_id}' not found")
            cand_env = ParsedPlanEnvelope(
                root=saved.root,
                execution_time_ms=saved.execution_time_ms,
                planning_time_ms=saved.planning_time_ms,
                total_cost=saved.total_cost,
                total_shared_hits=saved.total_shared_hits,
                total_shared_reads=saved.total_shared_reads,
            )
        elif payload.candidate_plan_json is not None:
            try:
                cand_env = parse_postgres_plan(payload.candidate_plan_json)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid candidate plan: {exc}") from exc
        else:
            raise HTTPException(status_code=400, detail="Provide candidate_plan_id or candidate_plan_json")

        return compare_plans(
            baseline_root=base_env.root,
            candidate_root=cand_env.root,
            baseline_time_ms=base_env.execution_time_ms,
            candidate_time_ms=cand_env.execution_time_ms,
            baseline_reads=base_env.total_shared_reads,
            candidate_reads=cand_env.total_shared_reads,
            baseline_id=base_id,
            candidate_id=cand_id,
        )

    @application.post("/api/schema/snapshots", response_model=SchemaSnapshotRecord)
    def create_schema_snapshot(payload: SchemaSnapshotInput) -> SchemaSnapshotRecord:
        record = SchemaSnapshotRecord(
            id=f"snap_{uuid.uuid4().hex[:10]}",
            label=payload.label,
            engine=payload.engine,
            tables=payload.tables,
            created_at=_utc_now_iso(),
        )
        store.save_schema_snapshot(record)
        return record

    @application.get("/api/schema/snapshots", response_model=list[SchemaSnapshotRecord])
    def list_schema_snapshots() -> list[SchemaSnapshotRecord]:
        return store.list_schema_snapshots()

    @application.post("/api/schema/diff", response_model=SchemaDiffReport)
    def diff_schema_endpoint(payload: SchemaDiffRequest) -> SchemaDiffReport:
        baseline: Optional[SchemaSnapshotInput] = payload.baseline_snapshot
        candidate: Optional[SchemaSnapshotInput] = payload.candidate_snapshot

        if payload.baseline_snapshot_id:
            snap = store.get_schema_snapshot(payload.baseline_snapshot_id)
            if not snap:
                raise HTTPException(status_code=404, detail=f"Baseline snapshot '{payload.baseline_snapshot_id}' not found")
            baseline = SchemaSnapshotInput(label=snap.label, engine=snap.engine, tables=snap.tables)

        if payload.candidate_snapshot_id:
            snap = store.get_schema_snapshot(payload.candidate_snapshot_id)
            if not snap:
                raise HTTPException(status_code=404, detail=f"Candidate snapshot '{payload.candidate_snapshot_id}' not found")
            candidate = SchemaSnapshotInput(label=snap.label, engine=snap.engine, tables=snap.tables)

        if not baseline or not candidate:
            raise HTTPException(status_code=400, detail="Provide both baseline and candidate snapshots or IDs")

        return diff_schemas(baseline, candidate)

    dist_dir = Path(__file__).resolve().parents[2] / "web" / "dist"
    if dist_dir.is_dir():
        application.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="static")

    return application


app = create_app()
