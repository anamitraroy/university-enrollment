"""Idempotent load into Postgres.

Each run is one transaction under an advisory lock, so concurrent runs serialize and a failed
run leaves the database unchanged. Rows are bulk-copied into a temp table and upserted on the
primary key; unchanged rows are not rewritten. Re-running the same file reports 0 inserts and
0 updates. Rows missing from a newer file are reported, not deleted (children may reference them).

A partial load (one data type) runs the whole pipeline inside the same transaction and lock, after
reading the stored tables, so the rows it is validated against can't change before it commits.
"""

import json
from datetime import datetime
from typing import Any, Protocol

import pandas as pd

from app.etl.issues import Issue, jsonable
from app.etl.pipeline import PipelineResult, process, typed_current
from app.etl.spec import TABLES, TableSpec

ETL_LOCK_KEY = 7_340_001  # pg_advisory_xact_lock key reserved for the ETL


class Cursor(Protocol):
    def execute(self, query: str, params: Any = ...) -> Any: ...
    def fetchone(self) -> Any: ...
    def fetchall(self) -> list[Any]: ...
    def copy(self, statement: str) -> Any: ...


class Connection(Protocol):
    def cursor(self) -> Any: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


def _py(value: Any, col_type: str) -> Any:
    """pandas scalar -> value psycopg can adapt."""
    if value is None or value is pd.NA or value is pd.NaT or (isinstance(value, float) and value != value):
        return None
    if col_type == "date":
        return value.date() if isinstance(value, (pd.Timestamp, datetime)) else value
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return jsonable(value)


def _records(df: pd.DataFrame, spec: TableSpec) -> list[tuple]:
    types = {c.name: c.type for c in spec.columns}
    cols = spec.load_columns
    converters = [types.get(c, "str") for c in cols]
    return [tuple(_py(v, t) for v, t in zip(row, converters, strict=True))
            for row in df[cols].itertuples(index=False, name=None)]


def read_current(cur: Cursor) -> dict[str, pd.DataFrame]:
    """Every core table as stored now, typed like validated rows."""
    out = {}
    for name, spec in TABLES.items():
        cur.execute(f"SELECT {', '.join(spec.load_columns)} FROM {spec.target}")
        out[name] = typed_current(cur.fetchall(), spec)
    return out


