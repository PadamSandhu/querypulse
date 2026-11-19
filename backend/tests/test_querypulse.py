import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient
from backend.app.diagnostics import analyze_diagnostics
from backend.app.index_advisor import recommend_indexes
from backend.app.main import create_app
from backend.app.models import ColumnDef, ExistingIndexDef, SchemaSnapshotInput, TableSchema
from backend.app.plan_diff import compare_plans
from backend.app.plan_parser import parse_postgres_plan, parse_sqlite_plan
from backend.app.schema_drift import diff_schemas


def _sample_pg_plan() -> list[dict]:
    return [
        {
            "Plan": {
                "Node Type": "Sort",
                "Startup Cost": 9200.0,
                "Total Cost": 9850.5,
                "Plan Rows": 100,
                "Actual Rows": 15000,
                "Actual Loops": 1,
                "Actual Total Time": 118.4,
                "Sort Key": ["o.created_at DESC"],
                "Sort Method": "external merge",
                "Sort Space Type": "Disk",
                "Sort Space Used": 3200,
                "Shared Hit Blocks": 250,
                "Shared Read Blocks": 840,
                "Plans": [
                    {
                        "Node Type": "Nested Loop",
                        "Join Type": "Inner",
                        "Startup Cost": 12.0,
                        "Total Cost": 8600.0,
                        "Plan Rows": 100,
                        "Actual Rows": 15000,
                        "Actual Loops": 1,
                        "Actual Total Time": 74.2,
                        "Shared Hit Blocks": 250,
                        "Shared Read Blocks": 840,
                        "Plans": [
                            {
                                "Node Type": "Seq Scan",
                                "Relation Name": "orders",
                                "Alias": "o",
                                "Startup Cost": 0.0,
                                "Total Cost": 5400.0,
                                "Plan Rows": 50,
                                "Actual Rows": 15000,
                                "Actual Loops": 1,
                                "Actual Total Time": 48.0,
                                "Filter": "((o.tenant_id = 88) AND (o.status = 'settled') AND (o.created_at >= '2026-03-01'))",
                                "Rows Removed by Filter": 85000,
                                "Output": ["o.id", "o.total_cents", "o.created_at"],
                                "Shared Hit Blocks": 100,
                                "Shared Read Blocks": 700,
                            },
                            {
                                "Node Type": "Index Only Scan",
                                "Relation Name": "customers",
                                "Alias": "c",
                                "Index Name": "idx_customers_pk",
                                "Index Cond": "(c.id = o.customer_id)",
                                "Startup Cost": 0.43,
                                "Total Cost": 1.25,
                                "Plan Rows": 1,
                                "Actual Rows": 1,
                                "Actual Loops": 15000,
                                "Actual Total Time": 0.001,
                                "Heap Fetches": 4200,
                                "Shared Hit Blocks": 150,
                                "Shared Read Blocks": 140,
                            },
                        ],
                    }
                ],
            },
            "Planning Time": 1.45,
            "Execution Time": 120.1,
        }
    ]


def test_postgres_plan_parser_metrics_and_exclusive_time() -> None:
    parsed = parse_postgres_plan(_sample_pg_plan())
    assert parsed.execution_time_ms == 120.1
    assert parsed.planning_time_ms == 1.45
    assert parsed.total_cost == 9850.5
    assert parsed.total_shared_hits == 250 + 250 + 100 + 150
    assert parsed.root.node_type == "Sort"
    assert round(parsed.root.exclusive_time_ms, 1) == 44.2
    nested = parsed.root.children[0]
    assert nested.node_type == "Nested Loop"
    seq_scan = nested.children[0]
    assert seq_scan.relation == "orders"
    assert seq_scan.row_skew == 300.0
    idx_scan = nested.children[1]
    assert idx_scan.actual_loops == 15000
    assert idx_scan.actual_rows == 15000


