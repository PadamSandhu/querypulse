import { useEffect, useState } from "react";
import clsx from "clsx";
import { analyzePlan, checkHealth, getPlan, listPlans } from "./api";
import { IndexAdvisorPanel } from "./components/IndexAdvisorPanel";
import { NodeHotspotCard } from "./components/NodeHotspotCard";
import { PlanRegressionDiff } from "./components/PlanRegressionDiff";
import { PlanTreeCanvas, flattenPlanTree } from "./components/PlanTreeCanvas";
import { SchemaDriftTable } from "./components/SchemaDriftTable";
import {
  EngineType,
  PlanAnalysisResponse,
  PlanNode,
  PlanSummary,
} from "./types";

const SAMPLE_PG_SQL =
  "SELECT o.id, o.total_cents, o.created_at, c.tier FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.merchant_id = 4092 AND o.status = 'settled' AND o.created_at >= '2026-01-01' ORDER BY o.created_at DESC";

const SAMPLE_PG_JSON = JSON.stringify(
  [
    {
      Plan: {
        "Node Type": "Sort",
        "Startup Cost": 14820.4,
        "Total Cost": 15210.9,
        "Plan Rows": 120,
        "Actual Rows": 18400,
        "Actual Loops": 1,
        "Actual Total Time": 142.8,
        "Sort Key": ["o.created_at DESC"],
        "Sort Method": "external merge",
        "Sort Space Type": "Disk",
        "Sort Space Used": 2480,
        "Shared Hit Blocks": 310,
        "Shared Read Blocks": 920,
        Plans: [
          {
            "Node Type": "Nested Loop",
            "Join Type": "Inner",
            "Startup Cost": 18.2,
            "Total Cost": 14110.2,
            "Plan Rows": 120,
            "Actual Rows": 18400,
            "Actual Loops": 1,
            "Actual Total Time": 96.4,
            "Shared Hit Blocks": 310,
            "Shared Read Blocks": 920,
            Plans: [
              {
                "Node Type": "Seq Scan",
                "Relation Name": "orders",
                Alias: "o",
                "Startup Cost": 0.0,
                "Total Cost": 6840.0,
                "Plan Rows": 80,
                "Actual Rows": 18400,
                "Actual Loops": 1,
                "Actual Total Time": 54.2,
                Filter:
                  "((o.merchant_id = 4092) AND (o.status = 'settled') AND (o.created_at >= '2026-01-01'))",
                "Rows Removed by Filter": 91600,
                Output: ["o.id", "o.total_cents", "o.created_at"],
                "Shared Hit Blocks": 120,
                "Shared Read Blocks": 780,
              },
              {
                "Node Type": "Index Only Scan",
                "Relation Name": "customers",
                Alias: "c",
                "Index Name": "idx_customers_id_tier",
                "Index Cond": "(c.id = o.customer_id)",
                "Startup Cost": 0.43,
                "Total Cost": 1.12,
                "Plan Rows": 1,
                "Actual Rows": 1,
                "Actual Loops": 18400,
                "Actual Total Time": 0.002,
                "Heap Fetches": 4800,
                "Shared Hit Blocks": 190,
                "Shared Read Blocks": 140,
              },
            ],
          },
        ],
      },
      "Planning Time": 1.84,
      "Execution Time": 144.62,
    },
  ],
  null,
  2
);

const SAMPLE_SQLITE_DDL = `CREATE TABLE shipments (
  id INTEGER PRIMARY KEY,
  warehouse_code TEXT NOT NULL,
  carrier TEXT NOT NULL,
  status TEXT NOT NULL,
  dispatched_at TEXT NOT NULL
);`;

const SAMPLE_SQLITE_SEED = `INSERT INTO shipments (warehouse_code, carrier, status, dispatched_at) VALUES
('ORD-1', 'UPS', 'in_transit', '2026-05-01T10:00:00Z'),
('ORD-1', 'FedEx', 'delivered', '2026-05-02T11:30:00Z'),
('DFW-2', 'UPS', 'in_transit', '2026-05-03T08:15:00Z'),
('SJC-1', 'DHL', 'pending', '2026-05-04T14:45:00Z');`;

const SAMPLE_SQLITE_SQL =
  "SELECT id, carrier, dispatched_at FROM shipments WHERE warehouse_code = 'ORD-1' AND status = 'in_transit' ORDER BY dispatched_at DESC";

