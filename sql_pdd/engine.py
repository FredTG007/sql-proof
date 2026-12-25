"""DuckDB execution of queries against generated databases."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import duckdb

from .schema import Schema

Database = dict  # table name -> list[tuple]


class QueryError(RuntimeError):
    pass


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


_SHARED: duckdb.DuckDBPyConnection | None = None


def _shared_connection() -> duckdb.DuckDBPyConnection:
    """One in-memory DuckDB per process, wiped between trials (connect() costs ~20ms)."""
    global _SHARED
    if _SHARED is None:
        _SHARED = duckdb.connect(database=":memory:")
    con = _SHARED
    for (name,) in con.execute("SELECT table_name FROM duckdb_tables() WHERE database_name = current_database()").fetchall():
        con.execute(f"DROP TABLE IF EXISTS {_q(name)}")
    for (name,) in con.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal AND database_name = current_database()").fetchall():
        con.execute(f"DROP VIEW IF EXISTS {_q(name)}")
    return con


def build_connection(schema: Schema, db: Database, shared: bool = False) -> duckdb.DuckDBPyConnection:
    con = _shared_connection() if shared else duckdb.connect(database=":memory:")
    for tname, table in schema.tables.items():
        cols = ", ".join(f"{_q(c.name)} {c.duck_type}" for c in table.columns)
        con.execute(f"CREATE TABLE {_q(tname)} ({cols})")
        rows = db.get(tname, [])
        if rows:
            ph = ", ".join("?" for _ in table.columns)
            con.executemany(f"INSERT INTO {_q(tname)} VALUES ({ph})", [list(r) for r in rows])
    return con


def run_query(con: duckdb.DuckDBPyConnection, sql: str) -> QueryResult:
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = [tuple(r) for r in cur.fetchall()]
        return QueryResult(columns=cols, rows=rows)
    except duckdb.Error as e:  # runtime / binder errors
        return QueryResult(columns=[], rows=[], error=f"{type(e).__name__}: {e}")


def run_pair(schema: Schema, db: Database, old_sql: str, new_sql: str) -> tuple[QueryResult, QueryResult]:
    con = build_connection(schema, db, shared=True)
    return run_query(con, old_sql), run_query(con, new_sql)


def engine_versions() -> dict[str, Any]:
    import platform

    import sqlglot

    return {
        "duckdb": duckdb.__version__,
        "sqlglot": getattr(sqlglot, "__version__", "unknown"),
        "python": platform.python_version(),
    }
