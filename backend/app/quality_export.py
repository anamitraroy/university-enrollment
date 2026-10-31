"""Excel exports of data-quality findings: every record one rule identified in the latest load, or every
finding (or every rejection) of one load.

One sheet per kind of record, one row per finding: what the rule saw (its details), then the values. For a
rejected row those are the row as it was in the file, with its row number, from the load's raw copy (it was
never stored); for the others, the record as stored now. Student names, emails and numbers are masked unless
the caller may see them, as on the roster.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import Cell
from openpyxl.styles import Font
from sqlalchemy import Connection, text

from app import ops
from app.api.privacy import mask_email, mask_name, mask_student_number
from app.api.repository import SECTION_FINDINGS
from app.core.errors import NotFoundError
from app.etl.sources import LABELS
from app.etl.spec import TABLES

MAX_ROWS = 200_000
STUDENT_PII = ("first_name", "last_name", "email", "student_number")


def _value(v: Any) -> Any:
    """A value Excel can hold: no time zones (UTC is stated on the About sheet), no nested data."""
    if isinstance(v, datetime):
        return v.astimezone(UTC).replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dict, list)):
        return str(v)
    if isinstance(v, str) and len(v) >= 19 and v[4:5] == "-" and v[10:11] == "T":
        try:   # ISO timestamps stored in the finding's JSON details
            parsed = datetime.fromisoformat(v)
            return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed
        except ValueError:
            return v
    return v


def _cell(ws: Any, v: Any, bold: bool = False) -> Cell:   # WriteOnlyCell is a factory that returns a Cell
    cell = WriteOnlyCell(ws, value=_value(v))
    if isinstance(v, str) and v.startswith("="):
        cell.data_type = "s"     # text, never a formula
    if bold:
        cell.font = Font(bold=True)
    elif isinstance(cell.value, datetime):
        cell.number_format = "yyyy-mm-dd hh:mm:ss"
    elif isinstance(cell.value, date):
        cell.number_format = "yyyy-mm-dd"
    return cell


def _mask(record: dict[str, Any]) -> dict[str, Any]:
    out = dict(record)
    if "first_name" in out or "last_name" in out:
        masked = mask_name(str(out.get("first_name") or ""), str(out.get("last_name") or "")).split(" ")
        out["first_name"], out["last_name"] = masked[0], masked[-1]
    if out.get("email"):
        out["email"] = mask_email(str(out["email"]))
    if out.get("student_number"):
        out["student_number"] = mask_student_number(str(out["student_number"]))
    return out


def file_rows(conn: Connection, findings: list[dict[str, Any]]) -> dict[int, tuple[int, dict[str, Any]]]:
    """For rejected findings: (file row number, the row as it was in the file), by position in `findings`.

    Rejected rows were never stored, so the load's raw copy is the only place their values are. Findings carried
    over from an earlier load point at that load's raw copy. Newer findings record their file row; older ones
    are matched by id."""
    wanted: dict[tuple[int, str], list[tuple[int, int | None, int | None]]] = {}
    for n, f in enumerate(findings):
        spec = TABLES.get(f["entity"])
        if f["action"] != "rejected" or spec is None:
            continue
        details = ops._json(f["details"]) or {}
        batch = int(details.get("from_load_batch") or f["load_batch_id"])
        row = details.get("row")
        wanted.setdefault((batch, spec.sheet), []).append(
            (n, int(row) if row is not None else None, f["entity_id"]))
    out: dict[int, tuple[int, dict[str, Any]]] = {}
    for (batch, sheet), items in wanted.items():
        spec = next(t for t in TABLES.values() if t.sheet == sheet)
        by_row = [r for _, r, _ in items if r is not None]
        by_id = [str(i) for _, r, i in items if r is None and i is not None]
        rows = conn.execute(text("""
            SELECT row_num, data FROM raw.source_row
            WHERE load_batch_id = :b AND sheet = :s
              AND (row_num = ANY(:rows) OR data ->> :pk = ANY(:ids))"""),
                            {"b": batch, "s": sheet, "rows": by_row or [-1], "pk": spec.pk,
                             "ids": by_id or [""]}).all()
        numbered = {int(r[0]): ops._json(r[1]) for r in rows}
        keyed = {str(d.get(spec.pk)): (num, d) for num, d in numbered.items()}
        for n, row, entity_id in items:
            if row is not None and row in numbered:
                out[n] = (row, numbered[row])
            elif row is None and entity_id is not None and str(entity_id) in keyed:
                out[n] = keyed[str(entity_id)]
    return out


def _batch(conn: Connection, batch_id: int | None) -> dict[str, Any]:
    if batch_id is None:
        row = conn.execute(text("SELECT load_batch_id, finished_at, scope, source_file FROM etl.load_batch "
                                "WHERE status = 'succeeded' ORDER BY finished_at DESC LIMIT 1")).mappings().first()
    else:
        row = conn.execute(text("SELECT load_batch_id, finished_at, scope, source_file FROM etl.load_batch "
                                "WHERE load_batch_id = :b"), {"b": batch_id}).mappings().first()
    if row is None:
        raise NotFoundError("load batch", batch_id)
    return dict(row)


def _section(conn: Connection, section_id: int) -> dict[str, Any]:
    row = conn.execute(text("SELECT s.section_code, t.term_name FROM core.sections s "
                            "JOIN core.terms t ON t.term_id = s.term_id WHERE s.section_id = :s"),
                       {"s": section_id}).mappings().first()
    if row is None:
        raise NotFoundError("section", section_id)
    return dict(row)


def export_findings(conn: Connection, unmasked: bool, *, rule_code: str | None = None, batch_id: int | None = None,
                    action: str | None = None, section_id: int | None = None) -> tuple[bytes, str, int, bool]:
    """Findings of one load (the latest successful one by default), optionally of one rule, one action, or one
    section (the section, its enrollments and its activity, as on the section page), as a workbook with one sheet
    per kind of record. Returns (xlsx, file name, findings, student details included)."""
    batch = _batch(conn, batch_id)
    section = _section(conn, section_id) if section_id is not None else None
    in_section = f"AND {SECTION_FINDINGS.format(q='')}" if section else ""
    findings = [dict(f) for f in conn.execute(text(f"""
        SELECT load_batch_id, rule_code, entity, entity_id, action, message, details FROM etl.dq_issue
        WHERE load_batch_id = :b AND (CAST(:r AS text) IS NULL OR rule_code = :r)
          AND (CAST(:a AS text) IS NULL OR action = :a) {in_section}
        ORDER BY entity, rule_code, entity_id NULLS LAST, dq_issue_id LIMIT :n"""),
        {"b": batch["load_batch_id"], "r": rule_code, "a": action, "n": MAX_ROWS, "id": section_id}
    ).mappings().all()]
    if not findings:
        raise NotFoundError("data-quality findings", rule_code or action or section_id or batch["load_batch_id"])
    in_file = file_rows(conn, findings)

    wb = Workbook(write_only=True)
    entities = [e for e in (*TABLES, *sorted({f["entity"] for f in findings} - set(TABLES)))
                if any(f["entity"] == e for f in findings)]
    pii_included = False
    for entity in entities:
        group = [(n, f) for n, f in enumerate(findings) if f["entity"] == entity]
        spec = TABLES.get(entity)
        cols = list(spec.load_columns) if spec else []
        ids = sorted({int(f["entity_id"]) for _, f in group
                      if f["entity_id"] is not None and f["action"] != "rejected"})
        stored: dict[int, dict[str, Any]] = {}
        if spec is not None and ids:
            rows = conn.execute(text(f"SELECT {', '.join(cols)} FROM {spec.target} WHERE {spec.pk} = ANY(:ids)"),
                                {"ids": ids}).mappings().all()
            stored = {int(r[spec.pk]): dict(r) for r in rows}
        mask = entity == "student" and not unmasked
        pii_included |= entity == "student" and unmasked
        detail_keys: list[str] = []
        for _, f in group:
            for k in ops._json(f["details"]) or {}:
                if k not in detail_keys and k not in ("row", "from_load_batch"):
                    detail_keys.append(k)

        ws = wb.create_sheet((LABELS.get(entity) or entity)[:31])
        ws.freeze_panes = "A2"
        ws.append([_cell(ws, h, bold=True) for h in (
            "rule", "action", "id", "message", *(f"{k} (at load)" for k in detail_keys),
            "values below are", "file row", "from load", *cols)])
        for n, f in group:
            details = ops._json(f["details"]) or {}
            values: dict[str, Any] | None
            if f["action"] == "rejected":
                row_num, values = in_file.get(n, (None, None))
                source = "the row in the file (it was not stored)" if values else "not available"
            else:
                row_num = None
                values = stored.get(int(f["entity_id"])) if f["entity_id"] is not None else None
                source = "the record as stored now" if values else "not stored"
            if mask:
                details, values = _mask(details), (_mask(values) if values else values)
            ws.append([_cell(ws, v) for v in (
                f["rule_code"], f["action"], f["entity_id"], f["message"], *(details.get(k) for k in detail_keys),
                source, row_num, details.get("from_load_batch", f["load_batch_id"]),
                *((values or {}).get(c) for c in cols))])

    about = wb.create_sheet("About")
    rules = sorted({f["rule_code"] for f in findings})
    for k, v in (
        *((("Section", f"{section['section_code']} · {section['term_name']} (section {section_id})"),)
          if section else ()),
        ("Load batch", batch["load_batch_id"]),
        ("File", batch["source_file"]),
        ("Loaded", "the full workbook" if batch["scope"] == "workbook" else f"only {batch['scope']} records"),
        ("Finished", batch["finished_at"]),
        ("Findings exported", len(findings) if len(findings) < MAX_ROWS else f"first {MAX_ROWS:,}"),
        ("Rules", ", ".join(rules)),
        *((("What it checks", ops.RULE_DESCRIPTIONS.get(rule_code, "")),) if rule_code else ()),
        *((("Action", action),) if action else ()),
        ("Columns", "'(at load)' columns are what the rule saw. After 'values below are': for a rejected row, the "
                    "row as it was in the file (it was never stored), with its row number; otherwise the record "
                    "as stored now. 'from load': rejections carried over from an earlier load name that load."),
        ("Generated", datetime.now(UTC)),
        ("Times", "UTC"),
        *((("Student details", "masked (only administrators can export them)"),)
          if any(e == "student" for e in entities) and not unmasked else ()),
    ):
        about.append([_cell(about, k, bold=True), _cell(about, v)])

    buf = io.BytesIO()
    wb.save(buf)
    what = (rule_code.lower().replace("_", "-") if rule_code else action or "findings")
    if section:
        code = "".join(ch if ch.isalnum() else "-" for ch in str(section["section_code"])).strip("-").lower()
        name = f"section-{code}-{section['term_name'].lower().replace(' ', '-')}-{what}.xlsx"
    else:
        name = f"{'data-quality' if rule_code else 'load'}-{what}-batch-{batch['load_batch_id']}.xlsx"
    return buf.getvalue(), name, len(findings), pii_included


def export_rule(conn: Connection, rule_code: str, unmasked: bool) -> tuple[bytes, str, int, bool]:
    """Every finding of one rule in the latest successful load."""
    return export_findings(conn, unmasked, rule_code=rule_code)
