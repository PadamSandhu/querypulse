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


