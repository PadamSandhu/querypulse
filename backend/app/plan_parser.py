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


def _sum_tree_buffers(node: PlanNode) -> tuple[int, int]:
    hits = node.shared_hit_blocks
    reads = node.shared_read_blocks
    for child in node.children:
        c_hits, c_reads = _sum_tree_buffers(child)
        hits += c_hits
        reads += c_reads
    return hits, reads


def parse_postgres_plan(raw_payload: Any) -> ParsedPlanEnvelope:
    envelope = _unwrap_postgres_payload(raw_payload)
    raw_root = envelope["Plan"]
    counter = [0]

    def walk(raw: dict[str, Any]) -> PlanNode:
        counter[0] += 1
        node_id = f"n{counter[0]}"
        raw_children = raw.get("Plans") or []
        children = [walk(c) for c in raw_children if isinstance(c, dict)]

        loops = max(1, int(raw.get("Actual Loops", 1) or 1))
        has_actual = "Actual Rows" in raw or "Actual Total Time" in raw
        raw_plan_rows = float(raw.get("Plan Rows", 0) or 0)
        raw_actual_rows = float(raw.get("Actual Rows", raw_plan_rows) or 0)
        skew = round(raw_actual_rows / max(1.0, raw_plan_rows), 2) if has_actual else 1.0

        actual_rows_total = int(round(raw_actual_rows * loops))
        plan_rows_total = int(round(raw_plan_rows * loops))
        total_cost = round(float(raw.get("Total Cost", 0.0) or 0.0), 2)
        startup_cost = round(float(raw.get("Startup Cost", 0.0) or 0.0), 2)

        raw_time = float(raw.get("Actual Total Time", 0.0) or 0.0)
        actual_time_ms = round(raw_time * loops, 3)

        child_cost_sum = sum(c.total_cost for c in children)
        child_time_sum = sum(c.actual_total_time_ms for c in children)

        exclusive_cost = max(0.0, round(total_cost - child_cost_sum, 2))
        exclusive_time_ms = max(0.0, round(actual_time_ms - child_time_sum, 3))

        return PlanNode(
            node_id=node_id,
            node_type=str(raw.get("Node Type", "Unknown")),
            relation=raw.get("Relation Name"),
            alias=raw.get("Alias"),
            index_name=raw.get("Index Name"),
            startup_cost=startup_cost,
            total_cost=total_cost,
            exclusive_cost=exclusive_cost,
            plan_rows=plan_rows_total,
            actual_rows=actual_rows_total,
            actual_loops=loops,
            actual_total_time_ms=actual_time_ms,
            exclusive_time_ms=exclusive_time_ms,
            row_skew=skew,
            shared_hit_blocks=int(raw.get("Shared Hit Blocks", 0) or 0),
            shared_read_blocks=int(raw.get("Shared Read Blocks", 0) or 0),
            shared_dirtied_blocks=int(raw.get("Shared Dirtied Blocks", 0) or 0),
            temp_read_blocks=int(raw.get("Temp Read Blocks", 0) or 0),
            temp_written_blocks=int(raw.get("Temp Written Blocks", 0) or 0),
            heap_fetches=int(raw.get("Heap Fetches", 0) or 0),
            rows_removed_by_filter=int(raw.get("Rows Removed by Filter", 0) or 0),
            filter_expr=raw.get("Filter"),
            index_cond=raw.get("Index Cond"),
            hash_cond=raw.get("Hash Cond"),
            join_type=raw.get("Join Type"),
            sort_key=_normalize_sort_key(raw.get("Sort Key")),
            sort_method=raw.get("Sort Method"),
            sort_space_type=raw.get("Sort Space Type"),
            sort_space_used_kb=int(raw.get("Sort Space Used", 0) or 0),
            output_columns=_normalize_output(raw.get("Output")),
            detail=raw.get("Subplan Name") or raw.get("Strategy"),
            children=children,
        )

    root = walk(raw_root)
    planning_time = round(float(envelope.get("Planning Time", 0.0) or 0.0), 3)
    execution_time = round(
        float(envelope.get("Execution Time", root.actual_total_time_ms) or 0.0),
        3,
    )
    total_hits, total_reads = _sum_tree_buffers(root)
    return ParsedPlanEnvelope(
        root=root,
        execution_time_ms=execution_time,
        planning_time_ms=planning_time,
        total_cost=root.total_cost,
        total_shared_hits=total_hits,
        total_shared_reads=total_reads,
    )


