import { useState } from "react";
import clsx from "clsx";
import { IndexRecommendation } from "../types";

interface IndexAdvisorPanelProps {
  recommendations: IndexRecommendation[];
}

export function IndexAdvisorPanel({ recommendations }: IndexAdvisorPanelProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  async function handleCopy(rec: IndexRecommendation) {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      await navigator.clipboard.writeText(rec.ddl);
    }
    setCopiedId(rec.id);
    setTimeout(() => {
      setCopiedId((prev) => (prev === rec.id ? null : prev));
    }, 1800);
  }

  return (
    <section className="panel advisor-panel" aria-label="Composite B-Tree Index Advisor">
      <div className="panel-header">
        <div>
          <h2>ESR Composite Index Advisor</h2>
          <p className="panel-subtitle">
            Synthesized in Equality &rarr; Sort &rarr; Range order with covering INCLUDE columns
          </p>
        </div>
        <span className="count-badge">{recommendations.length} DDL</span>
      </div>

      {recommendations.length === 0 ? (
        <p className="empty-hint">
          No missing composite indexes detected or all access paths are prefix-covered.
        </p>
      ) : (
        <div className="recommendation-list">
          {recommendations.map((rec) => (
            <article key={rec.id} className="rec-card">
              <div className="rec-top">
                <div className="rec-title-group">
                  <span className="table-pill">{rec.table}</span>
                  <span
                    className={clsx(
                      "impact-pill",
                      rec.estimated_impact.toLowerCase()
                    )}
                  >
                    {rec.estimated_impact} Impact · {rec.score}/100
                  </span>
                </div>
                <button
                  type="button"
                  className="copy-ddl-btn"
                  onClick={() => void handleCopy(rec)}
                >
                  {copiedId === rec.id ? "Copied DDL" : "Copy DDL"}
                </button>
              </div>

              <div className="esr-breakdown">
                {rec.equality_columns.length > 0 && (
                  <span className="esr-chip eq">
                    E: {rec.equality_columns.join(", ")}
                  </span>
                )}
                {rec.sort_columns.length > 0 && (
                  <span className="esr-chip sort">
                    S: {rec.sort_columns.join(", ")}
                  </span>
                )}
                {rec.range_columns.length > 0 && (
                  <span className="esr-chip range">
                    R: {rec.range_columns.join(", ")}
                  </span>
                )}
                {rec.include_columns.length > 0 && (
                  <span className="esr-chip inc">
                    INCLUDE: {rec.include_columns.join(", ")}
                  </span>
                )}
              </div>

              <pre className="ddl-block">
                <code>{rec.ddl}</code>
              </pre>
              <p className="rec-rationale">{rec.rationale}</p>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
