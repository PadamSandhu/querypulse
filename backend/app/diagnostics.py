from typing import Optional

from backend.app.models import DiagnosticFinding, EngineType, PlanNode


def analyze_diagnostics(
    root: PlanNode,
    engine: EngineType = "postgres",
    sql: Optional[str] = None,
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    has_where = bool(sql and "where" in sql.lower())

    def visit(node: PlanNode) -> None:
        if node.actual_rows > 0 or node.plan_rows > 0:
            if node.row_skew >= 10.0 or (node.plan_rows >= 100 and node.row_skew <= 0.1):
                sev = "critical" if (node.row_skew >= 50.0 or node.row_skew <= 0.02) else "warning"
                direction = "underestimated" if node.row_skew >= 10.0 else "overestimated"
                findings.append(
                    DiagnosticFinding(
                        rule_id="CARDINALITY_SKEW",
                        severity=sev,
                        node_id=node.node_id,
                        node_type=node.node_type,
                        relation=node.relation,
                        title=f"Cardinality {direction} by {node.row_skew}x on {node.relation or node.node_type}",
                        summary=(
                            f"Planner estimated {node.plan_rows} rows but observed {node.actual_rows} rows. "
                            "Stale ANALYZE statistics or correlated predicates often trigger suboptimal join choices."
                        ),
                        metric_label="Row skew",
                        metric_value=f"{node.row_skew}x",
                    )
                )

        if node.node_type == "Seq Scan":
            filtered_out = node.rows_removed_by_filter
            scanned_total = node.actual_rows + filtered_out
            selective_pg = bool(node.filter_expr) and (filtered_out >= 100 or scanned_total >= 250)
            selective_sqlite = engine == "sqlite" and has_where and scanned_total >= 20
            if filtered_out >= 500 or selective_pg or selective_sqlite:
                sev = "critical" if (filtered_out >= 5000 or node.exclusive_time_ms >= 25.0) else "warning"
                findings.append(
                    DiagnosticFinding(
                        rule_id="SEQ_SCAN_FILTER",
                        severity=sev,
                        node_id=node.node_id,
                        node_type=node.node_type,
                        relation=node.relation,
                        title=f"Sequential scan with selective filter on {node.relation or 'table'}",
                        summary=(
                            f"Scanned {scanned_total} rows and discarded {filtered_out} via filter"
                            + (f" ({node.filter_expr})" if node.filter_expr else "")
                            + ". A composite B-tree index can convert this into an Index Scan."
                        ),
                        metric_label="Rows filtered",
                        metric_value=str(filtered_out),
                    )
                )

        if node.node_type == "Sort":
            is_disk = bool(
                (node.sort_method and "external" in node.sort_method.lower())
                or (node.sort_space_type and node.sort_space_type.lower() == "disk")
            )
            if is_disk:
                findings.append(
                    DiagnosticFinding(
                        rule_id="EXTERNAL_DISK_SORT",
                        severity="critical",
                        node_id=node.node_id,
                        node_type=node.node_type,
                        relation=node.relation,
                        title=f"External disk sort spilled {node.sort_space_used_kb} kB",
                        summary=(
                            f"Sort used '{node.sort_method or 'external'}' on {node.sort_space_type or 'Disk'} "
                            f"for keys [{', '.join(node.sort_key)}]. Raise work_mem or add an ESR index matching the ORDER BY prefix."
                        ),
                        metric_label="Disk spill",
                        metric_value=f"{node.sort_space_used_kb} kB",
                    )
                )

        if node.node_type == "Nested Loop" and node.children:
            max_loops = max(c.actual_loops for c in node.children)
            amplified_rows = sum(c.actual_rows for c in node.children)
            if max_loops >= 50 and (node.actual_rows >= 1000 or amplified_rows >= 2000 or node.exclusive_time_ms >= 10.0):
                sev = "critical" if max_loops >= 500 else "warning"
                findings.append(
                    DiagnosticFinding(
                        rule_id="NESTED_LOOP_AMPLIFICATION",
                        severity=sev,
                        node_id=node.node_id,
                        node_type=node.node_type,
                        relation=node.relation,
                        title=f"Nested Loop amplified inner execution to {max_loops} loops",
                        summary=(
                            f"Inner subtree executed {max_loops} times producing {node.actual_rows} joined rows. "
                            "Verify join selectivity statistics or prefer a Hash Join / Merge Join."
                        ),
                        metric_label="Inner loops",
                        metric_value=f"{max_loops}x",
                    )
                )

        if node.node_type in ("Index Only Scan", "Index Scan", "Bitmap Heap Scan"):
            heavy_heap = node.heap_fetches >= 500 or (
                node.node_type == "Index Only Scan"
                and node.heap_fetches > max(100, int(node.actual_rows * 0.25))
            )
            heavy_reads = node.shared_read_blocks >= 500 and node.shared_read_blocks > node.shared_hit_blocks
            if heavy_heap or heavy_reads:
                metric_label = "Heap fetches" if heavy_heap else "Shared reads"
                metric_value = str(node.heap_fetches if heavy_heap else node.shared_read_blocks)
                findings.append(
                    DiagnosticFinding(
                        rule_id="HEAP_FETCH_HEAVY",
                        severity="warning",
                        node_id=node.node_id,
                        node_type=node.node_type,
                        relation=node.relation,
                        title=f"Heap-fetch heavy {node.node_type} on {node.relation or node.index_name or 'index'}",
                        summary=(
                            f"Observed {node.heap_fetches} heap fetches and {node.shared_read_blocks} block reads. "
                            "Run VACUUM to refresh the visibility map or add INCLUDE columns to cover the projection."
                        ),
                        metric_label=metric_label,
                        metric_value=metric_value,
                    )
                )

        for child in node.children:
            visit(child)

    visit(root)
    severity_rank = {"critical": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda item: (severity_rank[item.severity], item.node_id))
    return findings