def test_postgres_parser_accepts_json_string_and_rejects_empty() -> None:
    import json

    parsed = parse_postgres_plan(json.dumps(_sample_pg_plan()[0]))
    assert parsed.root.node_type == "Sort"
    try:
        parse_postgres_plan("{}")
        assert False, "Expected ValueError"
    except ValueError as exc:
        assert "Plan" in str(exc)


def test_sqlite_live_explain_query_plan_seq_and_index() -> None:
    ddl = """
    CREATE TABLE invoices (
        id INTEGER PRIMARY KEY,
        org_id INTEGER NOT NULL,
        status TEXT NOT NULL,
        issued_at TEXT NOT NULL,
        amount_cents INTEGER NOT NULL
    );
    """
    seed = "\n".join(
        f"INSERT INTO invoices (org_id, status, issued_at, amount_cents) VALUES ({i % 5}, 'open', '2026-04-0{(i % 9) + 1}', {1000 + i});"
        for i in range(40)
    )
    sql = "SELECT id, amount_cents FROM invoices WHERE org_id = 2 AND status = 'open' ORDER BY issued_at DESC"
    parsed_seq = parse_sqlite_plan(sql=sql, sqlite_ddl=ddl, sqlite_seed_sql=seed)
    assert parsed_seq.root.node_type in ("Sort", "Seq Scan")
    findings = analyze_diagnostics(parsed_seq.root, engine="sqlite", sql=sql)
    assert any(f.rule_id == "SEQ_SCAN_FILTER" for f in findings)

    ddl_indexed = ddl + "CREATE INDEX idx_invoices_org_status_issued ON invoices(org_id, status, issued_at);"
    parsed_idx = parse_sqlite_plan(sql=sql, sqlite_ddl=ddl_indexed, sqlite_seed_sql=seed)
    assert parsed_idx.root.node_type in ("Index Scan", "Index Only Scan")


def test_sqlite_invalid_sql_raises_value_error() -> None:
    try:
        parse_sqlite_plan("SELECT * FROM nonexistent_ledger")
        assert False, "Expected ValueError"
    except ValueError as exc:
        assert "SQLite" in str(exc)


def test_diagnostics_detects_all_five_hotspot_rules() -> None:
    parsed = parse_postgres_plan(_sample_pg_plan())
    findings = analyze_diagnostics(parsed.root, engine="postgres")
    rule_ids = {f.rule_id for f in findings}
    assert "CARDINALITY_SKEW" in rule_ids
    assert "SEQ_SCAN_FILTER" in rule_ids
    assert "EXTERNAL_DISK_SORT" in rule_ids
    assert "NESTED_LOOP_AMPLIFICATION" in rule_ids
    assert "HEAP_FETCH_HEAVY" in rule_ids


def test_diagnostics_overestimation_skew_triggers_warning() -> None:
    plan = {
        "Plan": {
            "Node Type": "Index Scan",
            "Relation Name": "sessions",
            "Index Name": "idx_sessions_user",
            "Total Cost": 420.0,
            "Plan Rows": 1000,
            "Actual Rows": 5,
            "Actual Loops": 1,
            "Actual Total Time": 1.2,
        }
    }
    parsed = parse_postgres_plan(plan)
    findings = analyze_diagnostics(parsed.root)
    assert any(f.rule_id == "CARDINALITY_SKEW" and f.severity == "critical" for f in findings)


def test_index_advisor_esr_ordering_and_include() -> None:
    parsed = parse_postgres_plan(_sample_pg_plan())
    sql = (
        "SELECT o.id, o.total_cents, o.created_at "
        "FROM orders o "
        "WHERE o.tenant_id = 88 AND o.status = 'settled' AND o.created_at >= '2026-03-01' "
        "ORDER BY o.created_at DESC"
    )
    recs = recommend_indexes(parsed.root, sql=sql)
    orders_rec = next(r for r in recs if r.table == "orders")
    assert orders_rec.equality_columns == ["tenant_id", "status"]
    assert orders_rec.sort_columns == ["created_at"]
    assert orders_rec.key_columns == ["tenant_id", "status", "created_at"]
    assert "total_cents" in orders_rec.include_columns
    assert orders_rec.ddl.startswith("CREATE INDEX CONCURRENTLY idx_orders_tenant_id_status_created_at ON orders (tenant_id, status, created_at)")
    assert "INCLUDE (" in orders_rec.ddl


