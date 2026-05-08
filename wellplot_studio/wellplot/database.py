from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .units import DatumSettings, clean_depth_type, clean_unit
from .lithology_engine import (
    LithInterval,
    insert_overwrite_interval,
    normalise_lithology_records,
    delete_interval_at_depth as _delete_lith_at_depth,
    split_interval_at_depth as _split_lith_at_depth,
    dataframe_to_predict_lithology,
)

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS project_metadata (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS datum_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    rkb_elevation_m REAL NOT NULL DEFAULT 25.0,
    water_depth_m REAL NOT NULL DEFAULT 365.0,
    seabed_tvd_rkb_m REAL,
    default_depth_basis TEXT NOT NULL DEFAULT 'TVDRKB',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL,
    source_name TEXT,
    notes TEXT,
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS curve_series (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    curve_name TEXT NOT NULL UNIQUE,
    display_name TEXT,
    curve_type TEXT NOT NULL DEFAULT 'Custom',
    scenario TEXT NOT NULL DEFAULT 'User',
    default_unit TEXT NOT NULL DEFAULT 'sg',
    default_depth_type TEXT NOT NULL DEFAULT 'TVDRKB',
    track TEXT NOT NULL DEFAULT 'pressure',
    color TEXT,
    line_style TEXT NOT NULL DEFAULT 'solid',
    line_width REAL NOT NULL DEFAULT 1.4,
    visible INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS curve_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    curve_series_id INTEGER NOT NULL,
    depth_input REAL NOT NULL,
    depth_type TEXT NOT NULL,
    md_m REAL,
    tvdrkb_m REAL,
    tvdss_m REAL,
    value_original REAL NOT NULL,
    unit_original TEXT NOT NULL,
    value_sg REAL,
    value_bar REAL,
    import_batch_id INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY(curve_series_id) REFERENCES curve_series(id),
    FOREIGN KEY(import_batch_id) REFERENCES import_batches(id)
);

CREATE TABLE IF NOT EXISTS formations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    top_depth REAL NOT NULL,
    base_depth REAL NOT NULL,
    depth_type TEXT NOT NULL DEFAULT 'TVDRKB',
    group_name TEXT,
    display_label TEXT,
    color TEXT,
    sort_order INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS lithology_intervals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lithology TEXT NOT NULL,
    top_depth REAL NOT NULL,
    base_depth REAL NOT NULL,
    depth_type TEXT NOT NULL DEFAULT 'TVDRKB',
    color TEXT,
    hatch TEXT,
    source TEXT,
    sort_order INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS casing_design (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item TEXT NOT NULL,
    top_depth REAL NOT NULL,
    shoe_depth REAL NOT NULL,
    depth_type TEXT NOT NULL DEFAULT 'TVDRKB',
    hole_size TEXT,
    casing_size TEXT,
    label TEXT,
    sort_order INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS surveys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_name TEXT NOT NULL,
    wellbore_name TEXT,
    source_file TEXT,
    calculation_method TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS survey_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_id INTEGER NOT NULL,
    md_m REAL NOT NULL,
    inc_deg REAL,
    azi_deg REAL,
    tvdrkb_m REAL,
    tvdss_m REAL,
    northing_m REAL,
    easting_m REAL,
    dogleg_deg_per_30m REAL,
    FOREIGN KEY(survey_id) REFERENCES surveys(id)
);
"""

DEFAULT_COLORS = {
    "PP": "#B22222",
    "SHMIN": "#2E8B57",
    "FG": "#1F77B4",
    "OBG": "#4A3728",
    "SFG": "#9467BD",
    "Inclination": "#111111",
    "Custom": "#666666",
}

DEFAULT_LINE_STYLES = {
    "Expected": "solid",
    "Exp": "solid",
    "High": "dashed",
    "Low": "dotted",
    "Base": "solid",
    "User": "solid",
    "Other": "dashdot",
}


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get_conn(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = get_conn(db_path)
    conn.executescript(SCHEMA)
    ensure_default_rows(conn)
    return conn


def ensure_default_rows(conn: sqlite3.Connection) -> None:
    exists = conn.execute("SELECT COUNT(*) FROM datum_settings WHERE id = 1").fetchone()[0]
    if not exists:
        conn.execute(
            """
            INSERT INTO datum_settings (id, rkb_elevation_m, water_depth_m, seabed_tvd_rkb_m, default_depth_basis, updated_at)
            VALUES (1, 25.0, 365.0, 390.0, 'TVDRKB', ?)
            """,
            (now_iso(),),
        )
    defaults = {
        "project_name": "WellPlot Studio Project",
        "well_name": "",
        "analyst": "",
        "notes": "",
    }
    for key, value in defaults.items():
        conn.execute("INSERT OR IGNORE INTO project_metadata (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def load_project_metadata(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM project_metadata").fetchall()
    return {row["key"]: row["value"] for row in rows}


def save_project_metadata(conn: sqlite3.Connection, metadata: dict[str, Any]) -> None:
    for key, value in metadata.items():
        conn.execute(
            "INSERT INTO project_metadata (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(key), "" if value is None else str(value)),
        )
    conn.commit()


def load_datum(conn: sqlite3.Connection) -> DatumSettings:
    row = conn.execute("SELECT * FROM datum_settings WHERE id = 1").fetchone()
    return DatumSettings.from_mapping(dict(row) if row else None)


def save_datum(conn: sqlite3.Connection, datum: DatumSettings) -> None:
    conn.execute(
        """
        INSERT INTO datum_settings (id, rkb_elevation_m, water_depth_m, seabed_tvd_rkb_m, default_depth_basis, updated_at)
        VALUES (1, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            rkb_elevation_m=excluded.rkb_elevation_m,
            water_depth_m=excluded.water_depth_m,
            seabed_tvd_rkb_m=excluded.seabed_tvd_rkb_m,
            default_depth_basis=excluded.default_depth_basis,
            updated_at=excluded.updated_at
        """,
        (
            datum.rkb_elevation_m,
            datum.water_depth_m,
            datum.resolved_seabed_tvd_rkb(),
            clean_depth_type(datum.default_depth_basis),
            now_iso(),
        ),
    )
    conn.commit()


def create_import_batch(conn: sqlite3.Connection, source_type: str, source_name: str | None = None, notes: str | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO import_batches (source_type, source_name, notes, imported_at) VALUES (?, ?, ?, ?)",
        (source_type, source_name, notes, now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def default_style_for_curve(curve_type: str, scenario: str) -> tuple[str, str, float]:
    color = DEFAULT_COLORS.get(str(curve_type), DEFAULT_COLORS["Custom"])
    style = DEFAULT_LINE_STYLES.get(str(scenario), "solid")
    width = 1.5 if curve_type in {"PP", "SHMIN", "FG", "OBG"} else 1.2
    return color, style, width


def upsert_curve_series(
    conn: sqlite3.Connection,
    curve_name: str,
    curve_type: str = "Custom",
    scenario: str = "User",
    unit: str = "sg",
    depth_type: str = "TVDRKB",
    track: str = "pressure",
) -> int:
    curve_name = str(curve_name).strip()
    if not curve_name:
        raise ValueError("Curve name cannot be blank.")
    curve_type = str(curve_type or "Custom").strip()
    scenario = str(scenario or "User").strip()
    unit = clean_unit(unit)
    depth_type = clean_depth_type(depth_type)
    color, style, width = default_style_for_curve(curve_type, scenario)
    ts = now_iso()

    row = conn.execute("SELECT id FROM curve_series WHERE curve_name = ?", (curve_name,)).fetchone()
    if row:
        conn.execute(
            """
            UPDATE curve_series
            SET curve_type=?, scenario=?, default_unit=?, default_depth_type=?, track=?, updated_at=?
            WHERE id=?
            """,
            (curve_type, scenario, unit, depth_type, track, ts, row["id"]),
        )
        conn.commit()
        return int(row["id"])

    cur = conn.execute(
        """
        INSERT INTO curve_series
        (curve_name, display_name, curve_type, scenario, default_unit, default_depth_type, track, color, line_style, line_width, visible, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (curve_name, curve_name, curve_type, scenario, unit, depth_type, track, color, style, width, ts, ts),
    )
    conn.commit()
    return int(cur.lastrowid)


def insert_curve_points(conn: sqlite3.Connection, curve_series_id: int, points: pd.DataFrame, import_batch_id: int) -> int:
    if points.empty:
        return 0
    required = ["depth_input", "depth_type", "md_m", "tvdrkb_m", "tvdss_m", "value_original", "unit_original", "value_sg", "value_bar"]
    missing = [c for c in required if c not in points.columns]
    if missing:
        raise ValueError(f"Curve point import is missing columns: {missing}")
    ts = now_iso()
    rows = []
    for _, r in points.iterrows():
        if pd.isna(r["depth_input"]) or pd.isna(r["value_original"]):
            continue
        rows.append(
            (
                curve_series_id,
                float(r["depth_input"]),
                clean_depth_type(r["depth_type"]),
                None if pd.isna(r["md_m"]) else float(r["md_m"]),
                None if pd.isna(r["tvdrkb_m"]) else float(r["tvdrkb_m"]),
                None if pd.isna(r["tvdss_m"]) else float(r["tvdss_m"]),
                float(r["value_original"]),
                clean_unit(r["unit_original"]),
                None if pd.isna(r["value_sg"]) else float(r["value_sg"]),
                None if pd.isna(r["value_bar"]) else float(r["value_bar"]),
                import_batch_id,
                1,
                ts,
            )
        )
    conn.executemany(
        """
        INSERT INTO curve_points
        (curve_series_id, depth_input, depth_type, md_m, tvdrkb_m, tvdss_m, value_original, unit_original,
         value_sg, value_bar, import_batch_id, active, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def load_curve_series(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query("SELECT * FROM curve_series ORDER BY curve_type, curve_name", conn)


def update_curve_series_from_df(conn: sqlite3.Connection, df: pd.DataFrame) -> None:
    editable_cols = ["display_name", "curve_type", "scenario", "track", "color", "line_style", "line_width", "visible"]
    for _, row in df.iterrows():
        conn.execute(
            """
            UPDATE curve_series
            SET display_name=?, curve_type=?, scenario=?, track=?, color=?, line_style=?, line_width=?, visible=?, updated_at=?
            WHERE id=?
            """,
            (
                str(row.get("display_name") or row.get("curve_name") or ""),
                str(row.get("curve_type") or "Custom"),
                str(row.get("scenario") or "User"),
                str(row.get("track") or "pressure"),
                str(row.get("color") or "#666666"),
                str(row.get("line_style") or "solid"),
                float(row.get("line_width") or 1.2),
                1 if bool(row.get("visible")) else 0,
                now_iso(),
                int(row["id"]),
            ),
        )
    conn.commit()


def load_curve_points_for_plot(conn: sqlite3.Connection) -> pd.DataFrame:
    query = """
    SELECT
      cp.*,
      cs.curve_name,
      COALESCE(cs.display_name, cs.curve_name) AS display_name,
      cs.curve_type,
      cs.scenario,
      cs.track,
      cs.color,
      cs.line_style,
      cs.line_width,
      cs.visible,
      ib.imported_at
    FROM curve_points cp
    JOIN curve_series cs ON cp.curve_series_id = cs.id
    JOIN import_batches ib ON cp.import_batch_id = ib.id
    WHERE cp.active = 1 AND cs.visible = 1
    ORDER BY cs.curve_name, cp.depth_input, cp.created_at
    """
    df = pd.read_sql_query(query, conn)
    if df.empty:
        return df
    # For duplicate curve/depth/unit imports, keep the latest imported point for plotting while preserving history in DB.
    df = df.sort_values(["curve_name", "depth_input", "imported_at", "id"])
    df = df.drop_duplicates(subset=["curve_name", "depth_input"], keep="last")
    return df


def load_latest_survey(conn: sqlite3.Connection) -> pd.DataFrame:
    survey = conn.execute("SELECT id FROM surveys WHERE active = 1 ORDER BY created_at DESC, id DESC LIMIT 1").fetchone()
    if not survey:
        return pd.DataFrame()
    return pd.read_sql_query(
        "SELECT * FROM survey_points WHERE survey_id = ? ORDER BY md_m",
        conn,
        params=(survey["id"],),
    )


def save_survey(conn: sqlite3.Connection, survey_df: pd.DataFrame, survey_name: str, source_file: str = "", calculation_method: str = "") -> int:
    conn.execute("UPDATE surveys SET active = 0")
    cur = conn.execute(
        "INSERT INTO surveys (survey_name, wellbore_name, source_file, calculation_method, active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
        (survey_name, "Main wellbore", source_file, calculation_method, now_iso()),
    )
    survey_id = int(cur.lastrowid)
    rows = []
    for _, r in survey_df.iterrows():
        rows.append(
            (
                survey_id,
                float(r["md_m"]),
                None if pd.isna(r.get("inc_deg")) else float(r.get("inc_deg")),
                None if pd.isna(r.get("azi_deg")) else float(r.get("azi_deg")),
                None if pd.isna(r.get("tvdrkb_m")) else float(r.get("tvdrkb_m")),
                None if pd.isna(r.get("tvdss_m")) else float(r.get("tvdss_m")),
                None if pd.isna(r.get("northing_m")) else float(r.get("northing_m")),
                None if pd.isna(r.get("easting_m")) else float(r.get("easting_m")),
                None if pd.isna(r.get("dogleg_deg_per_30m")) else float(r.get("dogleg_deg_per_30m")),
            )
        )
    conn.executemany(
        """
        INSERT INTO survey_points
        (survey_id, md_m, inc_deg, azi_deg, tvdrkb_m, tvdss_m, northing_m, easting_m, dogleg_deg_per_30m)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return survey_id


def replace_table(conn: sqlite3.Connection, table_name: str, rows: list[dict[str, Any]]) -> int:
    allowed = {"formations", "lithology_intervals", "casing_design"}
    if table_name not in allowed:
        raise ValueError(f"Cannot replace unsupported table {table_name}")
    conn.execute(f"DELETE FROM {table_name}")
    if not rows:
        conn.commit()
        return 0
    keys = list(rows[0].keys())
    placeholders = ", ".join(["?"] * len(keys))
    sql = f"INSERT INTO {table_name} ({', '.join(keys)}) VALUES ({placeholders})"
    values = [tuple(row.get(k) for k in keys) for row in rows]
    conn.executemany(sql, values)
    conn.commit()
    return len(rows)


def append_table(conn: sqlite3.Connection, table_name: str, rows: list[dict[str, Any]]) -> int:
    allowed = {"formations", "lithology_intervals", "casing_design"}
    if table_name not in allowed:
        raise ValueError(f"Cannot append unsupported table {table_name}")
    if not rows:
        return 0
    keys = list(rows[0].keys())
    placeholders = ", ".join(["?"] * len(keys))
    sql = f"INSERT INTO {table_name} ({', '.join(keys)}) VALUES ({placeholders})"
    values = [tuple(row.get(k) for k in keys) for row in rows]
    conn.executemany(sql, values)
    conn.commit()
    return len(rows)


def load_table(conn: sqlite3.Connection, table_name: str) -> pd.DataFrame:
    allowed = {"formations", "lithology_intervals", "casing_design", "surveys", "survey_points", "import_batches"}
    if table_name not in allowed:
        raise ValueError(f"Cannot load unsupported table {table_name}")
    return pd.read_sql_query(f"SELECT * FROM {table_name}", conn)



def reset_project_database(conn: sqlite3.Connection, keep_project_details: bool = True) -> None:
    """Clear imported data so the current project can start from a blank dataset."""
    tables = [
        "curve_points",
        "survey_points",
        "surveys",
        "curve_series",
        "formations",
        "lithology_intervals",
        "casing_design",
        "import_batches",
    ]
    for table in tables:
        conn.execute(f"DELETE FROM {table}")
    if not keep_project_details:
        conn.execute("DELETE FROM project_metadata")
        conn.execute("DELETE FROM datum_settings")
    conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('import_batches','curve_series','curve_points','formations','lithology_intervals','casing_design','surveys','survey_points')")
    conn.commit()
    ensure_default_rows(conn)


def replace_editable_table(conn: sqlite3.Connection, table_name: str, df: pd.DataFrame) -> int:
    """Replace a manually edited small table from the Streamlit data editor."""
    allowed_cols = {
        "formations": ["name", "top_depth", "base_depth", "depth_type", "group_name", "display_label", "color", "sort_order"],
        "lithology_intervals": ["lithology", "top_depth", "base_depth", "depth_type", "color", "hatch", "source", "sort_order"],
        "casing_design": ["item", "top_depth", "shoe_depth", "depth_type", "hole_size", "casing_size", "label", "sort_order"],
    }
    if table_name not in allowed_cols:
        raise ValueError(f"Cannot manually replace unsupported table {table_name}")
    clean = df.copy()
    cols = [c for c in allowed_cols[table_name] if c in clean.columns]
    if not cols:
        conn.execute(f"DELETE FROM {table_name}")
        conn.commit()
        return 0
    records = []
    for _, row in clean.iterrows():
        record = {}
        for col in cols:
            value = row.get(col)
            if pd.isna(value):
                value = None
            if col in {"top_depth", "base_depth", "shoe_depth"} and value is not None:
                try:
                    value = float(value)
                except Exception:
                    value = None
            if col == "sort_order" and value is not None:
                try:
                    value = int(value)
                except Exception:
                    value = 0
            if col == "depth_type" and value is not None:
                value = clean_depth_type(value)
            record[col] = value
        # Skip rows missing required values.
        required = {
            "formations": ["name", "top_depth", "base_depth"],
            "lithology_intervals": ["lithology", "top_depth", "base_depth"],
            "casing_design": ["item", "top_depth", "shoe_depth"],
        }[table_name]
        if any(record.get(k) in {None, ""} for k in required):
            continue
        records.append(record)
    return replace_table(conn, table_name, records)


def update_curve_points_from_df(conn: sqlite3.Connection, df: pd.DataFrame) -> int:
    """Apply manual edits to existing curve points by id.

    This intentionally updates only point values/depth fields/active flag. It does not
    recalculate SG/bar equivalents; users can edit those fields directly when needed.
    """
    editable = ["depth_input", "depth_type", "md_m", "tvdrkb_m", "tvdss_m", "value_original", "unit_original", "value_sg", "value_bar", "active"]
    count = 0
    for _, row in df.iterrows():
        if "id" not in row or pd.isna(row.get("id")):
            continue
        values = []
        for col in editable:
            value = row.get(col)
            if pd.isna(value):
                value = None
            if col == "depth_type" and value is not None:
                value = clean_depth_type(value)
            if col == "unit_original" and value is not None:
                value = clean_unit(value)
            if col == "active":
                value = 1 if bool(value) else 0
            values.append(value)
        conn.execute(
            f"""
            UPDATE curve_points
            SET {', '.join([c + '=?' for c in editable])}
            WHERE id=?
            """,
            (*values, int(row["id"])),
        )
        count += 1
    conn.commit()
    return count


def load_surveys(conn: sqlite3.Connection) -> pd.DataFrame:
    """Load survey headers for manual review/editing."""
    return pd.read_sql_query("SELECT * FROM surveys ORDER BY active DESC, created_at DESC, id DESC", conn)


def load_survey_points(conn: sqlite3.Connection, survey_id: int | None = None) -> pd.DataFrame:
    """Load points for one survey, defaulting to the latest active survey."""
    if survey_id is None:
        row = conn.execute("SELECT id FROM surveys WHERE active = 1 ORDER BY created_at DESC, id DESC LIMIT 1").fetchone()
        if not row:
            return pd.DataFrame()
        survey_id = int(row["id"])
    return pd.read_sql_query(
        "SELECT * FROM survey_points WHERE survey_id = ? ORDER BY md_m, id",
        conn,
        params=(int(survey_id),),
    )


def set_active_survey(conn: sqlite3.Connection, survey_id: int) -> None:
    conn.execute("UPDATE surveys SET active = 0")
    conn.execute("UPDATE surveys SET active = 1 WHERE id = ?", (int(survey_id),))
    conn.commit()


def update_survey_metadata_from_df(conn: sqlite3.Connection, df: pd.DataFrame) -> int:
    """Update survey names/source/active flags from a Streamlit data editor."""
    count = 0
    if df.empty:
        return 0
    active_ids = []
    for _, row in df.iterrows():
        if "id" not in row or pd.isna(row.get("id")):
            continue
        sid = int(row["id"])
        is_active = bool(row.get("active"))
        if is_active:
            active_ids.append(sid)
        conn.execute(
            """
            UPDATE surveys
            SET survey_name=?, wellbore_name=?, source_file=?, calculation_method=?, active=?
            WHERE id=?
            """,
            (
                str(row.get("survey_name") or "Survey"),
                str(row.get("wellbore_name") or ""),
                str(row.get("source_file") or ""),
                str(row.get("calculation_method") or ""),
                1 if is_active else 0,
                sid,
            ),
        )
        count += 1
    # Keep only one active survey if the user ticked multiple.
    if active_ids:
        keep = int(active_ids[-1])
        conn.execute("UPDATE surveys SET active = CASE WHEN id = ? THEN 1 ELSE 0 END", (keep,))
    conn.commit()
    return count


def replace_survey_points_from_df(conn: sqlite3.Connection, survey_id: int, df: pd.DataFrame) -> int:
    """Replace points for one survey after manual editing."""
    if df is None:
        df = pd.DataFrame()
    clean = df.copy()
    required = ["md_m"]
    cols = ["md_m", "inc_deg", "azi_deg", "tvdrkb_m", "tvdss_m", "northing_m", "easting_m", "dogleg_deg_per_30m"]
    records = []
    for _, row in clean.iterrows():
        rec = {}
        for col in cols:
            value = row.get(col)
            if pd.isna(value):
                value = None
            if value is not None:
                try:
                    value = float(value)
                except Exception:
                    value = None
            rec[col] = value
        if any(rec.get(k) is None for k in required):
            continue
        records.append(rec)
    conn.execute("DELETE FROM survey_points WHERE survey_id = ?", (int(survey_id),))
    if records:
        rows = [(
            int(survey_id),
            r.get("md_m"), r.get("inc_deg"), r.get("azi_deg"), r.get("tvdrkb_m"), r.get("tvdss_m"),
            r.get("northing_m"), r.get("easting_m"), r.get("dogleg_deg_per_30m"),
        ) for r in records]
        conn.executemany(
            """
            INSERT INTO survey_points
            (survey_id, md_m, inc_deg, azi_deg, tvdrkb_m, tvdss_m, northing_m, easting_m, dogleg_deg_per_30m)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    conn.commit()
    return len(records)


def _replace_lithology_records(conn: sqlite3.Connection, records: list[dict[str, Any]]) -> int:
    """Replace lithology table using already-normalised records."""
    conn.execute("DELETE FROM lithology_intervals")
    if not records:
        conn.commit()
        return 0
    rows = [
        (
            r.get("lithology"),
            float(r.get("top_depth")),
            float(r.get("base_depth")),
            clean_depth_type(r.get("depth_type")),
            r.get("color"),
            r.get("hatch"),
            r.get("source"),
            int(r.get("sort_order") or 0),
        )
        for r in records
    ]
    conn.executemany(
        """
        INSERT INTO lithology_intervals
        (lithology, top_depth, base_depth, depth_type, color, hatch, source, sort_order)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def quick_add_lithology_interval(conn: sqlite3.Connection, lithology: str, top_depth: float, base_depth: float,
                                 depth_type: str = "TVDRKB", color: str | None = None,
                                 hatch: str | None = None, source: str = "manual_draw",
                                 overwrite: bool = True, snap_tolerance: float | None = None) -> int:
    """Add one lithology interval using Predict-style overwrite/trim/merge behaviour.

    When overwrite=True, the new interval becomes the visible lithology over its
    selected depth range. Any existing overlapping intervals are trimmed or
    removed, and adjacent same-lithology intervals are merged.
    """
    if not str(lithology or "").strip():
        raise ValueError("Lithology name cannot be blank.")
    top = float(top_depth)
    base = float(base_depth)
    if snap_tolerance is not None and float(snap_tolerance) > 0:
        top, base = snap_depths_to_formation_tops(conn, top, base, float(snap_tolerance), clean_depth_type(depth_type))
    new_interval = LithInterval(str(lithology).strip(), top, base, clean_depth_type(depth_type), color, hatch, source, 0)
    if not overwrite:
        cur = conn.execute(
            """
            INSERT INTO lithology_intervals
            (lithology, top_depth, base_depth, depth_type, color, hatch, source, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (new_interval.lithology, top, base, clean_depth_type(depth_type), color or None, hatch or None, source, 0),
        )
        conn.commit()
        return int(cur.lastrowid)

    current = load_table(conn, "lithology_intervals")
    records = insert_overwrite_interval(current.to_dict("records"), new_interval)
    return _replace_lithology_records(conn, records)


def normalize_lithology_intervals(conn: sqlite3.Connection) -> int:
    """Sort lithology intervals and merge touching intervals with the same style."""
    current = load_table(conn, "lithology_intervals")
    records = normalise_lithology_records(current.to_dict("records"))
    return _replace_lithology_records(conn, records)


def delete_lithology_interval_at_depth(conn: sqlite3.Connection, depth: float, depth_type: str = "TVDRKB") -> int:
    current = load_table(conn, "lithology_intervals")
    records = _delete_lith_at_depth(current.to_dict("records"), float(depth), clean_depth_type(depth_type))
    return _replace_lithology_records(conn, records)


def split_lithology_interval_at_depth(conn: sqlite3.Connection, depth: float, depth_type: str = "TVDRKB") -> int:
    current = load_table(conn, "lithology_intervals")
    records = _split_lith_at_depth(current.to_dict("records"), float(depth), clean_depth_type(depth_type))
    return _replace_lithology_records(conn, records)


def snap_depths_to_formation_tops(conn: sqlite3.Connection, top: float, base: float, tolerance: float, depth_type: str = "TVDRKB") -> tuple[float, float]:
    formations = load_table(conn, "formations")
    if formations.empty or tolerance <= 0:
        return float(top), float(base)
    dt = clean_depth_type(depth_type)
    tops: list[float] = []
    for _, r in formations.iterrows():
        if clean_depth_type(r.get("depth_type", dt)) != dt:
            continue
        for col in ("top_depth", "base_depth"):
            try:
                tops.append(float(r[col]))
            except Exception:
                pass
    def snap(value: float) -> float:
        if not tops:
            return float(value)
        nearest = min(tops, key=lambda x: abs(x - float(value)))
        return float(nearest) if abs(nearest - float(value)) <= tolerance else float(value)
    return snap(top), snap(base)


def export_lithology_predict_dataframe(conn: sqlite3.Connection) -> pd.DataFrame:
    return dataframe_to_predict_lithology(load_table(conn, "lithology_intervals"))

def export_project_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    summary = {
        "metadata": load_project_metadata(conn),
        "datum": load_datum(conn).__dict__,
        "counts": {},
    }
    for table in ["curve_series", "curve_points", "formations", "lithology_intervals", "casing_design", "surveys", "survey_points"]:
        summary["counts"][table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return summary


def write_project_summary_json(conn: sqlite3.Connection, path: str | Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(export_project_summary(conn), f, indent=2)
