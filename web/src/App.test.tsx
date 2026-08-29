import { describe, expect, it } from "vitest";
import { renderToString } from "react-dom/server";
import App, { INITIAL_ANALYSIS } from "./App";
import { IndexAdvisorPanel } from "./components/IndexAdvisorPanel";
import { NodeHotspotCard } from "./components/NodeHotspotCard";
import { PlanRegressionDiff } from "./components/PlanRegressionDiff";
import {
  PlanTreeCanvas,
  computeHeatRatio,
  flattenPlanTree,
  formatSkewBadge,
  getHeatLevel,
} from "./components/PlanTreeCanvas";
import { SchemaDriftTable } from "./components/SchemaDriftTable";
import { PlanRegressionReport, SchemaDiffReport } from "./types";

const stripMarkers = (html: string) => html.replace(/<!-- -->/g, "");

describe("QueryPulse plan layout helpers", () => {
  it("flattens recursive execution plan tree with accurate depths", () => {
    const rows = flattenPlanTree(INITIAL_ANALYSIS.root);
    expect(rows.map((r) => [r.node.node_id, r.depth])).toEqual([
      ["n1", 0],
      ["n2", 1],
      ["n3", 2],
      ["n4", 2],
    ]);
    expect(rows[0].hasChildren).toBe(true);
    expect(rows[2].hasChildren).toBe(false);
  });

  it("computes exclusive heat ratio and heat severity buckets", () => {
    expect(computeHeatRatio(50, 100)).toBe(0.5);
    expect(computeHeatRatio(150, 100)).toBe(1);
    expect(computeHeatRatio(10, 0)).toBe(0);
    expect(getHeatLevel(0.4)).toBe("hot");
    expect(getHeatLevel(0.2)).toBe("warm");
    expect(getHeatLevel(0.05)).toBe("cool");
  });

  it("formats row estimation skew badges", () => {
    expect(formatSkewBadge(120)).toEqual({ label: "120x skew", level: "critical" });
    expect(formatSkewBadge(15)).toEqual({ label: "15x skew", level: "warning" });
    expect(formatSkewBadge(1.2)).toEqual({ label: "1.2x est", level: "ok" });
  });
});

describe("QueryPulse React SSR components", () => {
  it("renders PlanTreeCanvas with heat bars and skew badges", () => {
    const html = renderToString(
      <PlanTreeCanvas
        root={INITIAL_ANALYSIS.root}
        executionTimeMs={INITIAL_ANALYSIS.execution_time_ms}
        selectedNodeId="n3"
        diagnostics={INITIAL_ANALYSIS.diagnostics}
        onSelectNode={() => {}}
      />
    );
    expect(html).toContain("Execution Plan Tree");
    expect(html).toContain("Seq Scan");
    expect(html).toContain("230x skew");
    expect(html).toContain("idx_customers_id_tier");
  });

  it("renders NodeHotspotCard with operator metrics and alerts", () => {
    const seqNode = INITIAL_ANALYSIS.root.children[0].children[0];
    const html = stripMarkers(
      renderToString(
        <NodeHotspotCard
          node={seqNode}
          diagnostics={INITIAL_ANALYSIS.diagnostics}
          onSelectNode={() => {}}
        />
      )
    );
    expect(html).toContain("Operator n3: Seq Scan");
    expect(html).toContain("91,600");
    expect(html).toContain("Hotspot Diagnostics (4)");
  });

  it("renders IndexAdvisorPanel with ESR DDL recommendation", () => {
    const html = renderToString(
      <IndexAdvisorPanel recommendations={INITIAL_ANALYSIS.recommendations} />
    );
    expect(html).toContain("ESR Composite Index Advisor");
    expect(html).toContain(
      "CREATE INDEX CONCURRENTLY idx_orders_merchant_id_status_created_at ON orders (merchant_id, status, created_at) INCLUDE (id, total_cents);"
    );
    expect(html).toContain("Copy DDL");
  });

  it("renders PlanRegressionDiff with scan regression transitions", () => {
    const report: PlanRegressionReport = {
      baseline_cost: 48.2,
      candidate_cost: 6410.8,
      cost_delta: 6362.6,
      cost_delta_pct: 13200.4,
      baseline_time_ms: 2.3,
      candidate_time_ms: 85.4,
      time_delta_ms: 83.1,
      baseline_reads: 6,
      candidate_reads: 810,
      buffer_reads_delta: 804,
      scan_transitions: [
        {
          relation: "orders",
          baseline_node_type: "Index Scan",
          candidate_node_type: "Seq Scan",
          regression: true,
          cost_delta: 5871.8,
          time_delta_ms: 49.1,
        },
      ],
      regressions: ["Scan regression on orders: Index Scan -> Seq Scan"],
      improvements: [],
    };
    const html = renderToString(
      <PlanRegressionDiff plans={[]} initialReport={report} />
    );
    expect(html).toContain("Before / After Plan Regression Diff");
    expect(html).toContain("Index Scan");
    expect(html).toContain("Seq Scan");
    expect(html).toContain("Regression");
  });

  it("renders SchemaDriftTable with semantic table and drift items", () => {
    const drift: SchemaDiffReport = {
      baseline_label: "ledger-v2.1.0",
      candidate_label: "ledger-v2.2.0-rc1",
      breaking_count: 2,
      warning_count: 2,
      info_count: 1,
      items: [
        {
          category: "index_dropped",
          severity: "critical",
          table: "ledger_entries",
          object_name: "idx_ledger_account_id",
          before_value: "(account_id, id)",
          after_value: "dropped",
          detail: "Index dropped on ledger_entries",
        },
      ],
    };
    const html = stripMarkers(
      renderToString(<SchemaDriftTable initialReport={drift} />)
    );
    expect(html).toContain("Schema Drift Analyzer");
    expect(html).toContain("2 breaking");
    expect(html).toContain("idx_ledger_account_id");
  });

  it("renders full App workbench with all tabs and summary KPIs", () => {
    const html = stripMarkers(renderToString(<App />));
    expect(html).toContain("QueryPulse");
    expect(html).toContain("Plan Inspector &amp; Index Advisor");
    expect(html).toContain("Plan Regression Diff");
    expect(html).toContain("Schema Drift Analyzer");
    expect(html).toContain("144.62 ms");
  });
});