def test_index_advisor_esr_distinct_sort_and_range() -> None:
    plan = {
        "Plan": {
            "Node Type": "Sort",
            "Sort Key": ["total_cents DESC"],
            "Total Cost": 500.0,
            "Plan Rows": 50,
            "Actual Rows": 200,
            "Actual Total Time": 15.0,
            "Plans": [
                {
                    "Node Type": "Seq Scan",
                    "Relation Name": "payments",
                    "Total Cost": 300.0,
                    "Plan Rows": 50,
                    "Actual Rows": 200,
                    "Rows Removed by Filter": 9000,
                    "Filter": "((region = 'us-east') AND (created_at >= '2026-02-01'))",
                    "Output": ["id", "total_cents"],
                }
            ],
        }
    }
    sql = "SELECT id, total_cents FROM payments WHERE region = 'us-east' AND created_at >= '2026-02-01' ORDER BY total_cents DESC"
    parsed = parse_postgres_plan(plan)
    recs = recommend_indexes(parsed.root, sql=sql)
    assert len(recs) == 1
    assert recs[0].key_columns == ["region", "total_cents", "created_at"]


def test_index_advisor_deduplicates_prefix_covered_indexes() -> None:
    parsed = parse_postgres_plan(_sample_pg_plan())
    sql = (
        "SELECT o.id, o.total_cents, o.created_at "
        "FROM orders o "
        "WHERE o.tenant_id = 88 AND o.status = 'settled' AND o.created_at >= '2026-03-01' "
        "ORDER BY o.created_at DESC"
    )
    existing = [
        ExistingIndexDef(
            name="idx_orders_covering_existing",
            table="orders",
            columns=["tenant_id", "status", "created_at", "customer_id"],
            include_columns=["id", "total_cents"],
        )
    ]
    recs = recommend_indexes(parsed.root, sql=sql, existing_indexes=existing)
    assert all(r.table != "orders" for r in recs)


def test_schema_drift_detects_narrowing_nullable_dropped_index_and_missing_fk() -> None:
    baseline = SchemaSnapshotInput(
        label="v1",
        engine="postgres",
        tables=[
            TableSchema(
                name="shipments",
                columns=[
                    ColumnDef(name="id", data_type="bigint", nullable=False),
                    ColumnDef(name="order_id", data_type="bigint", nullable=False, references_table="orders", references_column="id"),
                    ColumnDef(name="tracking_code", data_type="varchar(128)", nullable=True),
                    ColumnDef(name="weight_grams", data_type="bigint", nullable=False),
                ],
                indexes=[
                    ExistingIndexDef(name="idx_shipments_order_id", table="shipments", columns=["order_id"]),
                    ExistingIndexDef(name="idx_shipments_tracking", table="shipments", columns=["tracking_code"]),
                ],
            )
        ],
    )
    candidate = SchemaSnapshotInput(
        label="v2",
        engine="postgres",
        tables=[
            TableSchema(
                name="shipments",
                columns=[
                    ColumnDef(name="id", data_type="bigint", nullable=False),
                    ColumnDef(name="order_id", data_type="bigint", nullable=False, references_table="orders", references_column="id"),
                    ColumnDef(name="tracking_code", data_type="varchar(64)", nullable=False),
                    ColumnDef(name="weight_grams", data_type="integer", nullable=False),
                ],
                indexes=[
                    ExistingIndexDef(name="idx_shipments_tracking", table="shipments", columns=["tracking_code"], unique=True),
                ],
            )
        ],
    )
    report = diff_schemas(baseline, candidate)
    categories = {item.category for item in report.items}
    assert "index_dropped" in categories
    assert "index_modified" in categories
    assert "column_narrowed" in categories
    assert "nullable_changed" in categories
    assert "missing_fk_index" in categories
    assert report.breaking_count >= 3


