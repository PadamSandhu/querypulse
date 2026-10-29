from typing import Optional

from backend.app.models import PlanNode, PlanRegressionReport, ScanTransition

_SCAN_RANK = {
    "Index Only Scan": 4,
    "Index Scan": 3,
    "Bitmap Heap Scan": 2,
    "Bitmap Index Scan": 2,
    "Seq Scan": 1,
}


def _collect_relation_nodes(node: PlanNode) -> dict[str, PlanNode]:
    mapping: dict[str, PlanNode] = {}

    def walk(cur: PlanNode) -> None:
        if cur.relation:
            key = cur.alias or cur.relation
            if key not in mapping or cur.total_cost > mapping[key].total_cost:
                mapping[key] = cur
        for child in cur.children:
            walk(child)

    walk(node)
    return mapping


def _has_disk_sort(node: PlanNode) -> bool:
    if node.node_type == "Sort":
        if (node.sort_method and "external" in node.sort_method.lower()) or (
            node.sort_space_type and node.sort_space_type.lower() == "disk"
        ):
            return True
    return any(_has_disk_sort(c) for c in node.children)


def compare_plans(
    baseline_root: PlanNode,
    candidate_root: PlanNode,
    baseline_time_ms: float,
    candidate_time_ms: float,
    baseline_reads: int,
    candidate_reads: int,
    baseline_id: Optional[str] = None,
    candidate_id: Optional[str] = None,
) -> PlanRegressionReport:
    base_cost = round(baseline_root.total_cost, 2)
    cand_cost = round(candidate_root.total_cost, 2)
    cost_delta = round(cand_cost - base_cost, 2)
    cost_delta_pct = round(((cand_cost - base_cost) / base_cost) * 100.0, 2) if base_cost > 0 else 0.0

    time_delta = round(candidate_time_ms - baseline_time_ms, 3)
    reads_delta = candidate_reads - baseline_reads

    base_scans = _collect_relation_nodes(baseline_root)
    cand_scans = _collect_relation_nodes(candidate_root)

    transitions: list[ScanTransition] = []
    regressions: list[str] = []
    improvements: list[str] = []

    for rel in sorted(set(base_scans.keys()) & set(cand_scans.keys())):
        b_node = base_scans[rel]
        c_node = cand_scans[rel]
        b_rank = _SCAN_RANK.get(b_node.node_type, 0)
        c_rank = _SCAN_RANK.get(c_node.node_type, 0)
        is_regression = b_rank > 0 and c_rank > 0 and c_rank < b_rank
        is_improvement = b_rank > 0 and c_rank > 0 and c_rank > b_rank
        t_cost_delta = round(c_node.total_cost - b_node.total_cost, 2)
        t_time_delta = round(c_node.actual_total_time_ms - b_node.actual_total_time_ms, 3)

        transitions.append(
            ScanTransition(
                relation=b_node.relation or rel,
                baseline_node_type=b_node.node_type,
                candidate_node_type=c_node.node_type,
                regression=is_regression,
                cost_delta=t_cost_delta,
                time_delta_ms=t_time_delta,
            )
        )
        if is_regression:
            regressions.append(
                f"Scan regression on {b_node.relation or rel}: {b_node.node_type} -> {c_node.node_type}"
            )
        elif is_improvement:
            improvements.append(
                f"Scan upgrade on {b_node.relation or rel}: {b_node.node_type} -> {c_node.node_type}"
            )

    if cost_delta > 0 and (cost_delta_pct >= 15.0 or cost_delta >= 100.0):
        regressions.append(f"Planner cost increased by {cost_delta} ({cost_delta_pct}%)")
    elif cost_delta < 0 and (abs(cost_delta_pct) >= 10.0 or abs(cost_delta) >= 50.0):
        improvements.append(f"Planner cost decreased by {abs(cost_delta)} ({abs(cost_delta_pct)}%)")

    if time_delta > 0 and (baseline_time_ms == 0 or time_delta / max(0.1, baseline_time_ms) >= 0.15):
        regressions.append(f"Execution latency increased by {time_delta} ms")
    elif time_delta < 0:
        improvements.append(f"Execution latency improved by {abs(time_delta)} ms")

    if reads_delta > 0 and (reads_delta >= 50 or reads_delta > max(10, int(baseline_reads * 0.5))):
        regressions.append(f"Shared buffer reads spiked by +{reads_delta} blocks")
    elif reads_delta < 0:
        improvements.append(f"Shared buffer reads reduced by {abs(reads_delta)} blocks")

    if not _has_disk_sort(baseline_root) and _has_disk_sort(candidate_root):
        regressions.append("Candidate plan introduced an external disk sort")
    elif _has_disk_sort(baseline_root) and not _has_disk_sort(candidate_root):
        improvements.append("Candidate plan eliminated external disk sort")

    return PlanRegressionReport(
        baseline_id=baseline_id,
        candidate_id=candidate_id,
        baseline_cost=base_cost,
        candidate_cost=cand_cost,
        cost_delta=cost_delta,
        cost_delta_pct=cost_delta_pct,
        baseline_time_ms=round(baseline_time_ms, 3),
        candidate_time_ms=round(candidate_time_ms, 3),
        time_delta_ms=time_delta,
        baseline_reads=baseline_reads,
        candidate_reads=candidate_reads,
        buffer_reads_delta=reads_delta,
        scan_transitions=transitions,
        regressions=regressions,
        improvements=improvements,
    )
