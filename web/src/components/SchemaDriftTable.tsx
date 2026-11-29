import { useState } from "react";
import clsx from "clsx";
import { diffSchemas } from "../api";
import { SchemaDiffReport, SchemaSnapshotInput } from "../types";

interface SchemaDriftTableProps {
  initialReport?: SchemaDiffReport | null;
}

const SAMPLE_BASELINE_SCHEMA: SchemaSnapshotInput = {
  label: "ledger-v2.1.0",
  engine: "postgres",
  tables: [
    {
      name: "ledger_entries",
      columns: [
        { name: "id", data_type: "bigint", nullable: false },
        {
          name: "account_id",
          data_type: "bigint",
          nullable: false,
          references_table: "accounts",
          references_column: "id",
        },
        { name: "reference_code", data_type: "varchar(128)", nullable: true },
        { name: "amount_cents", data_type: "bigint", nullable: false },
      ],
      indexes: [
        {
          name: "idx_ledger_account_id",
          table: "ledger_entries",
          columns: ["account_id", "id"],
          include_columns: [],
        },
        {
          name: "idx_ledger_reference",
          table: "ledger_entries",
          columns: ["reference_code"],
          include_columns: [],
        },
      ],
    },
  ],
};

const SAMPLE_CANDIDATE_SCHEMA: SchemaSnapshotInput = {
  label: "ledger-v2.2.0-rc1",
  engine: "postgres",
  tables: [
    {
      name: "ledger_entries",
      columns: [
        { name: "id", data_type: "bigint", nullable: false },
        {
          name: "account_id",
          data_type: "bigint",
          nullable: false,
          references_table: "accounts",
          references_column: "id",
        },
        { name: "reference_code", data_type: "varchar(64)", nullable: false },
        { name: "amount_cents", data_type: "integer", nullable: false },
        { name: "settlement_currency", data_type: "varchar(3)", nullable: false },
      ],
      indexes: [
        {
          name: "idx_ledger_reference",
          table: "ledger_entries",
          columns: ["reference_code"],
          include_columns: [],
          unique: true,
        },
      ],
    },
  ],
};

export function SchemaDriftTable({ initialReport = null }: SchemaDriftTableProps) {
  const [baselineText, setBaselineText] = useState(() =>
    JSON.stringify(SAMPLE_BASELINE_SCHEMA, null, 2)
  );
  const [candidateText, setCandidateText] = useState(() =>
    JSON.stringify(SAMPLE_CANDIDATE_SCHEMA, null, 2)
  );
  const [report, setReport] = useState<SchemaDiffReport | null>(initialReport);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function runDriftCheck() {
    setLoading(true);
    setError(null);
    try {
      const baseline = JSON.parse(baselineText) as SchemaSnapshotInput;
      const candidate = JSON.parse(candidateText) as SchemaSnapshotInput;
      const res = await diffSchemas({
        baseline_snapshot: baseline,
        candidate_snapshot: candidate,
      });
      setReport(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compute schema drift");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel drift-panel" aria-label="Schema Drift Analyzer">
      <div className="panel-header">
        <div>
          <h2>Schema Drift Analyzer</h2>
          <p className="panel-subtitle">
            Flags dropped indexes, narrowed column types, NOT NULL locks, and unindexed foreign keys
          </p>
        </div>
        <button
          type="button"
          className="primary-btn"
          onClick={() => void runDriftCheck()}
          disabled={loading}
        >
          {loading ? "Analyzing Drift..." : "Analyze Schema Drift"}
        </button>
      </div>

      <div className="schema-editor-grid">
        <label className="field-group">
          <span>Baseline Schema Snapshot (JSON)</span>
          <textarea
            rows={10}
            value={baselineText}
            onChange={(e) => setBaselineText(e.target.value)}
            spellCheck={false}
          />
        </label>
        <label className="field-group">
          <span>Candidate Schema Snapshot (JSON)</span>
          <textarea
            rows={10}
            value={candidateText}
            onChange={(e) => setCandidateText(e.target.value)}
            spellCheck={false}
          />
        </label>
      </div>

      {error && <p className="error-banner">{error}</p>}

      {report && (
        <div className="drift-results">
          <div className="drift-summary-bar">
            <span>
              Comparing <strong>{report.baseline_label}</strong> &rarr;{" "}
              <strong>{report.candidate_label}</strong>
            </span>
            <div className="drift-counts">
              <span className="severity-pill critical">{report.breaking_count} breaking</span>
              <span className="severity-pill warning">{report.warning_count} warnings</span>
              <span className="severity-pill info">{report.info_count} info</span>
            </div>
          </div>

          <div
            className="table-wrapper drift-table-wrapper"
            tabIndex={0}
            role="region"
            aria-label="Schema drift findings"
          >
            <table className="drift-table">
              <thead>
                <tr>
                  <th scope="col">Severity</th>
                  <th scope="col">Category</th>
                  <th scope="col">Table</th>
                  <th scope="col">Object</th>
                  <th scope="col">Before</th>
                  <th scope="col">After</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {report.items.map((item, idx) => (
                  <tr key={`${item.category}-${item.table}-${item.object_name}-${idx}`}>
                    <td>
                      <span className={clsx("severity-pill", item.severity)}>
                        {item.severity}
                      </span>
                    </td>
                    <td className="mono-metric">{item.category}</td>
                    <th scope="row">{item.table}</th>
                    <td className="mono-metric">{item.object_name}</td>
                    <td className="mono-metric">{item.before_value ?? "-"}</td>
                    <td className="mono-metric">{item.after_value ?? "-"}</td>
                    <td>{item.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