def test_schema_drift_widening_is_info() -> None:
    baseline = SchemaSnapshotInput(
        label="a",
        tables=[TableSchema(name="webhooks", columns=[ColumnDef(name="payload", data_type="varchar(256)")])],
    )
    candidate = SchemaSnapshotInput(
        label="b",
        tables=[TableSchema(name="webhooks", columns=[ColumnDef(name="payload", data_type="text")])],
    )
    report = diff_schemas(baseline, candidate)
    assert report.breaking_count == 0
    assert report.items[0].category == "column_widened"
    assert report.items[0].severity == "info"


def test_plan_diff_detects_scan_regression_and_buffer_spike() -> None:
    baseline = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Index Scan",
                "Relation Name": "orders",
                "Index Name": "idx_orders_status",
                "Total Cost": 42.5,
                "Plan Rows": 120,
                "Actual Rows": 115,
                "Actual Total Time": 1.8,
                "Shared Hit Blocks": 90,
                "Shared Read Blocks": 4,
            },
            "Execution Time": 1.9,
        }
    )
    candidate = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Seq Scan",
                "Relation Name": "orders",
                "Total Cost": 4890.0,
                "Plan Rows": 120,
                "Actual Rows": 115,
                "Actual Total Time": 58.4,
                "Shared Hit Blocks": 120,
                "Shared Read Blocks": 780,
            },
            "Execution Time": 59.1,
        }
    )
    report = compare_plans(
        baseline.root,
        candidate.root,
        baseline.execution_time_ms,
        candidate.execution_time_ms,
        baseline.total_shared_reads,
        candidate.total_shared_reads,
    )
    assert report.cost_delta > 4800
    assert report.buffer_reads_delta == 776
    assert report.scan_transitions[0].regression is True
    assert report.scan_transitions[0].baseline_node_type == "Index Scan"
    assert report.scan_transitions[0].candidate_node_type == "Seq Scan"
    assert any("Scan regression on orders" in r for r in report.regressions)


