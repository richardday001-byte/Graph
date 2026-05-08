# core/io_formation_tops_importer.py

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple
import math

from openpyxl import load_workbook


SKIP_TYPE_KEYWORDS = [
    "tie on",
    "casing",
    "conductor",
    "td",
    "liner",
]

FORMATION_NAME_KEYWORDS = [
    " fm.",
    " formation",
]

GROUP_NAME_KEYWORDS = [
    " grp.",
    " group",
]


@dataclass
class ImportedTopRow:
    name: str
    source_type: str
    depth: float
    import_as: str  # "formation", "group", "skip"


def _clean_text(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\xa0", " ").strip()


def _safe_float(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        f = float(value)
        if math.isnan(f):
            return None
        return f
    except Exception:
        return None


def classify_row(name: str, source_type: str, tops_only: bool = False) -> str:
    """
    Return:
        "formation"
        "group"
        "skip"
    """
    name_l = _clean_text(name).lower()
    type_l = _clean_text(source_type).lower()

    if not name_l:
        return "skip"

    # hard skip non-geology utility rows
    for keyword in SKIP_TYPE_KEYWORDS:
        if keyword in type_l or keyword in name_l:
            return "skip"

    if tops_only and " base" in name_l:
        return "skip"

    for keyword in GROUP_NAME_KEYWORDS:
        if keyword in name_l:
            return "group"

    for keyword in FORMATION_NAME_KEYWORDS:
        if keyword in name_l:
            return "formation"

    # If it is a geological horizon but naming is ambiguous,
    # default to formation because that is the safest useful behavior.
    if "horizon" in type_l:
        return "formation"

    return "skip"


def find_header_row(ws, max_scan_rows: int = 50) -> Tuple[Optional[int], Optional[dict]]:
    """
    Try to find a row containing headers like:
        Name | Type | TVD RKB(m)
    Returns:
        (row_index_1based, {"name": col, "type": col, "depth": col})
    """
    for row_idx in range(1, min(ws.max_row, max_scan_rows) + 1):
        values = [_clean_text(ws.cell(row=row_idx, column=col).value) for col in range(1, ws.max_column + 1)]
        lowered = [v.lower() for v in values]

        name_col = None
        type_col = None
        depth_col = None

        for i, v in enumerate(lowered, start=1):
            if v == "name":
                name_col = i
            elif v == "type":
                type_col = i
            elif "tvd" in v or "depth" in v:
                depth_col = i

        if name_col and depth_col:
            return row_idx, {
                "name": name_col,
                "type": type_col,
                "depth": depth_col,
            }

    return None, None


def list_sheet_names(filepath: str) -> List[str]:
    wb = load_workbook(filepath, data_only=True, read_only=True)
    return wb.sheetnames


def preview_headers(filepath: str, sheet_name: str, max_rows: int = 25) -> List[List[str]]:
    wb = load_workbook(filepath, data_only=True, read_only=True)
    ws = wb[sheet_name]
    rows = []

    for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
        rows.append([_clean_text(v) for v in row])
        if r_idx >= max_rows:
            break

    return rows


def parse_tops_from_excel(
    filepath: str,
    sheet_name: str,
    name_col: int,
    type_col: Optional[int],
    depth_col: int,
    start_row: int,
    tops_only: bool = False,
) -> List[ImportedTopRow]:
    wb = load_workbook(filepath, data_only=True, read_only=True)
    ws = wb[sheet_name]

    rows: List[ImportedTopRow] = []

    for row_idx in range(start_row, ws.max_row + 1):
        name = _clean_text(ws.cell(row=row_idx, column=name_col).value)
        source_type = _clean_text(ws.cell(row=row_idx, column=type_col).value) if type_col else ""
        depth = _safe_float(ws.cell(row=row_idx, column=depth_col).value)

        if not name or depth is None:
            continue

        import_as = classify_row(name, source_type, tops_only=tops_only)

        rows.append(
            ImportedTopRow(
                name=name,
                source_type=source_type,
                depth=depth,
                import_as=import_as,
            )
        )

    # Keep same-depth rows, skip only exact repeated name+depth duplicates
    seen = set()
    deduped = []

    for row in rows:
        key = (row.name.strip().lower(), round(row.depth, 4))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)

    deduped.sort(key=lambda r: r.depth)
    return deduped