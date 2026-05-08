from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .survey import interpolate_survey_for_depths
from .units import DatumSettings, bar_to_sg, clean_depth_type, clean_unit, sg_to_bar


def read_uploaded_table(file_obj: Any, sheet_name: str | None = None) -> pd.DataFrame:
    """Read a CSV/XLSX file from a Streamlit uploader or path."""
    if isinstance(file_obj, (str, Path)):
        name = str(file_obj)
        if name.lower().endswith((".xlsx", ".xlsm", ".xls")):
            return pd.read_excel(name, sheet_name=sheet_name or 0)
        return pd.read_csv(name)

    name = getattr(file_obj, "name", "uploaded")
    data = file_obj.getvalue() if hasattr(file_obj, "getvalue") else file_obj.read()
    if name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return pd.read_excel(io.BytesIO(data), sheet_name=sheet_name or 0)
    return pd.read_csv(io.BytesIO(data))


def get_excel_sheets(file_obj: Any) -> list[str]:
    name = getattr(file_obj, "name", str(file_obj))
    if not name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return []
    data = file_obj.getvalue() if hasattr(file_obj, "getvalue") else Path(file_obj).read_bytes()
    return list(pd.ExcelFile(io.BytesIO(data)).sheet_names)


def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [str(c).strip() for c in out.columns]
    return out.dropna(how="all")


def infer_curve_type(curve_name: str) -> str:
    name = str(curve_name or "").upper().replace("_", " ").replace("-", " ")
    if "SHMIN" in name or "SH MIN" in name or "SHmin" in name:
        return "SHMIN"
    if "SFG" in name:
        return "SFG"
    if "FG" in name or "FRACT" in name:
        return "FG"
    if "OBG" in name or "OVERBURDEN" in name or "SV" == name.strip():
        return "OBG"
    if "PP" in name or "PORE" in name or "PRESSURE" in name:
        return "PP"
    if "INC" in name or "INCLINATION" in name:
        return "Inclination"
    return "Custom"


def infer_scenario(curve_name: str) -> str:
    name = str(curve_name or "").upper()
    if "HIGH" in name or name.endswith("HI") or "_H" in name:
        return "High"
    if "LOW" in name or name.endswith("LO") or "_L" in name:
        return "Low"
    if "EXP" in name or "EXPECTED" in name or "BASE" in name:
        return "Expected"
    return "User"


def wide_to_long_curves(
    df: pd.DataFrame,
    depth_col: str,
    value_cols: list[str],
    unit: str,
    depth_type: str,
    curve_type: str = "Infer from curve name",
    scenario: str = "Infer from curve name",
) -> pd.DataFrame:
    clean = clean_dataframe(df)
    id_cols = [depth_col]
    long = clean.melt(id_vars=id_cols, value_vars=value_cols, var_name="Curve_Name", value_name="Value")
    long = long.rename(columns={depth_col: "Depth"})
    long["Unit"] = clean_unit(unit)
    long["Depth_Type"] = clean_depth_type(depth_type)
    long["Curve_Type"] = [infer_curve_type(x) if curve_type == "Infer from curve name" else curve_type for x in long["Curve_Name"]]
    long["Scenario"] = [infer_scenario(x) if scenario == "Infer from curve name" else scenario for x in long["Curve_Name"]]
    return long.dropna(subset=["Depth", "Curve_Name", "Value"])


def normalize_long_curves(
    df: pd.DataFrame,
    depth_col: str,
    curve_name_col: str,
    value_col: str,
    unit_col: str | None = None,
    depth_type_col: str | None = None,
    curve_type_col: str | None = None,
    scenario_col: str | None = None,
    default_unit: str = "sg",
    default_depth_type: str = "TVDRKB",
    default_curve_type: str = "Infer from curve name",
    default_scenario: str = "Infer from curve name",
) -> pd.DataFrame:
    clean = clean_dataframe(df)
    out = pd.DataFrame(
        {
            "Depth": pd.to_numeric(clean[depth_col], errors="coerce"),
            "Curve_Name": clean[curve_name_col].astype(str).str.strip(),
            "Value": pd.to_numeric(clean[value_col], errors="coerce"),
        }
    )
    if unit_col and unit_col in clean.columns:
        out["Unit"] = clean[unit_col].map(clean_unit)
    else:
        out["Unit"] = clean_unit(default_unit)

    if depth_type_col and depth_type_col in clean.columns:
        out["Depth_Type"] = clean[depth_type_col].map(clean_depth_type)
    else:
        out["Depth_Type"] = clean_depth_type(default_depth_type)

    if curve_type_col and curve_type_col in clean.columns:
        out["Curve_Type"] = clean[curve_type_col].fillna("Custom").astype(str)
    else:
        out["Curve_Type"] = [infer_curve_type(x) if default_curve_type == "Infer from curve name" else default_curve_type for x in out["Curve_Name"]]

    if scenario_col and scenario_col in clean.columns:
        out["Scenario"] = clean[scenario_col].fillna("User").astype(str)
    else:
        out["Scenario"] = [infer_scenario(x) if default_scenario == "Infer from curve name" else default_scenario for x in out["Curve_Name"]]

    return out.dropna(subset=["Depth", "Curve_Name", "Value"])