def test_api_end_to_end_routes(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "test_qp.db"))
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    analyze_pg = client.post(
        "/api/plans/analyze",
        json={
            "name": "Orders Tenant Report",
            "engine": "postgres",
            "sql": "SELECT o.id, o.total_cents FROM orders o WHERE o.tenant_id = 88 AND o.status = 'settled' ORDER BY o.created_at DESC",
            "plan_json": _sample_pg_plan(),
        },
    )
    assert analyze_pg.status_code == 200
    pg_data = analyze_pg.json()
    assert pg_data["id"].startswith("plan_")
    assert len(pg_data["diagnostics"]) >= 4
    assert len(pg_data["recommendations"]) >= 1

    analyze_sqlite = client.post(
        "/api/plans/analyze",
        json={
            "name": "SQLite Shipments Scan",
            "engine": "sqlite",
            "sql": "SELECT id, carrier FROM shipments WHERE status = 'pending' ORDER BY created_at",
            "sqlite_ddl": "CREATE TABLE shipments (id INTEGER PRIMARY KEY, status TEXT, carrier TEXT, created_at TEXT);",
            "sqlite_seed_sql": "INSERT INTO shipments VALUES (1, 'pending', 'UPS', '2026-05-01');",
        },
    )
    assert analyze_sqlite.status_code == 200
    sqlite_data = analyze_sqlite.json()
    assert sqlite_data["engine"] == "sqlite"

    listed = client.get("/api/plans")
    assert listed.status_code == 200
    assert len(listed.json()) == 2

    fetched = client.get(f"/api/plans/{pg_data['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Orders Tenant Report"

    missing = client.get("/api/plans/plan_does_not_exist")
    assert missing.status_code == 404

    compared = client.post(
        "/api/plans/compare",
        json={
            "baseline_plan_id": sqlite_data["id"],
            "candidate_plan_id": pg_data["id"],
        },
    )
    assert compared.status_code == 200
    assert compared.json()["cost_delta"] > 0

    snap1 = client.post(
        "/api/schema/snapshots",
        json={
            "label": "v1",
            "engine": "postgres",
            "tables": [
                {
                    "name": "accounts",
                    "columns": [{"name": "id", "data_type": "bigint", "nullable": False}],
                    "indexes": [{"name": "idx_accounts_id", "table": "accounts", "columns": ["id"]}],
                }
            ],
        },
    )
    snap2 = client.post(
        "/api/schema/snapshots",
        json={
            "label": "v2",
            "engine": "postgres",
            "tables": [
                {
                    "name": "accounts",
                    "columns": [{"name": "id", "data_type": "integer", "nullable": False}],
                    "indexes": [],
                }
            ],
        },
    )
    assert snap1.status_code == 200 and snap2.status_code == 200

    diff_resp = client.post(
        "/api/schema/diff",
        json={
            "baseline_snapshot_id": snap1.json()["id"],
            "candidate_snapshot_id": snap2.json()["id"],
        },
    )
    assert diff_resp.status_code == 200
    diff_body = diff_resp.json()
    assert diff_body["breaking_count"] == 2
    assert {item["category"] for item in diff_body["items"]} == {"column_narrowed", "index_dropped"}


def test_api_bad_requests_return_400(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "bad_qp.db"))
    client = TestClient(app)

    resp1 = client.post("/api/plans/analyze", json={"name": "Bad PG", "engine": "postgres", "plan_json": "{bad"})
    assert resp1.status_code == 400

    resp2 = client.post("/api/plans/analyze", json={"name": "Bad SQLite", "engine": "sqlite", "sql": "SELECT * FROM missing_tbl"})
    assert resp2.status_code == 400


def test_postgres_hash_join_and_bitmap_heap_parsing() -> None:
    plan = {
        "Plan": {
            "Node Type": "Hash Join",
            "Join Type": "Inner",
            "Hash Cond": "(o.customer_id = c.id)",
            "Startup Cost": 120.0,
            "Total Cost": 680.5,
            "Plan Rows": 400,
            "Actual Rows": 395,
            "Actual Total Time": 12.6,
            "Plans": [
                {
                    "Node Type": "Bitmap Heap Scan",
                    "Relation Name": "orders",
                    "Alias": "o",
                    "Total Cost": 340.0,
                    "Plan Rows": 400,
                    "Actual Rows": 395,
                    "Actual Total Time": 6.1,
                    "Shared Hit Blocks": 80,
                    "Shared Read Blocks": 20,
                    "Plans": [
                        {
                            "Node Type": "Bitmap Index Scan",
                            "Index Name": "idx_orders_status",
                            "Total Cost": 18.0,
                            "Plan Rows": 400,
                            "Actual Rows": 410,
                            "Actual Total Time": 0.9,
                        }
                    ],
                },
                {
                    "Node Type": "Hash",
                    "Total Cost": 110.0,
                    "Plan Rows": 200,
                    "Actual Rows": 200,
                    "Actual Total Time": 2.4,
                    "Plans": [
                        {
                            "Node Type": "Seq Scan",
                            "Relation Name": "customers",
                            "Alias": "c",
                            "Total Cost": 95.0,
                            "Plan Rows": 200,
                            "Actual Rows": 200,
                            "Actual Total Time": 1.6,
                        }
                    ],
                },
            ],
        }
    }
    parsed = parse_postgres_plan(plan)
    assert parsed.root.node_type == "Hash Join"
    assert parsed.root.hash_cond == "(o.customer_id = c.id)"
    assert parsed.root.children[0].node_type == "Bitmap Heap Scan"
    assert round(parsed.root.exclusive_time_ms, 1) == 4.1


