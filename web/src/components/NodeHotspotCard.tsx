import clsx from "clsx";
import { DiagnosticFinding, PlanNode } from "../types";

interface NodeHotspotCardProps {
  node: PlanNode;
  diagnostics: DiagnosticFinding[];
  onSelectNode: (nodeId: string) => void;
}

export function NodeHotspotCard({
  node,
  diagnostics,
  onSelectNode,
}: NodeHotspotCardProps) {
  return (
    <section className="panel hotspot-panel" aria-label="Node Telemetry and Diagnostics">
      <div className="panel-header">
        <div>
          <h2>
            Operator {node.node_id}: {node.node_type}
          </h2>
          <p className="panel-subtitle">
            {node.relation ? `Relation: ${node.relation}` : "Derived execution operator"}
            {node.index_name ? ` · Index: ${node.index_name}` : ""}
          </p>
        </div>
        <span
          className={clsx(
            "skew-badge",
            node.row_skew >= 50 || node.row_skew <= 0.02
              ? "critical"
              : node.row_skew >= 10 || node.row_skew <= 0.1
              ? "warning"
              : "ok"
          )}
        >
          {node.row_skew}x row ratio
        </span>
      </div>

      <div className="telemetry-grid">
        <div className="telemetry-cell">
          <span className="telemetry-label">Exclusive / Inclusive Time</span>
          <strong className="mono-metric">
            {node.exclusive_time_ms.toFixed(2)} ms / {node.actual_total_time_ms.toFixed(2)} ms
          </strong>
        </div>
        <div className="telemetry-cell">
          <span className="telemetry-label">Exclusive / Total Cost</span>
          <strong className="mono-metric">
            {node.exclusive_cost.toFixed(2)} / {node.total_cost.toFixed(2)}
          </strong>
        </div>
        <div className="telemetry-cell">
          <span className="telemetry-label">Actual vs Planned Rows</span>
          <strong className="mono-metric">
            {node.actual_rows.toLocaleString()} vs {node.plan_rows.toLocaleString()} (x
            {node.actual_loops})
          </strong>
        </div>
        <div className="telemetry-cell">
          <span className="telemetry-label">Buffers (Hit / Read / Heap Fetch)</span>
          <strong className="mono-metric">
            {node.shared_hit_blocks} / {node.shared_read_blocks} / {node.heap_fetches}
          </strong>
        </div>
      </div>

      {(node.filter_expr ||
        node.index_cond ||
        node.hash_cond ||
        node.sort_method ||
        node.rows_removed_by_filter > 0 ||
        node.detail) && (
        <div className="predicate-box">
          {node.filter_expr && (
            <div>
              <span className="pred-key">Filter:</span> <code>{node.filter_expr}</code>
            </div>
          )}
          {node.index_cond && (
            <div>
              <span className="pred-key">Index Cond:</span> <code>{node.index_cond}</code>
            </div>
          )}
          {node.hash_cond && (
            <div>
              <span className="pred-key">Hash Cond:</span> <code>{node.hash_cond}</code>
            </div>
          )}
          {node.rows_removed_by_filter > 0 && (
            <div>
              <span className="pred-key">Rows Removed by Filter:</span>{" "}
              <code>{node.rows_removed_by_filter.toLocaleString()}</code>
            </div>
          )}
          {node.sort_method && (
            <div>
              <span className="pred-key">Sort:</span>{" "}
              <code>
                {node.sort_method} ({node.sort_space_type || "memory"} {node.sort_space_used_kb} kB)
              </code>
            </div>
          )}
          {node.detail && !node.filter_expr && (
            <div>
              <span className="pred-key">Step Detail:</span> <code>{node.detail}</code>
            </div>
          )}
        </div>
      )}

      <div className="findings-section">
        <h3>Hotspot Diagnostics ({diagnostics.length})</h3>
        {diagnostics.length === 0 ? (
          <p className="empty-hint">No hotspot regressions triggered for this plan.</p>
        ) : (
          <ul className="finding-list">
            {diagnostics.map((finding, idx) => (
              <li
                key={`${finding.rule_id}-${finding.node_id}-${idx}`}
                className={clsx(
                  "finding-item",
                  finding.severity,
                  finding.node_id === node.node_id && "focused"
                )}
              >
                <div className="finding-top">
                  <span className={clsx("severity-pill", finding.severity)}>
                    {finding.severity}
                  </span>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => onSelectNode(finding.node_id)}
                  >
                    {finding.node_id} · {finding.node_type}
                  </button>
                  <span className="metric-pill">
                    {finding.metric_label}: {finding.metric_value}
                  </span>
                </div>
                <div className="finding-title">{finding.title}</div>
                <p className="finding-summary">{finding.summary}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
