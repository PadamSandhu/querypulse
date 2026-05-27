export type EngineType = "postgres" | "sqlite";
export type Severity = "critical" | "warning" | "info";

export interface PlanNode {
  node_id: string;
  node_type: string;
  relation?: string | null;
  alias?: string | null;
  index_name?: string | null;
  startup_cost: number;
  total_cost: number;
  exclusive_cost: number;
  plan_rows: number;
  actual_rows: number;
  actual_loops: number;
  actual_total_time_ms: number;
  exclusive_time_ms: number;
  row_skew: number;
  shared_hit_blocks: number;
  shared_read_blocks: number;
  shared_dirtied_blocks: number;
  temp_read_blocks: number;
  temp_written_blocks: number;
  heap_fetches: number;
  rows_removed_by_filter: number;
  filter_expr?: string | null;
  index_cond?: string | null;
  hash_cond?: string | null;
  join_type?: string | null;
  sort_key: string[];
  sort_method?: string | null;
  sort_space_type?: string | null;
  sort_space_used_kb: number;
  output_columns: string[];
  detail?: string | null;
  children: PlanNode[];
}

export interface DiagnosticFinding {
  rule_id: string;
  severity: Severity;
  node_id: string;
  node_type: string;
  relation?: string | null;
  title: string;
  summary: string;
  metric_label: string;
  metric_value: string;
}

export interface IndexRecommendation {
  id: string;
  table: string;
  equality_columns: string[];
  sort_columns: string[];
  range_columns: string[];
  include_columns: string[];
  key_columns: string[];
  ddl: string;
  rationale: string;
  estimated_impact: string;
  score: number;
  covered_by_existing: boolean;
  covering_index_name?: string | null;
}

export interface ExistingIndexDef {
  name: string;
  table: string;
  columns: string[];
  include_columns: string[];
  unique?: boolean;
  predicate?: string | null;
}

export interface PlanAnalysisResponse {
  id: string;
  name: string;
  engine: EngineType;
  sql?: string | null;
  execution_time_ms: number;
  planning_time_ms: number;
  total_cost: number;
  total_shared_hits: number;
  total_shared_reads: number;
  root: PlanNode;
  diagnostics: DiagnosticFinding[];
  recommendations: IndexRecommendation[];
  created_at: string;
}

export interface PlanSummary {
  id: string;
  name: string;
  engine: EngineType;
  execution_time_ms: number;
  total_cost: number;
  diagnostic_count: number;
  recommendation_count: number;
  created_at: string;
}

export interface ScanTransition {
  relation: string;
  baseline_node_type: string;
  candidate_node_type: string;
  regression: boolean;
  cost_delta: number;
  time_delta_ms: number;
}

export interface PlanRegressionReport {
  baseline_id?: string | null;
  candidate_id?: string | null;
  baseline_cost: number;
  candidate_cost: number;
  cost_delta: number;
  cost_delta_pct: number;
  baseline_time_ms: number;
  candidate_time_ms: number;
  time_delta_ms: number;
  baseline_reads: number;
  candidate_reads: number;
  buffer_reads_delta: number;
  scan_transitions: ScanTransition[];
  regressions: string[];
  improvements: string[];
}

export interface ColumnDef {
  name: string;
  data_type: string;
  nullable: boolean;
  default?: string | null;
  references_table?: string | null;
  references_column?: string | null;
}

export interface TableSchema {
  name: string;
  columns: ColumnDef[];
  indexes: ExistingIndexDef[];
}

export interface SchemaSnapshotInput {
  label: string;
  engine: EngineType;
  tables: TableSchema[];
}

export interface SchemaSnapshotRecord extends SchemaSnapshotInput {
  id: string;
  created_at: string;
}

export interface SchemaDriftItem {
  category: string;
  severity: Severity;
  table: string;
  object_name: string;
  before_value?: string | null;
  after_value?: string | null;
  detail: string;
}

export interface SchemaDiffReport {
  baseline_label: string;
  candidate_label: string;
  breaking_count: number;
  warning_count: number;
  info_count: number;
  items: SchemaDriftItem[];
}
