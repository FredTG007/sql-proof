from __future__ import annotations

from pathlib import Path

import pytest

from sql_pdd.schema import schema_from_dict

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"

RICH_SCHEMA = {
    "tables": {
        "customers": {
            "columns": {
                "customer_id": {"type": "INTEGER", "nullable": False},
                "email": {"type": "VARCHAR"},
                "signup_date": {"type": "DATE"},
                "lifetime_value": {"type": "DECIMAL(12,2)"},
            },
            "primary_key": ["customer_id"],
        },
        "orders": {
            "columns": {
                "order_id": {"type": "INTEGER", "nullable": False},
                "customer_id": {"type": "INTEGER"},
                "status": {"type": "VARCHAR"},
                "ordered_at": {"type": "TIMESTAMP"},
                "amount": {"type": "DECIMAL(12,2)"},
            },
            "primary_key": ["order_id"],
            "foreign_keys": {"customer_id": "customers.customer_id"},
        },
        "segments": {
            "columns": {
                "customer_id": {"type": "INTEGER"},
                "segment": {"type": "VARCHAR"},
            },
            "foreign_keys": {"customer_id": "customers.customer_id"},
        },
    },
    "output_grain": ["order_id"],
}


@pytest.fixture
def rich_schema():
    return schema_from_dict(RICH_SCHEMA)


@pytest.fixture
def examples() -> Path:
    return EXAMPLES