_SCAN_RE = re.compile(
    r"^(SCAN|SEARCH)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\s+AS\s+([A-Za-z_][A-Za-z0-9_]*))?"
    r"(?:\s+USING\s+(COVERING\s+INDEX|INDEX|INTEGER\s+PRIMARY\s+KEY)\s*"
    r"([A-Za-z_][A-Za-z0-9_]*)?(?:\s*\((.+?)\))?)?",
    re.IGNORECASE,
)
_TEMP_BTREE_RE = re.compile(r"USE TEMP B-TREE FOR (ORDER BY|GROUP BY|DISTINCT)", re.IGNORECASE)


def _classify_sqlite_detail(detail: str) -> dict[str, Any]:
    clean = detail.strip()
    btree_match = _TEMP_BTREE_RE.search(clean)
    if btree_match:
        return {
            "node_type": "Sort",
            "sort_method": "temp B-tree",
            "detail": clean,
        }
    scan_match = _SCAN_RE.match(clean)
    if scan_match:
        op, table, alias, idx_kind, idx_name, cond = scan_match.groups()
        if idx_kind:
            kind_upper = idx_kind.upper()
            if "COVERING" in kind_upper:
                node_type = "Index Only Scan"
            else:
                node_type = "Index Scan"
            resolved_idx = idx_name or ("PRIMARY KEY" if "PRIMARY KEY" in kind_upper else None)
            return {
                "node_type": node_type,
                "relation": table,
                "alias": alias,
                "index_name": resolved_idx,
                "index_cond": cond,
                "detail": clean,
            }
        return {
            "node_type": "Seq Scan" if op.upper() == "SCAN" else "Index Scan",
            "relation": table,
            "alias": alias,
            "detail": clean,
        }
    if "CORRELATED" in clean.upper() or "SUBQUERY" in clean.upper():
        return {"node_type": "Subquery Scan", "detail": clean}
    if "CO-ROUTINE" in clean.upper():
        return {"node_type": "CTE Scan", "detail": clean}
    return {"node_type": "Result", "detail": clean}


def _estimate_sqlite_table_rows(conn: sqlite3.Connection, table_name: str) -> int:
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", table_name):
        return 0
    try:
        row = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0