export const INITIAL_ANALYSIS: PlanAnalysisResponse = {
  id: "plan_preview",
  name: "Merchant Settled Orders Report",
  engine: "postgres",
  sql: SAMPLE_PG_SQL,
  execution_time_ms: 144.62,
  planning_time_ms: 1.84,
  total_cost: 15210.9,
  total_shared_hits: 620,
  total_shared_reads: 1840,
  created_at: "2026-06-01T12:00:00.000Z",
  root: {
    node_id: "n1",
    node_type: "Sort",
    startup_cost: 14820.4,
    total_cost: 15210.9,
    exclusive_cost: 1100.7,
    plan_rows: 120,
    actual_rows: 18400,
    actual_loops: 1,
    actual_total_time_ms: 142.8,
    exclusive_time_ms: 46.4,
    row_skew: 153.33,
    shared_hit_blocks: 310,
    shared_read_blocks: 920,
    shared_dirtied_blocks: 0,
    temp_read_blocks: 0,
    temp_written_blocks: 0,
    heap_fetches: 0,
    rows_removed_by_filter: 0,
    sort_key: ["o.created_at DESC"],
    sort_method: "external merge",
    sort_space_type: "Disk",
    sort_space_used_kb: 2480,
    output_columns: [],
    children: [
      {
        node_id: "n2",
        node_type: "Nested Loop",
        join_type: "Inner",
        startup_cost: 18.2,
        total_cost: 14110.2,
        exclusive_cost: 7269.08,
        plan_rows: 120,
        actual_rows: 18400,
        actual_loops: 1,
        actual_total_time_ms: 96.4,
        exclusive_time_ms: 5.4,
        row_skew: 153.33,
        shared_hit_blocks: 310,
        shared_read_blocks: 920,
        shared_dirtied_blocks: 0,
        temp_read_blocks: 0,
        temp_written_blocks: 0,
        heap_fetches: 0,
        rows_removed_by_filter: 0,
        sort_key: [],
        sort_space_used_kb: 0,
        output_columns: [],
        children: [
          {
            node_id: "n3",
            node_type: "Seq Scan",
            relation: "orders",
            alias: "o",
            startup_cost: 0,
            total_cost: 6840,
            exclusive_cost: 6840,
            plan_rows: 80,
            actual_rows: 18400,
            actual_loops: 1,
            actual_total_time_ms: 54.2,
            exclusive_time_ms: 54.2,
            row_skew: 230.0,
            shared_hit_blocks: 120,
            shared_read_blocks: 780,
            shared_dirtied_blocks: 0,
            temp_read_blocks: 0,
            temp_written_blocks: 0,
            heap_fetches: 0,
            rows_removed_by_filter: 91600,
            filter_expr:
              "((o.merchant_id = 4092) AND (o.status = 'settled') AND (o.created_at >= '2026-01-01'))",
            sort_key: [],
            sort_space_used_kb: 0,
            output_columns: ["o.id", "o.total_cents", "o.created_at"],
            children: [],
          },
          {
            node_id: "n4",
            node_type: "Index Only Scan",
            relation: "customers",
            alias: "c",
            index_name: "idx_customers_id_tier",
            index_cond: "(c.id = o.customer_id)",
            startup_cost: 0.43,
            total_cost: 1.12,
            exclusive_cost: 1.12,
            plan_rows: 18400,
            actual_rows: 18400,
            actual_loops: 18400,
            actual_total_time_ms: 36.8,
            exclusive_time_ms: 36.8,
            row_skew: 1.0,
            shared_hit_blocks: 190,
            shared_read_blocks: 140,
            shared_dirtied_blocks: 0,
            temp_read_blocks: 0,
            temp_written_blocks: 0,
            heap_fetches: 4800,
            rows_removed_by_filter: 0,
            sort_key: [],
            sort_space_used_kb: 0,
            output_columns: [],
            children: [],
          },
        ],
      },
    ],
  },
  diagnostics: [
    {
      rule_id: "EXTERNAL_DISK_SORT",
      severity: "critical",
      node_id: "n1",
      node_type: "Sort",
      title: "External disk sort spilled 2480 kB",
      summary:
        "Sort used 'external merge' on Disk for keys [o.created_at DESC]. Raise work_mem or add an ESR index matching the ORDER BY prefix.",
      metric_label: "Disk spill",
      metric_value: "2480 kB",
    },
    {
      rule_id: "CARDINALITY_SKEW",
      severity: "critical",
      node_id: "n3",
      node_type: "Seq Scan",
      relation: "orders",
      title: "Cardinality underestimated by 230.0x on orders",
      summary:
        "Planner estimated 80 rows but observed 18400 rows. Stale ANALYZE statistics or correlated predicates often trigger suboptimal join choices.",
      metric_label: "Row skew",
      metric_value: "230.0x",
    },
    {
      rule_id: "SEQ_SCAN_FILTER",
      severity: "critical",
      node_id: "n3",
      node_type: "Seq Scan",
      relation: "orders",
      title: "Sequential scan with selective filter on orders",
      summary:
        "Scanned 110000 rows and discarded 91600 via filter. A composite B-tree index can convert this into an Index Scan.",
      metric_label: "Rows filtered",
      metric_value: "91600",
    },
    {
      rule_id: "NESTED_LOOP_AMPLIFICATION",
      severity: "critical",
      node_id: "n2",
      node_type: "Nested Loop",
      title: "Nested Loop amplified inner execution to 18400 loops",
      summary:
        "Inner subtree executed 18400 times producing 18400 joined rows. Verify join selectivity statistics or prefer a Hash Join / Merge Join.",
      metric_label: "Inner loops",
      metric_value: "18400x",
    },
  ],
  recommendations: [
    {
      id: "rec-orders-1",
      table: "orders",
      equality_columns: ["merchant_id", "status"],
      sort_columns: ["created_at"],
      range_columns: [],
      include_columns: ["id", "total_cents"],
      key_columns: ["merchant_id", "status", "created_at"],
      ddl: "CREATE INDEX CONCURRENTLY idx_orders_merchant_id_status_created_at ON orders (merchant_id, status, created_at) INCLUDE (id, total_cents);",
      rationale:
        "ESR order: Equality (merchant_id, status) -> Sort (created_at) -> Include (id, total_cents); eliminates sequential table scan; removes external disk sort.",
      estimated_impact: "High",
      score: 99,
      covered_by_existing: false,
    },
  ],
};

export default function App() {
  return (
    <div className="app-shell">
      <header className="topbar">
        <h1>QueryPulse</h1>
      </header>
      <main className="main-content">
        <PlanTreeCanvas
          root={INITIAL_ANALYSIS.root}
          executionTimeMs={INITIAL_ANALYSIS.execution_time_ms}
          selectedNodeId={INITIAL_ANALYSIS.root.node_id}
          diagnostics={INITIAL_ANALYSIS.diagnostics}
          onSelectNode={() => {}}
        />
      </main>
    </div>
  );
}
