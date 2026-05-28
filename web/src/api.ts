import {
  EngineType,
  ExistingIndexDef,
  PlanAnalysisResponse,
  PlanRegressionReport,
  PlanSummary,
  SchemaDiffReport,
  SchemaSnapshotInput,
  SchemaSnapshotRecord,
} from "./types";

const API_BASE = "";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${url}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) {
        message = body.detail;
      }
    } catch {
      message = `Request failed (${response.status})`;
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function checkHealth(): Promise<{ status: string; service: string }> {
  return requestJson("/api/health");
}

export function analyzePlan(payload: {
  name: string;
  engine: EngineType;
  sql?: string;
  plan_json?: unknown;
  sqlite_ddl?: string;
  sqlite_seed_sql?: string;
  existing_indexes?: ExistingIndexDef[];
}): Promise<PlanAnalysisResponse> {
  return requestJson("/api/plans/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listPlans(): Promise<PlanSummary[]> {
  return requestJson("/api/plans");
}

export function getPlan(planId: string): Promise<PlanAnalysisResponse> {
  return requestJson(`/api/plans/${encodeURIComponent(planId)}`);
}

export function comparePlans(payload: {
  baseline_plan_id?: string;
  candidate_plan_id?: string;
  baseline_plan_json?: unknown;
  candidate_plan_json?: unknown;
}): Promise<PlanRegressionReport> {
  return requestJson("/api/plans/compare", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function createSchemaSnapshot(
  payload: SchemaSnapshotInput
): Promise<SchemaSnapshotRecord> {
  return requestJson("/api/schema/snapshots", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listSchemaSnapshots(): Promise<SchemaSnapshotRecord[]> {
  return requestJson("/api/schema/snapshots");
}

export function diffSchemas(payload: {
  baseline_snapshot_id?: string;
  candidate_snapshot_id?: string;
  baseline_snapshot?: SchemaSnapshotInput;
  candidate_snapshot?: SchemaSnapshotInput;
}): Promise<SchemaDiffReport> {
  return requestJson("/api/schema/diff", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
