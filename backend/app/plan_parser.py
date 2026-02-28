import json
import re
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Optional

from backend.app.models import PlanNode


@dataclass
class ParsedPlanEnvelope:
    root: PlanNode
    execution_time_ms: float
    planning_time_ms: float
    total_cost: float
    total_shared_hits: int
    total_shared_reads: int


def _unwrap_postgres_payload(raw_payload: Any) -> dict[str, Any]:
    data = raw_payload
    if isinstance(data, str):
        stripped = data.strip()
        if not stripped:
            raise ValueError("Empty PostgreSQL EXPLAIN JSON payload")
        data = json.loads(stripped)
    if isinstance(data, list):
        if not data:
            raise ValueError("Empty PostgreSQL EXPLAIN JSON array")
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError("PostgreSQL EXPLAIN payload must be a JSON object or array")
    if "Plan" in data and isinstance(data["Plan"], dict):
        return data
    if "Node Type" in data:
        return {"Plan": data}
    raise ValueError("Missing 'Plan' or 'Node Type' key in PostgreSQL EXPLAIN JSON")


def _normalize_sort_key(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str) and value.strip():
        return [part.strip() for part in value.split(",") if part.strip()]
    return []


def _normalize_output(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    return []


def parse_postgres_plan(raw_payload: Any) -> ParsedPlanEnvelope:
    envelope = _unwrap_postgres_payload(raw_payload)
    raw_root = envelope["Plan"]
    node = PlanNode(
        node_id="n1",
        node_type=str(raw_root.get("Node Type", "Unknown")),
        relation=raw_root.get("Relation Name"),
        total_cost=round(float(raw_root.get("Total Cost", 0.0) or 0.0), 2),
        plan_rows=int(raw_root.get("Plan Rows", 0) or 0),
        actual_rows=int(raw_root.get("Actual Rows", 0) or 0),
    )
    return ParsedPlanEnvelope(
        root=node,
        execution_time_ms=round(float(envelope.get("Execution Time", 0.0) or 0.0), 3),
        planning_time_ms=round(float(envelope.get("Planning Time", 0.0) or 0.0), 3),
        total_cost=node.total_cost,
        total_shared_hits=0,
        total_shared_reads=0,
    )