def calculate_curve_equivalents(long_df: pd.DataFrame, survey_df: pd.DataFrame, datum: DatumSettings) -> pd.DataFrame:
    """Attach MD/TVDRKB/TVDSS and convert SG/bar values for a normalized long curve table."""
    rows = []
    for depth_type, group in long_df.groupby("Depth_Type", dropna=False):
        depth_type_clean = clean_depth_type(depth_type)
        depths = interpolate_survey_for_depths(group["Depth"], depth_type_clean, survey_df, datum)
        merged = group.reset_index(drop=True).copy()
        merged["depth_input"] = depths["depth_input"].values
        merged["md_m"] = depths["md_m"].values
        merged["tvdrkb_m"] = depths["tvdrkb_m"].values
        merged["tvdss_m"] = depths["tvdss_m"].values
        rows.append(merged)
    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True)
    out["unit_original"] = out["Unit"].map(clean_unit)
    out["depth_type"] = out["Depth_Type"].map(clean_depth_type)
    out["value_original"] = pd.to_numeric(out["Value"], errors="coerce")
    out["value_sg"] = np.nan
    out["value_bar"] = np.nan

    mask_sg = out["unit_original"].eq("sg")
    mask_bar = out["unit_original"].eq("bar")
    out.loc[mask_sg, "value_sg"] = out.loc[mask_sg, "value_original"]
    out.loc[mask_sg, "value_bar"] = sg_to_bar(out.loc[mask_sg, "value_original"], out.loc[mask_sg, "tvdrkb_m"])
    out.loc[mask_bar, "value_bar"] = out.loc[mask_bar, "value_original"]
    out.loc[mask_bar, "value_sg"] = bar_to_sg(out.loc[mask_bar, "value_original"], out.loc[mask_bar, "tvdrkb_m"])
    return out



def parse_null_values(text: str | None) -> list[float | str]:
    """Parse a comma-separated missing-value list from the UI."""
    if not text:
        return []
    values: list[float | str] = []
    for item in str(text).split(','):
        item = item.strip()
        if not item:
            continue
        try:
            values.append(float(item))
        except ValueError:
            values.append(item)
    return values


def apply_null_values(series: pd.Series, null_values: list[float | str]) -> pd.Series:
    """Convert user-defined null/sentinel values such as -999.25 to NA."""
    out = series.copy()
    if not null_values:
        return out
    numeric = pd.to_numeric(out, errors="coerce")
    mask = pd.Series(False, index=out.index)
    for val in null_values:
        if isinstance(val, (int, float)):
            mask = mask | np.isclose(numeric.astype(float), float(val), equal_nan=False)
        else:
            mask = mask | out.astype(str).str.strip().str.lower().eq(str(val).strip().lower())
    out.loc[mask] = np.nan
    return out