def parse_sqlite_plan(
    sql: str,
    sqlite_ddl: Optional[str] = None,
    sqlite_seed_sql: Optional[str] = None,
) -> ParsedPlanEnvelope:
    query = (sql or "").strip()
    if not query:
        raise ValueError("SQL query is required for SQLite EXPLAIN QUERY PLAN")

    conn = sqlite3.connect(":memory:")
    try:
        if sqlite_ddl and sqlite_ddl.strip():
            conn.executescript(sqlite_ddl)
        if sqlite_seed_sql and sqlite_seed_sql.strip():
            conn.executescript(sqlite_seed_sql)

        t0 = time.perf_counter()
        eqp_rows = conn.execute(f"EXPLAIN QUERY PLAN {query}").fetchall()
        t_plan = round((time.perf_counter() - t0) * 1000.0, 3)

        actual_result_rows = 0
        t_exec_start = time.perf_counter()
        first_kw = query.lstrip("(").split(None, 1)[0].upper()
        if first_kw in ("SELECT", "WITH", "VALUES"):
            actual_result_rows = len(conn.execute(query).fetchall())
        t_exec = round((time.perf_counter() - t_exec_start) * 1000.0, 3)

        if not eqp_rows:
            root = PlanNode(
                node_id="n1",
                node_type="Result",
                actual_rows=actual_result_rows,
                plan_rows=actual_result_rows,
                actual_total_time_ms=t_exec,
                exclusive_time_ms=t_exec,
                total_cost=1.0,
                exclusive_cost=1.0,
                detail="No query plan steps emitted",
            )
            return ParsedPlanEnvelope(
                root=root,
                execution_time_ms=t_exec,
                planning_time_ms=t_plan,
                total_cost=1.0,
                total_shared_hits=0,
                total_shared_reads=0,
            )

        by_parent: dict[int, list[tuple[int, str]]] = {}
        for row_id, parent_id, _, detail in eqp_rows:
            by_parent.setdefault(int(parent_id), []).append((int(row_id), str(detail)))

        table_counts: dict[str, int] = {}

        def get_count(rel: Optional[str]) -> int:
            if not rel:
                return 0
            if rel not in table_counts:
                table_counts[rel] = _estimate_sqlite_table_rows(conn, rel)
            return table_counts[rel]

        counter = [0]

        def build_sqlite_node(row_id: int, detail: str) -> PlanNode:
            counter[0] += 1
            node_id = f"n{counter[0]}"
            meta = _classify_sqlite_detail(detail)
            children = [build_sqlite_node(cid, cdetail) for cid, cdetail in by_parent.get(row_id, [])]

            rel = meta.get("relation")
            rel_rows = get_count(rel)
            node_type = meta["node_type"]
            if node_type == "Seq Scan":
                est_cost = max(10.0, round(rel_rows * 1.15, 2))
                plan_rows = max(1, rel_rows)
                actual_rows = actual_result_rows or rel_rows
                removed = max(0, rel_rows - actual_rows) if rel_rows > actual_rows else 0
            elif node_type in ("Index Scan", "Index Only Scan"):
                est_cost = max(2.5, round(max(1, rel_rows) * 0.12, 2))
                plan_rows = max(1, actual_result_rows or 1)
                actual_rows = actual_result_rows or 1
                removed = 0
            elif node_type == "Sort":
                child_rows = sum(c.actual_rows for c in children) or actual_result_rows
                est_cost = max(8.0, round(max(1, child_rows) * 0.65, 2))
                plan_rows = max(1, child_rows)
                actual_rows = child_rows
                removed = 0
            else:
                est_cost = 4.0
                plan_rows = max(1, actual_result_rows)
                actual_rows = actual_result_rows
                removed = 0

            child_cost = sum(c.total_cost for c in children)
            total_cost = round(child_cost + est_cost, 2)
            return PlanNode(
                node_id=node_id,
                node_type=node_type,
                relation=rel,
                alias=meta.get("alias"),
                index_name=meta.get("index_name"),
                total_cost=total_cost,
                exclusive_cost=est_cost,
                plan_rows=plan_rows,
                actual_rows=actual_rows,
                actual_loops=1,
                row_skew=round(actual_rows / max(1, plan_rows), 2),
                rows_removed_by_filter=removed,
                index_cond=meta.get("index_cond"),
                sort_method=meta.get("sort_method"),
                detail=meta.get("detail"),
                children=children,
            )

        top_rows = by_parent.get(0, [])
        if len(top_rows) == 1:
            root = build_sqlite_node(top_rows[0][0], top_rows[0][1])
        else:
            children = [build_sqlite_node(rid, rdet) for rid, rdet in top_rows]
            if len(children) >= 2 and any(c.node_type == "Sort" for c in children):
                sort_nodes = [c for c in children if c.node_type == "Sort"]
                scan_nodes = [c for c in children if c.node_type != "Sort"]
                root = sort_nodes[0]
                root.children = scan_nodes + root.children
                root.total_cost = round(root.exclusive_cost + sum(c.total_cost for c in root.children), 2)
            else:
                join_type = "Nested Loop" if len(children) >= 2 else "Result"
                child_cost = sum(c.total_cost for c in children)
                root = PlanNode(
                    node_id="n0",
                    node_type=join_type,
                    total_cost=round(child_cost + 5.0, 2),
                    exclusive_cost=5.0,
                    plan_rows=max(1, actual_result_rows),
                    actual_rows=actual_result_rows,
                    detail="SQLite composite execution plan",
                    children=children,
                )

        def assign_times(node: PlanNode, budget_ms: float) -> None:
            total_c = max(0.01, node.total_cost)
            node.actual_total_time_ms = round(budget_ms, 3)
            child_budget_sum = 0.0
            for child in node.children:
                share = budget_ms * (child.total_cost / total_c)
                assign_times(child, share)
                child_budget_sum += child.actual_total_time_ms
            node.exclusive_time_ms = max(0.0, round(node.actual_total_time_ms - child_budget_sum, 3))

        assign_times(root, max(0.05, t_exec))
        return ParsedPlanEnvelope(
            root=root,
            execution_time_ms=t_exec,
            planning_time_ms=t_plan,
            total_cost=root.total_cost,
            total_shared_hits=0,
            total_shared_reads=0,
        )
    except sqlite3.Error as exc:
        raise ValueError(f"SQLite query plan error: {exc}") from exc
    finally:
        conn.close()