def test_postgres_zero_plan_rows_skew_guard() -> None:
    parsed = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Seq Scan",
                "Relation Name": "audit_events",
                "Total Cost": 22.0,
                "Plan Rows": 0,
                "Actual Rows": 12,
                "Actual Total Time": 0.4,
            }
        }
    )
    assert parsed.root.row_skew == 12.0


def test_sqlite_covering_index_and_temp_btree_detection() -> None:
    ddl = """
    CREATE TABLE settlements (
        id INTEGER PRIMARY KEY,
        merchant_id INTEGER NOT NULL,
        currency TEXT NOT NULL,
        settled_at TEXT NOT NULL
    );
    CREATE INDEX idx_settlements_covering ON settlements(merchant_id, currency, settled_at);
    """
    seed = "INSERT INTO settlements VALUES (1, 10, 'USD', '2026-06-01');"
    covered = parse_sqlite_plan(
        sql="SELECT currency, settled_at FROM settlements WHERE merchant_id = 10 ORDER BY currency, settled_at",
        sqlite_ddl=ddl,
        sqlite_seed_sql=seed,
    )
    assert covered.root.node_type == "Index Only Scan"
    assert covered.root.index_name == "idx_settlements_covering"

    temp_sort = parse_sqlite_plan(
        sql="SELECT id, settled_at FROM settlements WHERE currency = 'USD' ORDER BY settled_at DESC",
        sqlite_ddl=ddl,
        sqlite_seed_sql=seed,
    )
    assert temp_sort.root.node_type == "Sort"
    assert temp_sort.root.sort_method == "temp B-tree"


def test_diagnostics_healthy_index_only_scan_is_clean() -> None:
    parsed = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Index Only Scan",
                "Relation Name": "customers",
                "Index Name": "idx_customers_email",
                "Total Cost": 8.4,
                "Plan Rows": 10,
                "Actual Rows": 12,
                "Actual Loops": 1,
                "Actual Total Time": 0.12,
                "Heap Fetches": 0,
                "Shared Hit Blocks": 4,
                "Shared Read Blocks": 0,
            }
        }
    )
    findings = analyze_diagnostics(parsed.root)
    assert findings == []


def test_diagnostics_nested_loop_below_threshold_does_not_trigger() -> None:
    parsed = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Nested Loop",
                "Total Cost": 24.0,
                "Plan Rows": 15,
                "Actual Rows": 15,
                "Actual Total Time": 0.9,
                "Plans": [
                    {"Node Type": "Index Scan", "Relation Name": "orders", "Actual Rows": 15, "Plan Rows": 15, "Actual Loops": 1, "Actual Total Time": 0.3},
                    {"Node Type": "Index Scan", "Relation Name": "customers", "Actual Rows": 1, "Plan Rows": 1, "Actual Loops": 15, "Actual Total Time": 0.02},
                ],
            }
        }
    )
    findings = analyze_diagnostics(parsed.root)
    assert all(f.rule_id != "NESTED_LOOP_AMPLIFICATION" for f in findings)


def test_index_advisor_join_hash_cond_and_multi_table_recommendations() -> None:
    parsed = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Hash Join",
                "Hash Cond": "(l.batch_id = b.id)",
                "Total Cost": 1200.0,
                "Plan Rows": 300,
                "Actual Rows": 300,
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "ledger_entries",
                        "Alias": "l",
                        "Total Cost": 900.0,
                        "Plan Rows": 300,
                        "Actual Rows": 300,
                        "Rows Removed by Filter": 12000,
                        "Filter": "(l.currency = 'EUR')",
                    },
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "batches",
                        "Alias": "b",
                        "Total Cost": 180.0,
                        "Plan Rows": 50,
                        "Actual Rows": 50,
                        "Rows Removed by Filter": 400,
                        "Filter": "(b.state = 'closed')",
                    },
                ],
            }
        }
    )
    sql = "SELECT l.id, l.amount_cents FROM ledger_entries l JOIN batches b ON l.batch_id = b.id WHERE l.currency = 'EUR' AND b.state = 'closed'"
    recs = recommend_indexes(parsed.root, sql=sql)
    tables = {r.table for r in recs}
    assert "ledger_entries" in tables
    assert "batches" in tables
    ledger_rec = next(r for r in recs if r.table == "ledger_entries")
    assert "currency" in ledger_rec.equality_columns
    assert "batch_id" in ledger_rec.equality_columns


