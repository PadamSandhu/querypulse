import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from backend.app.main import create_app


SAMPLE_POSTGRES_PLAN = [
    {
        "Plan": {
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
            "Plans": [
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
                    "Plans": [
                        {
                            "Node Type": "Seq Scan",
                            "Relation Name": "orders",
                            "Alias": "o",
                            "Startup Cost": 0.0,
                            "Total Cost": 6840.0,
                            "Plan Rows": 80,
                            "Actual Rows": 18400,
                            "Actual Loops": 1,
                            "Actual Total Time": 54.2,
                            "Filter": "((o.merchant_id = 4092) AND (o.status = 'settled') AND (o.created_at >= '2026-01-01'))",
                            "Rows Removed by Filter": 91600,
                            "Output": ["o.id", "o.total_cents", "o.created_at"],
                            "Shared Hit Blocks": 120,
                            "Shared Read Blocks": 780,
                        },
                        {
                            "Node Type": "Index Only Scan",
                            "Relation Name": "customers",
                            "Alias": "c",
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
                }
            ],
        },
        "Planning Time": 1.84,
        "Execution Time": 144.62,
    }
]

SAMPLE_SQL = (
    "SELECT o.id, o.total_cents, o.created_at, c.tier "
    "FROM orders o JOIN customers c ON c.id = o.customer_id "
    "WHERE o.merchant_id = 4092 AND o.status = 'settled' AND o.created_at >= '2026-01-01' "
    "ORDER BY o.created_at DESC"
)

SAMPLE_SQLITE_DDL = """
CREATE TABLE shipments (
    id INTEGER PRIMARY KEY,
    warehouse_code TEXT NOT NULL,
    carrier TEXT NOT NULL,
    status TEXT NOT NULL,
    dispatched_at TEXT NOT NULL
);
"""

SAMPLE_SQLITE_SEED = """
INSERT INTO shipments (warehouse_code, carrier, status, dispatched_at) VALUES
('ORD-1', 'UPS', 'in_transit', '2026-05-01T10:00:00Z'),
('ORD-1', 'FedEx', 'delivered', '2026-05-02T11:30:00Z'),
('DFW-2', 'UPS', 'in_transit', '2026-05-03T08:15:00Z'),
('SJC-1', 'DHL', 'pending', '2026-05-04T14:45:00Z');
"""


def main() -> None:
    db_path = os.environ.get("QUERYPULSE_DB_PATH", "querypulse.db")
    app = create_app(db_path)
    client = TestClient(app)

    pg_resp = client.post(
        "/api/plans/analyze",
        json={
            "name": "Merchant Settled Orders Report",
            "engine": "postgres",
            "sql": SAMPLE_SQL,
            "plan_json": SAMPLE_POSTGRES_PLAN,
        },
    )
    pg_resp.raise_for_status()

    sqlite_resp = client.post(
        "/api/plans/analyze",
        json={
            "name": "Warehouse In-Transit Shipments (SQLite)",
            "engine": "sqlite",
            "sql": "SELECT id, carrier, dispatched_at FROM shipments WHERE warehouse_code = 'ORD-1' AND status = 'in_transit' ORDER BY dispatched_at DESC",
            "sqlite_ddl": SAMPLE_SQLITE_DDL,
            "sqlite_seed_sql": SAMPLE_SQLITE_SEED,
        },
    )
    sqlite_resp.raise_for_status()

    v1 = client.post(
        "/api/schema/snapshots",
        json={
            "label": "ledger-v1.4.0",
            "engine": "postgres",
            "tables": [
                {
                    "name": "ledger_entries",
                    "columns": [
                        {"name": "id", "data_type": "bigint", "nullable": False},
                        {"name": "account_id", "data_type": "bigint", "nullable": False, "references_table": "accounts", "references_column": "id"},
                        {"name": "reference_code", "data_type": "varchar(128)", "nullable": True},
                        {"name": "amount_cents", "data_type": "bigint", "nullable": False},
                    ],
                    "indexes": [
                        {"name": "idx_ledger_account_created", "table": "ledger_entries", "columns": ["account_id", "id"]},
                        {"name": "idx_ledger_ref_code", "table": "ledger_entries", "columns": ["reference_code"]},
                    ],
                }
            ],
        },
    )
    v1.raise_for_status()

    v2 = client.post(
        "/api/schema/snapshots",
        json={
            "label": "ledger-v1.5.0-rc1",
            "engine": "postgres",
            "tables": [
                {
                    "name": "ledger_entries",
                    "columns": [
                        {"name": "id", "data_type": "bigint", "nullable": False},
                        {"name": "account_id", "data_type": "bigint", "nullable": False, "references_table": "accounts", "references_column": "id"},
                        {"name": "reference_code", "data_type": "varchar(64)", "nullable": False},
                        {"name": "amount_cents", "data_type": "integer", "nullable": False},
                    ],
                    "indexes": [],
                }
            ],
        },
    )
    v2.raise_for_status()
    print(f"Seeded plans ({pg_resp.json()['id']}, {sqlite_resp.json()['id']}) and snapshots ({v1.json()['id']}, {v2.json()['id']})")


if __name__ == "__main__":
    main()
