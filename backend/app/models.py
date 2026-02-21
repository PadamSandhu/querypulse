from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

EngineType = Literal["postgres", "sqlite"]
Severity = Literal["critical", "warning", "info"]


class PlanNode(BaseModel):
    node_id: str
    node_type: str
    relation: Optional[str] = None
    alias: Optional[str] = None
    index_name: Optional[str] = None
    startup_cost: float = 0.0
    total_cost: float = 0.0
    exclusive_cost: float = 0.0
    plan_rows: int = 0
    actual_rows: int = 0
    actual_loops: int = 1
    actual_total_time_ms: float = 0.0
    exclusive_time_ms: float = 0.0
    row_skew: float = 1.0
    shared_hit_blocks: int = 0
    shared_read_blocks: int = 0
    shared_dirtied_blocks: int = 0
    temp_read_blocks: int = 0
    temp_written_blocks: int = 0
    heap_fetches: int = 0
    rows_removed_by_filter: int = 0
    filter_expr: Optional[str] = None
    index_cond: Optional[str] = None
    hash_cond: Optional[str] = None
    join_type: Optional[str] = None
    sort_key: list[str] = Field(default_factory=list)
    sort_method: Optional[str] = None
    sort_space_type: Optional[str] = None
    sort_space_used_kb: int = 0
    output_columns: list[str] = Field(default_factory=list)
    detail: Optional[str] = None
    children: list["PlanNode"] = Field(default_factory=list)


PlanNode.model_rebuild()


class DiagnosticFinding(BaseModel):
    rule_id: str
    severity: Severity
    node_id: str
    node_type: str
    relation: Optional[str] = None
    title: str
    summary: str
    metric_label: str
    metric_value: str


class ExistingIndexDef(BaseModel):
    name: str
    table: str
    columns: list[str]
    include_columns: list[str] = Field(default_factory=list)
    unique: bool = False
    predicate: Optional[str] = None


class IndexRecommendation(BaseModel):
    id: str
    table: str
    equality_columns: list[str]
    sort_columns: list[str]
    range_columns: list[str]
    include_columns: list[str]
    key_columns: list[str]
    ddl: str
    rationale: str
    estimated_impact: str
    score: int
    covered_by_existing: bool = False
    covering_index_name: Optional[str] = None


class ColumnDef(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    default: Optional[str] = None
    references_table: Optional[str] = None
    references_column: Optional[str] = None


class TableSchema(BaseModel):
    name: str
    columns: list[ColumnDef]
    indexes: list[ExistingIndexDef] = Field(default_factory=list)


class SchemaSnapshotInput(BaseModel):
    label: str
    engine: EngineType = "postgres"
    tables: list[TableSchema]


class SchemaSnapshotRecord(BaseModel):
    id: str
    label: str
    engine: EngineType
    tables: list[TableSchema]
    created_at: str


class AnalyzePlanRequest(BaseModel):
    name: str
    engine: EngineType = "postgres"
    sql: Optional[str] = None
    plan_json: Optional[Any] = None
    sqlite_ddl: Optional[str] = None
    sqlite_seed_sql: Optional[str] = None
    existing_indexes: list[ExistingIndexDef] = Field(default_factory=list)


class PlanAnalysisResponse(BaseModel):
    id: str
    name: str
    engine: EngineType
    sql: Optional[str] = None
    execution_time_ms: float
    planning_time_ms: float
    total_cost: float
    total_shared_hits: int
    total_shared_reads: int
    root: PlanNode
    diagnostics: list[DiagnosticFinding]
    recommendations: list[IndexRecommendation]
    created_at: str


class PlanSummary(BaseModel):
    id: str
    name: str
    engine: EngineType
    execution_time_ms: float
    total_cost: float
    diagnostic_count: int
    recommendation_count: int
    created_at: str


class PlanCompareRequest(BaseModel):
    baseline_plan_id: Optional[str] = None
    candidate_plan_id: Optional[str] = None
    baseline_plan_json: Optional[Any] = None
    candidate_plan_json: Optional[Any] = None
    baseline_sql: Optional[str] = None
    candidate_sql: Optional[str] = None
    engine: EngineType = "postgres"


class ScanTransition(BaseModel):
    relation: str
    baseline_node_type: str
    candidate_node_type: str
    regression: bool
    cost_delta: float
    time_delta_ms: float


class PlanRegressionReport(BaseModel):
    baseline_id: Optional[str] = None
    candidate_id: Optional[str] = None
    baseline_cost: float
    candidate_cost: float
    cost_delta: float
    cost_delta_pct: float
    baseline_time_ms: float
    candidate_time_ms: float
    time_delta_ms: float
    baseline_reads: int
    candidate_reads: int
    buffer_reads_delta: int
    scan_transitions: list[ScanTransition]
    regressions: list[str]
    improvements: list[str]


class SchemaDriftItem(BaseModel):
    category: Literal[
        "index_dropped",
        "index_modified",
        "index_added",
        "column_narrowed",
        "column_widened",
        "nullable_changed",
        "missing_fk_index",
        "table_added",
        "table_dropped",
        "column_added",
        "column_dropped",
    ]
    severity: Severity
    table: str
    object_name: str
    before_value: Optional[str] = None
    after_value: Optional[str] = None
    detail: str


class SchemaDiffRequest(BaseModel):
    baseline_snapshot_id: Optional[str] = None
    candidate_snapshot_id: Optional[str] = None
    baseline_snapshot: Optional[SchemaSnapshotInput] = None
    candidate_snapshot: Optional[SchemaSnapshotInput] = None


class SchemaDiffReport(BaseModel):
    baseline_label: str
    candidate_label: str
    breaking_count: int
    warning_count: int
    info_count: int
    items: list[SchemaDriftItem]
