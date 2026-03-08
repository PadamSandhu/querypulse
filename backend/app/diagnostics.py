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

        for child in node.children:
            visit(child)

    visit(root)
    return findings
