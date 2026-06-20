import clsx from "clsx";
import { DiagnosticFinding, PlanNode } from "../types";

export interface FlatPlanRow {
  node: PlanNode;
  depth: number;
  hasChildren: boolean;
}

export function flattenPlanTree(root: PlanNode): FlatPlanRow[] {
  const rows: FlatPlanRow[] = [];
  function walk(node: PlanNode, depth: number) {
    rows.push({
      node,
      depth,
      hasChildren: node.children.length > 0,
    });
    for (const child of node.children) {
      walk(child, depth + 1);
    }
  }
  walk(root, 0);
  return rows;
}

export function computeHeatRatio(exclusiveTimeMs: number, totalTimeMs: number): number {
  if (totalTimeMs <= 0) {
    return 0;
  }
  return Math.min(1, Math.max(0, exclusiveTimeMs / totalTimeMs));
}

export function getHeatLevel(ratio: number): "hot" | "warm" | "cool" {
  if (ratio >= 0.35) {
    return "hot";
  }
  if (ratio >= 0.15) {
    return "warm";
  }
  return "cool";
}

export function formatSkewBadge(skew: number): {
  label: string;
  level: "critical" | "warning" | "ok";
} {
  if (skew >= 50 || (skew > 0 && skew <= 0.02)) {
    return { label: `${skew}x skew`, level: "critical" };
  }
  if (skew >= 10 || (skew > 0 && skew <= 0.1)) {
    return { label: `${skew}x skew`, level: "warning" };
  }
  return { label: `${skew}x est`, level: "ok" };
}

interface PlanTreeCanvasProps {
  root: PlanNode;
  executionTimeMs: number;
  selectedNodeId: string;
  diagnostics: DiagnosticFinding[];
  onSelectNode: (nodeId: string) => void;
}

export function PlanTreeCanvas({
  root,
  executionTimeMs,
  selectedNodeId,
  diagnostics,
  onSelectNode,
}: PlanTreeCanvasProps) {
  const rows = flattenPlanTree(root);
  const totalTime = Math.max(executionTimeMs, root.actual_total_time_ms, 0.05);
  const findingsByNode = new Map<string, DiagnosticFinding[]>();
  for (const item of diagnostics) {
    const existing = findingsByNode.get(item.node_id) ?? [];
    existing.push(item);
    findingsByNode.set(item.node_id, existing);
  }

  return (
    <section className="panel plan-tree-panel" aria-label="Execution Plan Tree">
      <div className="panel-header">
        <div>
          <h2>Execution Plan Tree</h2>
          <p className="panel-subtitle">
            {rows.length} operators normalized · heat bars reflect exclusive node time
          </p>
        </div>
        <div className="legend-row">
          <span className="legend-chip hot">Hot (&ge;35%)</span>
          <span className="legend-chip warm">Warm (15-34%)</span>
          <span className="legend-chip cool">Low (&lt;15%)</span>
        </div>
      </div>

      <div className="tree-list" role="tree" aria-label="Operator Hierarchy">
        {rows.map(({ node, depth }) => {
          const heat = computeHeatRatio(node.exclusive_time_ms, totalTime);
          const heatPct = Math.round(heat * 100);
          const heatLevel = getHeatLevel(heat);
          const skew = formatSkewBadge(node.row_skew);
          const nodeFindings = findingsByNode.get(node.node_id) ?? [];
          const isSelected = node.node_id === selectedNodeId;

          return (
            <button
              key={node.node_id}
              type="button"
              role="treeitem"
              aria-selected={isSelected}
              className={clsx("tree-node", isSelected && "selected")}
              style={{ marginInlineStart: `${Math.min(depth, 7) * 20}px` }}
              onClick={() => onSelectNode(node.node_id)}
            >
              <div className="tree-node-top">
                <div className="tree-node-title">
                  <span className="node-id-tag">{node.node_id}</span>
                  <span
                    className={clsx(
                      "node-type-badge",
                      node.node_type === "Seq Scan" && "seq-scan",
                      node.node_type.includes("Index") && "index-scan",
                      node.node_type === "Sort" && "sort-op"
                    )}
                  >
                    {node.node_type}
                  </span>
                  {node.relation && (
                    <span className="relation-tag">
                      on <strong>{node.relation}</strong>
                      {node.alias && node.alias !== node.relation ? ` (${node.alias})` : ""}
                    </span>
                  )}
                  {node.index_name && (
                    <span className="index-tag">using {node.index_name}</span>
                  )}
                </div>

                <div className="tree-node-badges">
                  {skew.level !== "ok" && (
                    <span className={clsx("skew-badge", skew.level)}>{skew.label}</span>
                  )}
                  {nodeFindings.length > 0 && (
                    <span className="finding-count-badge">
                      {nodeFindings.length} alert{nodeFindings.length > 1 ? "s" : ""}
                    </span>
                  )}
                  <span className="mono-metric">
                    {node.exclusive_time_ms.toFixed(2)} ms excl
                  </span>
                </div>
              </div>

              <div className="heat-track" aria-hidden="true">
                <div
                  className={clsx("heat-fill", heatLevel)}
                  style={{ width: `${Math.max(heatPct, 3)}%` }}
                />
              </div>

              <div className="tree-node-meta">
                <span>
                  rows: <strong>{node.actual_rows.toLocaleString()}</strong> / est{" "}
                  {node.plan_rows.toLocaleString()}
                </span>
                <span>loops: {node.actual_loops}</span>
                <span>
                  cost: {node.exclusive_cost.toFixed(1)} excl / {node.total_cost.toFixed(1)} tot
                </span>
                <span>
                  buf: {node.shared_hit_blocks} hit / {node.shared_read_blocks} read
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