class Loader:
    def __init__(self, conn: Connection):
        self.conn = conn

    def start_batch(self, source_file: str, sha256: str, scope: str = "workbook") -> int:
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO etl.load_batch (source_file, file_sha256, scope) VALUES (%s, %s, %s) "
                "RETURNING load_batch_id",
                (source_file, sha256, scope),
            )
            batch_id = int(cur.fetchone()[0])
        self.conn.commit()  # the batch row survives even if the load fails
        return batch_id

    def finish_batch(self, batch_id: int, status: str, stats: dict, error: str | None = None) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE etl.load_batch SET status = %s, finished_at = now(), stats = %s::jsonb, error = %s "
                "WHERE load_batch_id = %s",
                (status, json.dumps(stats, default=str), error, batch_id),
            )
        self.conn.commit()

    def load(self, batch_id: int, sheets: dict[str, pd.DataFrame], frames: dict[str, pd.DataFrame],
             issues: list[Issue]) -> dict[str, dict[str, int]]:
        """Load everything in one transaction. Returns per-table write counts."""
        try:
            with self.conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (ETL_LOCK_KEY,))
                self._copy_raw(cur, batch_id, sheets)
                counts = {name: self._upsert(cur, spec, frames[name]) for name, spec in TABLES.items()}
                self._sync_identity(cur)
                self._copy_issues(cur, batch_id, issues)
                # Same transaction: readers never see new core rows with stale analytics.
                cur.execute("SELECT analytics.refresh_all()")
            self.conn.commit()
            return counts
        except Exception:
            self.conn.rollback()
            raise

    def load_partial(self, batch_id: int, sheets: dict[str, pd.DataFrame]
                     ) -> tuple[PipelineResult, dict[str, dict[str, int]]]:
        """Load one data type: validated against, and combined with, what is stored now. One transaction."""
        try:
            with self.conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (ETL_LOCK_KEY,))
                result = process(sheets, read_current(cur))
                self._copy_raw(cur, batch_id, sheets)
                counts = {name: self._upsert(cur, TABLES[name], df, count_missing=False)
                          for name, df in result.frames.items()}
                self._sync_identity(cur)
                self._copy_issues(cur, batch_id, result.issues)
                self._carry_rejections(cur, batch_id, set(sheets))
                cur.execute("SELECT analytics.refresh_all()")
            self.conn.commit()
            return result, counts
        except Exception:
            self.conn.rollback()
            raise

    def _carry_rejections(self, cur: Cursor, batch_id: int, scope: set[str]) -> None:
        """The latest batch describes the data as it stands: rejections of tables this load didn't touch
        still apply, so they are copied from the previous batch (marked with the batch they came from)."""
        cur.execute("""
            INSERT INTO etl.dq_issue (load_batch_id, rule_code, severity, action, entity, entity_id, message, details)
            SELECT %s, q.rule_code, q.severity, q.action, q.entity, q.entity_id, q.message,
                   q.details || jsonb_build_object('from_load_batch',
                                                   COALESCE(q.details -> 'from_load_batch', to_jsonb(q.load_batch_id)))
            FROM etl.dq_issue q
            WHERE q.action = 'rejected' AND NOT (q.entity = ANY(%s))
              AND q.load_batch_id = (SELECT load_batch_id FROM etl.load_batch
                                     WHERE status = 'succeeded' AND load_batch_id <> %s
                                     ORDER BY finished_at DESC LIMIT 1)""",
                    (batch_id, sorted(scope), batch_id))

    def _copy_raw(self, cur: Cursor, batch_id: int, sheets: dict[str, pd.DataFrame]) -> None:
        with cur.copy("COPY raw.source_row (load_batch_id, sheet, row_num, data) FROM STDIN") as copy:
            for name, df in sheets.items():
                sheet = TABLES[name].sheet
                for row_num, row in zip(df.index, df.to_dict("records"), strict=True):
                    data = json.dumps({k: jsonable(v) for k, v in row.items()}, default=str)
                    copy.write_row((batch_id, sheet, int(row_num), data))

    def _upsert(self, cur: Cursor, spec: TableSpec, df: pd.DataFrame, count_missing: bool = True
                ) -> dict[str, int]:
        cols = spec.load_columns
        col_list = ", ".join(cols)
        staging = f"stg_{spec.name}"
        non_pk = [c for c in cols if c != spec.pk]

        cur.execute(f"DROP TABLE IF EXISTS {staging}")
        cur.execute(f"CREATE TEMP TABLE {staging} ON COMMIT DROP AS SELECT {col_list} FROM {spec.target} "
                    "WITH NO DATA")
        with cur.copy(f"COPY {staging} ({col_list}) FROM STDIN") as copy:
            for record in _records(df, spec):
                copy.write_row(record)

        if spec.name == "term":
            # term_seq is unique; when a new term shifts the order, free the numbers that move first.
            cur.execute(f"UPDATE core.terms t SET term_seq = -t.term_seq FROM {staging} s "
                        "WHERE s.term_id = t.term_id AND s.term_seq <> t.term_seq")

        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in non_pk)
        current = ", ".join(f"{spec.target}.{c}" for c in non_pk)
        incoming = ", ".join(f"EXCLUDED.{c}" for c in non_pk)
        cur.execute(
            f"INSERT INTO {spec.target} ({col_list}) SELECT {col_list} FROM {staging} "
            f"ON CONFLICT ({spec.pk}) DO UPDATE SET {set_clause} "
            f"WHERE ({current}) IS DISTINCT FROM ({incoming}) "
            "RETURNING (xmax = 0) AS inserted"
        )
        written = [bool(r[0]) for r in cur.fetchall()]
        inserted = sum(written)
        counts = {"inserted": inserted, "updated": len(written) - inserted, "unchanged": len(df) - len(written)}
        if not count_missing:   # one data type is a set of changes, not the whole table
            return counts

        scope = " AND t.source = 'dataset'" if "source" in cols else ""
        cur.execute(f"SELECT count(*) FROM {spec.target} t WHERE NOT EXISTS "
                    f"(SELECT 1 FROM {staging} s WHERE s.{spec.pk} = t.{spec.pk}){scope}")
        missing = int(cur.fetchone()[0])
        return {**counts, "missing_from_source": missing}

    def _sync_identity(self, cur: Cursor) -> None:
        # Dataset rows carry explicit ids; move the identity past them so app-created events don't collide.
        cur.execute(
            "SELECT setval(pg_get_serial_sequence('integration.events', 'integration_event_id'), "
            "GREATEST((SELECT max(integration_event_id) FROM integration.events), 1))"
        )

    def _copy_issues(self, cur: Cursor, batch_id: int, issues: list[Issue]) -> None:
        with cur.copy("COPY etl.dq_issue (load_batch_id, rule_code, severity, action, entity, entity_id, "
                      "message, details) FROM STDIN") as copy:
            for i in issues:
                copy.write_row((batch_id, i.rule_code, i.severity, i.action, i.entity, i.entity_id,
                                i.message, json.dumps(i.details, default=str)))