def test_schema_drift_tables_and_columns_added_dropped() -> None:
    baseline = SchemaSnapshotInput(
        label="v1",
        tables=[
            TableSchema(name="legacy_tokens", columns=[ColumnDef(name="id", data_type="bigint")]),
            TableSchema(
                name="invoices",
                columns=[
                    ColumnDef(name="id", data_type="bigint"),
                    ColumnDef(name="notes", data_type="text"),
                ],
            ),
        ],
    )
    candidate = SchemaSnapshotInput(
        label="v2",
        tables=[
            TableSchema(
                name="invoices",
                columns=[
                    ColumnDef(name="id", data_type="bigint"),
                    ColumnDef(name="tax_region", data_type="varchar(16)"),
                ],
            ),
            TableSchema(name="refunds", columns=[ColumnDef(name="id", data_type="bigint")]),
        ],
    )
    report = diff_schemas(baseline, candidate)
    cats = {item.category for item in report.items}
    assert cats == {"table_dropped", "table_added", "column_dropped", "column_added"}


def test_plan_diff_detects_improvements_and_disk_sort_removal() -> None:
    baseline = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Sort",
                "Sort Method": "external merge",
                "Sort Space Type": "Disk",
                "Sort Space Used": 1800,
                "Total Cost": 6200.0,
                "Plan Rows": 400,
                "Actual Rows": 400,
                "Actual Total Time": 88.0,
                "Shared Read Blocks": 600,
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "invoices",
                        "Total Cost": 5400.0,
                        "Plan Rows": 400,
                        "Actual Rows": 400,
                        "Actual Total Time": 45.0,
                    }
                ],
            },
            "Execution Time": 90.0,
        }
    )
    candidate = parse_postgres_plan(
        {
            "Plan": {
                "Node Type": "Index Only Scan",
                "Relation Name": "invoices",
                "Index Name": "idx_invoices_esr",
                "Total Cost": 28.0,
                "Plan Rows": 400,
                "Actual Rows": 400,
                "Actual Total Time": 1.4,
                "Shared Read Blocks": 2,
            },
            "Execution Time": 1.5,
        }
    )
    report = compare_plans(
        baseline.root,
        candidate.root,
        baseline.execution_time_ms,
        candidate.execution_time_ms,
        baseline.total_shared_reads,
        candidate.total_shared_reads,
    )
    assert report.cost_delta < 0
    assert report.buffer_reads_delta == -598
    assert report.scan_transitions[0].regression is False
    assert any("eliminated external disk sort" in msg for msg in report.improvements)


def test_api_inline_compare_schema_list_and_missing_ids(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "inline_qp.db"))
    client = TestClient(app)

    inline_compare = client.post(
        "/api/plans/compare",
        json={
            "baseline_plan_json": _sample_pg_plan(),
            "candidate_plan_json": {
                "Plan": {
                    "Node Type": "Index Scan",
                    "Relation Name": "orders",
                    "Total Cost": 45.0,
                    "Actual Total Time": 1.2,
                    "Plan Rows": 100,
                    "Actual Rows": 105,
                },
                "Execution Time": 1.3,
            },
        },
    )
    assert inline_compare.status_code == 200
    assert inline_compare.json()["cost_delta"] < 0

    missing_compare = client.post(
        "/api/plans/compare",
        json={"baseline_plan_id": "plan_missing", "candidate_plan_id": "plan_missing_2"},
    )
    assert missing_compare.status_code == 404

    snap_list = client.get("/api/schema/snapshots")
    assert snap_list.status_code == 200
    assert snap_list.json() == []