def build_mapped_wide_curves(
    df: pd.DataFrame,
    depth_col: str,
    mapping_df: pd.DataFrame,
    default_depth_type: str = "TVDRKB",
    null_values: list[float | str] | None = None,
) -> pd.DataFrame:
    """Build a normalized long curve table from a per-column mapping table.

    Each included mapping row describes one source value column. This supports mixed units
    and custom curve names in a single import file.
    """
    clean = clean_dataframe(df)
    if depth_col not in clean.columns:
        raise ValueError(f"Depth column '{depth_col}' was not found.")
    depth = pd.to_numeric(apply_null_values(clean[depth_col], null_values or []), errors="coerce")
    rows: list[pd.DataFrame] = []
    if mapping_df is None or mapping_df.empty:
        return pd.DataFrame(columns=["Depth", "Curve_Name", "Value", "Unit", "Depth_Type", "Curve_Type", "Scenario", "Track"])

    for _, m in mapping_df.iterrows():
        include = bool(m.get("include", True))
        source_col = str(m.get("source_column", "")).strip()
        if not include or not source_col or source_col not in clean.columns or source_col == depth_col:
            continue
        values = pd.to_numeric(apply_null_values(clean[source_col], null_values or []), errors="coerce")
        curve_name = str(m.get("curve_name") or source_col).strip()
        unit = clean_unit(m.get("unit") or "sg")
        depth_type = clean_depth_type(m.get("depth_type") or default_depth_type)
        curve_type_raw = str(m.get("curve_type") or "Infer from curve name")
        scenario_raw = str(m.get("scenario") or "Infer from curve name")
        curve_type = infer_curve_type(curve_name) if curve_type_raw == "Infer from curve name" else curve_type_raw
        scenario = infer_scenario(curve_name) if scenario_raw == "Infer from curve name" else scenario_raw
        track = str(m.get("track") or "pressure")
        one = pd.DataFrame(
            {
                "Depth": depth,
                "Curve_Name": curve_name,
                "Value": values,
                "Unit": unit,
                "Depth_Type": depth_type,
                "Curve_Type": curve_type,
                "Scenario": scenario,
                "Track": track,
            }
        )
        rows.append(one)
    if not rows:
        return pd.DataFrame(columns=["Depth", "Curve_Name", "Value", "Unit", "Depth_Type", "Curve_Type", "Scenario", "Track"])
    return pd.concat(rows, ignore_index=True).dropna(subset=["Depth", "Curve_Name", "Value"])


def prepare_interval_rows(
    df: pd.DataFrame,
    mapping: dict[str, str | None],
    defaults: dict[str, Any],
    table_type: str,
) -> list[dict[str, Any]]:
    """Prepare formation/lithology/casing rows from mapped columns."""
    clean = clean_dataframe(df)
    rows: list[dict[str, Any]] = []
    if table_type == "formations":
        for idx, r in clean.iterrows():
            name = r.get(mapping["name"])
            top = pd.to_numeric(r.get(mapping["top"]), errors="coerce")
            base = pd.to_numeric(r.get(mapping["base"]), errors="coerce")
            if pd.isna(name) or pd.isna(top) or pd.isna(base):
                continue
            rows.append(
                {
                    "name": str(name).strip(),
                    "top_depth": float(top),
                    "base_depth": float(base),
                    "depth_type": clean_depth_type(defaults.get("depth_type", "TVDRKB")),
                    "group_name": str(r.get(mapping.get("group"), "") or defaults.get("group_name", "")),
                    "display_label": str(r.get(mapping.get("label"), "") or name),
                    "color": str(r.get(mapping.get("color"), "") or defaults.get("color", "")),
                    "sort_order": int(idx),
                }
            )
    elif table_type == "lithology_intervals":
        for idx, r in clean.iterrows():
            lith = r.get(mapping["lithology"])
            top = pd.to_numeric(r.get(mapping["top"]), errors="coerce")
            base = pd.to_numeric(r.get(mapping["base"]), errors="coerce")
            if pd.isna(lith) or pd.isna(top) or pd.isna(base):
                continue
            rows.append(
                {
                    "lithology": str(lith).strip(),
                    "top_depth": float(top),
                    "base_depth": float(base),
                    "depth_type": clean_depth_type(defaults.get("depth_type", "TVDRKB")),
                    "color": str(r.get(mapping.get("color"), "") or defaults.get("color", "")),
                    "hatch": str(r.get(mapping.get("hatch"), "") or defaults.get("hatch", "")),
                    "source": str(r.get(mapping.get("source"), "") or defaults.get("source", "")),
                    "sort_order": int(idx),
                }
            )
    elif table_type == "casing_design":
        for idx, r in clean.iterrows():
            item = r.get(mapping["item"])
            top = pd.to_numeric(r.get(mapping["top"]), errors="coerce")
            shoe = pd.to_numeric(r.get(mapping["shoe"]), errors="coerce")
            if pd.isna(item) or pd.isna(top) or pd.isna(shoe):
                continue
            rows.append(
                {
                    "item": str(item).strip(),
                    "top_depth": float(top),
                    "shoe_depth": float(shoe),
                    "depth_type": clean_depth_type(defaults.get("depth_type", "TVDRKB")),
                    "hole_size": str(r.get(mapping.get("hole_size"), "") or ""),
                    "casing_size": str(r.get(mapping.get("casing_size"), "") or ""),
                    "label": str(r.get(mapping.get("label"), "") or item),
                    "sort_order": int(idx),
                }
            )
    else:
        raise ValueError(f"Unsupported table type: {table_type}")
    return rows
