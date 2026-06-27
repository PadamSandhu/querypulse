import { useState } from "react";
import clsx from "clsx";
import { comparePlans } from "../api";
import { PlanRegressionReport, PlanSummary } from "../types";

interface PlanRegressionDiffProps {
  plans: PlanSummary[];
  initialReport?: PlanRegressionReport | null;
}

const SAMPLE_BASELINE_PLAN = {
  Plan: {
    "Node Type": "Index Scan",
    "Relation Name": "orders",
    "Index Name": "idx_orders_merchant_status",
    "Total Cost": 48.2,
    "Plan Rows": 180,
    "Actual Rows": 175,
    "Actual Total Time": 2.1,
    "Shared Hit Blocks": 140,
    "Shared Read Blocks": 6,
  },
  "Execution Time": 2.3,
};

const SAMPLE_CANDIDATE_PLAN = {
  Plan: {
    "Node Type": "Sort",
    "Sort Method": "external merge",
    "Sort Space Type": "Disk",
    "Sort Space Used": 1920,
    "Total Cost": 6410.8,
    "Plan Rows": 180,
    "Actual Rows": 175,
    "Actual Total Time": 84.6,
    "Shared Hit Blocks": 120,
    "Shared Read Blocks": 810,
    Plans: [
      {
        "Node Type": "Seq Scan",
        "Relation Name": "orders",
        "Total Cost": 5920.0,
        "Plan Rows": 180,
        "Actual Rows": 175,
        "Actual Total Time": 51.2,
        "Shared Hit Blocks": 120,
        "Shared Read Blocks": 810,
      },
    ],
  },
  "Execution Time": 85.4,
};

export function PlanRegressionDiff({
  plans,
  initialReport = null,
}: PlanRegressionDiffProps) {
  const [baselineId, setBaselineId] = useState<string>(plans[1]?.id ?? "");
  const [candidateId, setCandidateId] = useState<string>(plans[0]?.id ?? "");
  const [report, setReport] = useState<PlanRegressionReport | null>(initialReport);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function runCompareSaved() {
    if (!baselineId || !candidateId) {
      setError("Select both a baseline and candidate plan, or run the sample regression diff.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await comparePlans({
        baseline_plan_id: baselineId,
        candidate_plan_id: candidateId,
      });
      setReport(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compare plans");
    } finally {
      setLoading(false);
    }
  }

  async function runSampleRegression() {
    setLoading(true);
    setError(null);
    try {
      const res = await comparePlans({
        baseline_plan_json: SAMPLE_BASELINE_PLAN,
        candidate_plan_json: SAMPLE_CANDIDATE_PLAN,
      });
      setReport(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compare sample plans");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel diff-panel" aria-label="Plan Regression Comparison">
      <div className="panel-header">
        <div>
          <h2>Before / After Plan Regression Diff</h2>
          <p className="panel-subtitle">
            Detects cost inflation, buffer read spikes, and index-to-sequential scan regressions
          </p>
        </div>
        <button
          type="button"
          className="secondary-btn"
          onClick={() => void runSampleRegression()}
          disabled={loading}
        >
          Run Sample Index &rarr; Seq Regression
        </button>
      </div>

      <div className="compare-controls">
        <label className="field-group">
          <span>Baseline Plan</span>
          <select value={baselineId} onChange={(e) => setBaselineId(e.target.value)}>
            <option value="">-- Choose saved baseline --</option>
            {plans.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.execution_time_ms} ms)
              </option>
            ))}
          </select>
        </label>

        <label className="field-group">
          <span>Candidate Plan</span>
          <select value={candidateId} onChange={(e) => setCandidateId(e.target.value)}>
            <option value="">-- Choose saved candidate --</option>
            {plans.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.execution_time_ms} ms)
              </option>
            ))}
          </select>
        </label>

        <button
          type="button"
          className="primary-btn"
          onClick={() => void runCompareSaved()}
          disabled={loading}
        >
          {loading ? "Comparing..." : "Compare Plans"}
        </button>
      </div>

      {error && <p className="error-banner">{error}</p>}

      {report && (
        <div className="diff-results">
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Cost Delta</span>
              <strong
                className={clsx(
                  "mono-metric",
                  report.cost_delta > 0 ? "text-danger" : "text-ok"
                )}
              >
                {report.cost_delta > 0 ? "+" : ""}
                {report.cost_delta.toFixed(1)} ({report.cost_delta_pct}%)
              </strong>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Latency Delta</span>
              <strong
                className={clsx(
                  "mono-metric",
                  report.time_delta_ms > 0 ? "text-danger" : "text-ok"
                )}
              >
                {report.time_delta_ms > 0 ? "+" : ""}
                {report.time_delta_ms.toFixed(2)} ms
              </strong>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Buffer Read Delta</span>
              <strong
                className={clsx(
                  "mono-metric",
                  report.buffer_reads_delta > 0 ? "text-danger" : "text-ok"
                )}
              >
                {report.buffer_reads_delta > 0 ? "+" : ""}
                {report.buffer_reads_delta} blocks
              </strong>
            </div>
          </div>

          {report.scan_transitions.length > 0 && (
            <div className="table-wrapper" tabIndex={0} role="region" aria-label="Scan transitions">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Relation</th>
                    <th scope="col">Baseline Operator</th>
                    <th scope="col">Candidate Operator</th>
                    <th scope="col">Cost Delta</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {report.scan_transitions.map((t) => (
                    <tr key={t.relation}>
                      <th scope="row">{t.relation}</th>
                      <td>{t.baseline_node_type}</td>
                      <td>{t.candidate_node_type}</td>
                      <td className="mono-metric">
                        {t.cost_delta > 0 ? "+" : ""}
                        {t.cost_delta.toFixed(1)}
                      </td>
                      <td>
                        <span
                          className={clsx(
                            "severity-pill",
                            t.regression ? "critical" : "info"
                          )}
                        >
                          {t.regression ? "Regression" : "Stable / Improved"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="diff-bullets">
            {report.regressions.length > 0 && (
              <div className="bullet-card regression">
                <h3>Regressions Detected</h3>
                <ul>
                  {report.regressions.map((msg) => (
                    <li key={msg}>{msg}</li>
                  ))}
                </ul>
              </div>
            )}
            {report.improvements.length > 0 && (
              <div className="bullet-card improvement">
                <h3>Improvements</h3>
                <ul>
                  {report.improvements.map((msg) => (
                    <li key={msg}>{msg}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
