"""What can be loaded, and reading it into raw frames.

Two kinds of upload:
  workbook   a full snapshot: an .xlsx with all ten sheets (the supplied dataset's layout)
  <type>     one kind of data (e.g. enrollments): a .csv, or an .xlsx with that one sheet

Names are matched forgivingly: sheet names and column headers ignore case, spaces, underscores and
hyphens ("course sections" = "Course_Sections", "Final Grade" = "final_grade"). Anything still missing
is reported with the closest name found, and nothing is loaded.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

import pandas as pd

from app.etl.extract import SourceFormatError
from app.etl.spec import TABLES, TableSpec

WORKBOOK = "workbook"
FORMATS = (".xlsx", ".csv")

LABELS: dict[str, str] = {
    WORKBOOK: "Full workbook (all ten sheets)",
    "department": "Departments", "program": "Programs", "term": "Terms", "student": "Students",
    "instructor": "Instructors", "course": "Courses", "section": "Course sections",
    "enrollment": "Enrollments", "student_activity": "Student activity", "integration_event": "Integration events",
}
DATA_TYPES: tuple[str, ...] = (WORKBOOK, *TABLES)
assert set(LABELS) == set(DATA_TYPES)


def _key(text: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


_ALIASES: dict[str, str] = {}
for _name, _spec in TABLES.items():
    for _alias in (_name, f"{_name}s", _spec.sheet, LABELS[_name]):
        _ALIASES[_key(_alias)] = _name
_ALIASES.update({_key("sections"): "section", _key("activity"): "student_activity",
                 _key(WORKBOOK): WORKBOOK, _key("full"): WORKBOOK})


def resolve_data_type(text: str | None) -> str | None:
    """'Enrollments', 'enrollment', 'course-sections' ... → the data type key, or None if unknown."""
    return _ALIASES.get(_key(text)) if text else None


def formats_for(data_type: str) -> tuple[str, ...]:
    return (".xlsx",) if data_type == WORKBOOK else FORMATS


# ---------------------------------------------------------------- reading

def _suggest(wanted: str, found: list[str]) -> str:
    match = difflib.get_close_matches(_key(wanted), [_key(f) for f in found], n=1, cutoff=0.6)
    if not match:
        return ""
    original = next(f for f in found if _key(f) == match[0])
    return f" (closest found: '{original}')"


def _match_sheets(sheets: dict[str, pd.DataFrame]) -> dict[str, str]:
    """Normalized sheet name → actual name; ambiguous names are an error."""
    by_key: dict[str, str] = {}
    for actual in sheets:
        k = _key(actual)
        if k in by_key:
            raise SourceFormatError(f"sheets '{by_key[k]}' and '{actual}' have the same name once case, spaces "
                                    "and underscores are ignored; keep one")
        by_key[k] = actual
    return by_key


def _columns(df: pd.DataFrame, spec: TableSpec, where: str) -> pd.DataFrame:
    """Rename headers to the spec's names (forgiving match); error if any is missing or ambiguous."""
    wanted = {_key(c): c for c in spec.source_columns}
    rename: dict[object, str] = {}
    for col in df.columns:
        canonical = wanted.get(_key(col))
        if canonical is None:
            continue                       # extra columns are ignored
        if canonical in rename.values():
            raise SourceFormatError(f"{where}: two columns match '{canonical}'")
        rename[col] = canonical
    missing = [c for c in spec.source_columns if c not in rename.values()]
    if missing:
        found = [str(c) for c in df.columns]
        hints = "; ".join(f"{c}{_suggest(c, found)}" for c in missing)
        raise SourceFormatError(f"{where}: missing columns {hints}")
    out = df.rename(columns=rename)                    # extra columns stay: raw.source_row keeps the full row
    out = out.replace("", pd.NA).dropna(how="all")    # blank lines are not data
    out.index = out.index + 2                          # index = file row number (row 1 is the header)
    return out


def _read_csv(path: Path) -> pd.DataFrame:
    for encoding in ("utf-8-sig", "cp1252"):           # UTF-8 (with or without BOM), else Excel's Windows default
        try:
            # sep=None sniffs the delimiter: Excel writes ';' in locales that use ',' as the decimal mark
            return pd.read_csv(path, dtype=object, keep_default_na=False, sep=None, engine="python",
                               encoding=encoding)
        except UnicodeDecodeError:
            continue
        except (pd.errors.ParserError, pd.errors.EmptyDataError, ValueError) as exc:
            raise SourceFormatError(f"not a readable CSV file ({exc})") from None
    raise SourceFormatError("not a readable CSV file (unknown text encoding; save it as UTF-8)")


def _read_xlsx(path: Path) -> dict[str, pd.DataFrame]:
    try:
        return pd.read_excel(path, sheet_name=None, dtype=object)
    except Exception as exc:  # corrupt zip, not Excel, password-protected ...
        raise SourceFormatError(f"not a readable Excel workbook ({type(exc).__name__})") from None


def read_source(path: Path, data_type: str = WORKBOOK, filename: str | None = None) -> dict[str, pd.DataFrame]:
    """Raw frames keyed by entity name: all ten for a workbook, one for a single data type."""
    if not path.is_file():
        raise SourceFormatError(f"source file not found: {path}")
    if data_type not in DATA_TYPES:
        raise SourceFormatError(f"unknown data type '{data_type}'")
    ext = Path(filename or path.name).suffix.lower()
    if ext not in formats_for(data_type):
        if data_type == WORKBOOK:
            raise SourceFormatError("a full workbook must be an .xlsx file with all ten sheets; to load one kind "
                                    "of data from a CSV file, choose its data type")
        raise SourceFormatError(f"{LABELS[data_type]} can be a .csv or .xlsx file, not '{ext or 'no extension'}'")

    if data_type == WORKBOOK:
        sheets = _read_xlsx(path)
        by_key = _match_sheets(sheets)
        missing = [s.sheet for s in TABLES.values() if _key(s.sheet) not in by_key]
        if missing:
            raise SourceFormatError("missing sheets: " + "; ".join(f"{m}{_suggest(m, list(sheets))}" for m in missing))
        out, problems = {}, []
        for name, spec in TABLES.items():
            actual = by_key[_key(spec.sheet)]
            try:
                out[name] = _columns(sheets[actual], spec, actual)
            except SourceFormatError as exc:
                problems.append(str(exc))
        if problems:
            raise SourceFormatError("; ".join(problems))
        return out

    spec = TABLES[data_type]
    if ext == ".csv":
        return {data_type: _columns(_read_csv(path), spec, "the CSV file")}
    sheets = _read_xlsx(path)
    by_key = _match_sheets(sheets)
    named = next((by_key[k] for k in (_key(spec.sheet), _key(data_type), _key(LABELS[data_type])) if k in by_key),
                 None)
    if named is None and len(sheets) != 1:
        raise SourceFormatError(f"the workbook has {len(sheets)} sheets; name the one to load '{spec.sheet}', "
                                "or upload a workbook with only that sheet")
    actual = named if named is not None else next(iter(sheets))
    return {data_type: _columns(sheets[actual], spec, f"sheet '{actual}'")}
