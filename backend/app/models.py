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


