from __future__ import annotations

import io
import inspect
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from wellplot.database import (
    append_table,
    create_import_batch,
    export_project_summary,
    get_conn,
    init_db,
    insert_curve_points,
    load_curve_series,
    load_datum,
    load_latest_survey,
    load_project_metadata,
    load_table,
    load_surveys,
    load_survey_points,
    replace_table,
    reset_project_database,
    replace_editable_table,
    replace_survey_points_from_df,
    quick_add_lithology_interval,
    normalize_lithology_intervals,
    delete_lithology_interval_at_depth,
    split_lithology_interval_at_depth,
    export_lithology_predict_dataframe,
    save_datum,
    save_project_metadata,
    save_survey,
    set_active_survey,
    update_survey_metadata_from_df,
    update_curve_points_from_df,
    update_curve_series_from_df,
    upsert_curve_series,
)
from wellplot.importers import (
    apply_null_values,
    build_mapped_wide_curves,
    calculate_curve_equivalents,
    clean_dataframe,
    get_excel_sheets,
    normalize_long_curves,
    parse_null_values,
    prepare_interval_rows,
    read_uploaded_table,
    wide_to_long_curves,
)
from wellplot.plotting import INTERNAL_TEMPLATE_NAMES, PlotConfig, build_well_plot, figure_to_bytes
from wellplot.survey import prepare_imported_survey
from wellplot.units import DEPTH_TYPES, DatumSettings, clean_depth_type, clean_unit
from wellplot.lithology_engine import NPD_LITHOLOGY_STYLES, default_lithology_style

APP_DIR = Path(__file__).resolve().parent
PROJECTS_DIR = APP_DIR / "projects"
OUTPUT_DIR = APP_DIR / "output"
PROJECTS_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

st.set_page_config(page_title="WellPlot Studio", layout="wide", page_icon="📈")


def get_db_path() -> Path:
    default = str(PROJECTS_DIR / "active_project.sqlite")
    db_path = st.sidebar.text_input("Project database", value=st.session_state.get("db_path", default))
    st.session_state["db_path"] = db_path
    return Path(db_path)


@st.cache_data(show_spinner=False)
def _read_bytes_to_df(file_name: str, data: bytes, sheet_name: str | None = None) -> pd.DataFrame:
    """Legacy simple reader retained for direct first-row-header files."""
    file_like = io.BytesIO(data)
    if file_name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return pd.read_excel(file_like, sheet_name=sheet_name or 0)
    return pd.read_csv(file_like)


@st.cache_data(show_spinner=False)
def _read_raw_uploaded_table(file_name: str, data: bytes, sheet_name: str | None = None) -> pd.DataFrame:
    """Read all rows without assuming where the real header starts.

    This is needed for exported engineering workbooks where row 1 is a title,
    row 2 is curve names, row 3 is units, and data starts on row 4.
    """
    file_like = io.BytesIO(data)
    if file_name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return pd.read_excel(file_like, sheet_name=sheet_name or 0, header=None, dtype=object)
    return pd.read_csv(file_like, header=None, dtype=object)


@st.cache_data(show_spinner=False)
def _excel_sheets(file_name: str, data: bytes) -> list[str]:
    if not file_name.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return []
    return list(pd.ExcelFile(io.BytesIO(data)).sheet_names)


def _excel_col_name(idx: int) -> str:
    """Convert a zero-based column index to Excel-style letters."""
    idx += 1
    letters = ""
    while idx:
        idx, rem = divmod(idx - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _make_unique_columns(headers: list[object]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for i, h in enumerate(headers):
        if pd.isna(h) or str(h).strip() == "":
            base = f"Column_{_excel_col_name(i)}"
        else:
            base = str(h).strip()
        count = seen.get(base, 0)
        seen[base] = count + 1
        out.append(base if count == 0 else f"{base}_{count + 1}")
    return out


def _guess_header_row(raw: pd.DataFrame) -> int:
    """Return a 1-based likely header row."""
    depth_terms = {"depth", "dept", "md", "tvd", "tvdrkb", "tvdss", "tvdmsl"}
    max_rows = min(len(raw), 20)
    for idx in range(max_rows):
        values = [str(v).strip().lower() for v in raw.iloc[idx].dropna().tolist()]
        joined = " ".join(values)
        if any(term in joined for term in depth_terms):
            return idx + 1
    return 1


def _looks_like_units_row(raw: pd.DataFrame, row_idx_zero_based: int) -> bool:
    if row_idx_zero_based < 0 or row_idx_zero_based >= len(raw):
        return False
    unit_terms = {"m", "meter", "metre", "meters", "metres", "sg", "s.g.", "bar", "bars", "mpa", "psi", "deg", "degree", "degrees"}
    vals = [str(v).strip().lower() for v in raw.iloc[row_idx_zero_based].dropna().tolist()]
    if not vals:
        return False
    hits = sum(1 for v in vals if v in unit_terms)
    return hits >= max(1, int(0.25 * len(vals)))


def parse_uploaded_table_with_row_settings(uploaded_file, key_prefix: str) -> tuple[pd.DataFrame, dict[str, str], list[float | str]] | None:
    """Read CSV/XLSX with user-controlled sheet, header row, units row and data start row."""
    if not uploaded_file:
        return None
    data = uploaded_file.getvalue()
    sheets = _excel_sheets(uploaded_file.name, data)
    sheet = None
    if sheets:
        sheet = st.selectbox("Sheet", sheets, key=f"{key_prefix}_sheet")
    try:
        raw = _read_raw_uploaded_table(uploaded_file.name, data, sheet)
    except Exception as exc:
        st.error(f"Could not read file: {exc}")
        return None

    raw = raw.dropna(how="all")
    if raw.empty:
        st.warning("The selected sheet/file appears to be empty.")
        return None

    max_row = int(len(raw))
    default_header = min(max(_guess_header_row(raw), 1), max_row)
    guessed_units = default_header + 1 if _looks_like_units_row(raw, default_header) else 0
    default_data_start = min(max((guessed_units or default_header) + 1, 1), max_row)

    with st.expander("Reader settings: header row, units row and data start", expanded=True):
        st.caption("Rows use Excel-style 1-based numbering. This lets you ignore title rows and separate unit rows.")
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            header_row = st.number_input("Header row", min_value=1, max_value=max_row, value=default_header, step=1, key=f"{key_prefix}_header_row")
        with c2:
            units_row = st.number_input("Units row, 0 if none", min_value=0, max_value=max_row, value=min(guessed_units, max_row), step=1, key=f"{key_prefix}_units_row")
        with c3:
            data_start = st.number_input("Data starts on row", min_value=1, max_value=max_row, value=default_data_start, step=1, key=f"{key_prefix}_data_start")
        with c4:
            data_end = st.number_input("Data ends on row, 0 = last", min_value=0, max_value=max_row, value=0, step=1, key=f"{key_prefix}_data_end")
        null_text = st.text_input(
            "Treat these values as missing/null",
            value="-999.25, -999.0, -999, NaN, nan",
            key=f"{key_prefix}_nulls",
        )
        show_raw = st.checkbox("Show raw row-numbered preview", value=False, key=f"{key_prefix}_show_raw")
        if show_raw:
            preview = raw.head(40).copy()
            preview.columns = [_excel_col_name(i) for i in range(len(preview.columns))]
            preview.insert(0, "Excel_Row", range(1, len(preview) + 1))
            st.dataframe(preview, use_container_width=True)

    header_idx = int(header_row) - 1
    units_idx = int(units_row) - 1 if int(units_row) > 0 else None
    start_idx = int(data_start) - 1
    end_idx = int(data_end) if int(data_end) > 0 else None

    columns = _make_unique_columns(raw.iloc[header_idx].tolist())
    body = raw.iloc[start_idx:end_idx].copy()
    body.columns = columns
    body = clean_dataframe(body)

    null_values = parse_null_values(null_text)
    for col in body.columns:
        body[col] = apply_null_values(body[col], null_values)

    unit_map: dict[str, str] = {}
    if units_idx is not None and 0 <= units_idx < len(raw):
        unit_values = raw.iloc[units_idx].tolist()
        for col, unit in zip(columns, unit_values):
            unit_map[col] = "" if pd.isna(unit) else str(unit).strip()

    st.caption("Parsed table preview after applying the selected header/units/data rows.")
    st.dataframe(body.head(50), use_container_width=True)
    if unit_map:
        unit_preview = pd.DataFrame({"column": list(unit_map.keys()), "unit_row_value": list(unit_map.values())})
        with st.expander("Detected units from units row", expanded=False):
            st.dataframe(unit_preview, use_container_width=True, hide_index=True)
    return body, unit_map, null_values


def file_to_df(uploaded_file, key_prefix: str) -> pd.DataFrame | None:
    parsed = parse_uploaded_table_with_row_settings(uploaded_file, key_prefix)
    if parsed is None:
        return None
    return parsed[0]


def column_or_none(df: pd.DataFrame, label: str, key: str, default: str | None = None) -> str | None:
    options = [""] + list(df.columns)
    idx = options.index(default) if default in options else 0
    selected = st.selectbox(label, options, index=idx, key=key)
    return selected or None


def parse_pasted_table(text: str, delimiter: str = "Auto") -> pd.DataFrame:
    """Parse copied Excel/CSV text into a DataFrame."""
    if not text or not text.strip():
        return pd.DataFrame()
    sep_map = {
        "Auto": None,
        "Tab": "\t",
        "Comma": ",",
        "Semicolon": ";",
        "Whitespace": r"\s+",
    }
    sep = sep_map.get(delimiter, None)
    buffer = io.StringIO(text.strip())
    if sep is None:
        try:
            return pd.read_csv(buffer, sep=None, engine="python")
        except Exception:
            buffer = io.StringIO(text.strip())
            return pd.read_csv(buffer, sep="\t", engine="python")
    return pd.read_csv(buffer, sep=sep, engine="python")


def _safe_project_filename(name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name or "project")).strip("._")
    return safe or "project"


def sidebar_project_tools(conn, db_path: Path) -> None:
    with st.sidebar.expander("Project tools", expanded=False):
        st.caption("Use this when you want to start fresh with a clean project database.")
        new_name = st.text_input("New project file name", value="new_wellplot_project", key="new_project_name")
        overwrite = st.checkbox("Overwrite if file exists", value=False, key="overwrite_new_project")
        if st.button("Start fresh project", key="start_fresh_project"):
            new_path = PROJECTS_DIR / f"{_safe_project_filename(new_name)}.sqlite"
            if new_path.exists() and not overwrite:
                st.warning("That project file already exists. Tick overwrite or choose another name.")
            else:
                if new_path.exists():
                    new_path.unlink()
                init_db(new_path)
                st.session_state["db_path"] = str(new_path)
                st.success(f"Created fresh project: {new_path.name}")
                st.rerun()
        st.divider()
        confirm = st.checkbox("Confirm clear current imported data", value=False, key="confirm_clear_current")
        if st.button("Clear imported data in current project", key="clear_current_project", disabled=not confirm):
            reset_project_database(conn, keep_project_details=True)
            st.success("Current project imported data cleared. Project details and datum settings were kept.")
            st.rerun()
        st.caption(f"Current DB: {db_path}")


def page_project(conn) -> None:
    st.header("Project & Datum")
    metadata = load_project_metadata(conn)
    datum = load_datum(conn)

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Project")
        project_name = st.text_input("Project name", metadata.get("project_name", ""))
        well_name = st.text_input("Well name", metadata.get("well_name", ""))
        analyst = st.text_input("Analyst", metadata.get("analyst", ""))
        notes = st.text_area("Notes", metadata.get("notes", ""), height=120)
        if st.button("Save project details"):
            save_project_metadata(
                conn,
                {"project_name": project_name, "well_name": well_name, "analyst": analyst, "notes": notes},
            )
            st.success("Project details saved.")

    with col2:
        st.subheader("Datum settings")
        rkb = st.number_input("RKB / KB elevation above MSL (m)", value=float(datum.rkb_elevation_m), step=0.1)
        water_depth = st.number_input("Water depth below MSL (m)", value=float(datum.water_depth_m), step=0.1)
        auto_seabed = rkb + water_depth
        seabed = st.number_input("Seabed TVDRKB (m)", value=float(datum.resolved_seabed_tvd_rkb()), step=0.1)
        st.caption(f"Auto seabed from RKB + water depth would be {auto_seabed:.1f} m TVDRKB.")
        default_depth = st.selectbox("Default display depth", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)))
        if st.button("Save datum settings"):
            save_datum(conn, DatumSettings(rkb, water_depth, seabed, default_depth))
            st.success("Datum settings saved.")

    st.subheader("Project summary")
    st.json(export_project_summary(conn), expanded=False)


def import_curves(conn) -> None:
    st.subheader("Import pressure / stress / custom curves")
    st.write(
        "Supports messy Excel exports with title rows, unit rows and custom curve columns. "
        "Imported points are appended as a new batch; duplicate curve/depth points plot using the latest import."
    )
    uploaded = st.file_uploader("Upload curve CSV or Excel", type=["csv", "xlsx", "xlsm", "xls"], key="curves_upload")
    parsed = parse_uploaded_table_with_row_settings(uploaded, "curves")
    if parsed is None:
        return
    df, unit_map, null_values = parsed

    format_type = st.radio(
        "Curve table format",
        ["Mapped wide format", "Long format"],
        horizontal=True,
        help="Use mapped wide format for files where each curve is a separate column, like DEPTH, PPexp, FGExp, SHMINexp.",
    )
    datum = load_datum(conn)
    survey = load_latest_survey(conn)

    if format_type == "Mapped wide format":
        cols = list(df.columns)
        depth_candidates = [i for i, c in enumerate(cols) if str(c).strip().lower() in {"depth", "dept", "tvd", "tvdrkb", "tvd/KB(m)".lower(), "md"}]
        depth_index = depth_candidates[0] if depth_candidates else 0
        depth_col = st.selectbox("Depth column", cols, index=depth_index, key="mapped_depth_col")
        depth_type = st.selectbox(
            "Depth type for this depth column",
            DEPTH_TYPES,
            index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)),
            key="mapped_depth_type",
        )
        candidate_value_cols = [c for c in cols if c != depth_col]
        st.caption("Map each imported curve column. Untick anything you do not want to import.")
        mapping_default = pd.DataFrame(
            {
                "include": [True for _ in candidate_value_cols],
                "source_column": candidate_value_cols,
                "curve_name": [str(c) for c in candidate_value_cols],
                "unit": ["bar" if str(unit_map.get(c, "")).strip().lower() in {"bar", "bars", "bara", "barg"} else "sg" for c in candidate_value_cols],
                "depth_type": [depth_type for _ in candidate_value_cols],
                "curve_type": ["Infer from curve name" for _ in candidate_value_cols],
                "scenario": ["Infer from curve name" for _ in candidate_value_cols],
                "track": ["pressure" for _ in candidate_value_cols],
            }
        )
        edited_map = st.data_editor(
            mapping_default,
            key="mapped_curve_editor",
            use_container_width=True,
            hide_index=True,
            column_config={
                "include": st.column_config.CheckboxColumn("Import"),
                "source_column": st.column_config.SelectboxColumn("Source column", options=candidate_value_cols, disabled=True),
                "curve_name": st.column_config.TextColumn("Curve name"),
                "unit": st.column_config.SelectboxColumn("Unit", options=["sg", "bar"]),
                "depth_type": st.column_config.SelectboxColumn("Depth type", options=DEPTH_TYPES),
                "curve_type": st.column_config.SelectboxColumn("Curve type", options=["Infer from curve name", "PP", "SHMIN", "FG", "OBG", "SFG", "Inclination", "Custom"]),
                "scenario": st.column_config.SelectboxColumn("Scenario", options=["Infer from curve name", "Expected", "High", "Low", "Base", "User", "Other"]),
                "track": st.column_config.SelectboxColumn("Track", options=["pressure", "inclination", "custom"]),
            },
        )
        notes = st.text_input("Import notes", value="Mapped wide curve import")
        if not st.button("Append mapped curve data"):
            return
        try:
            long_df = build_mapped_wide_curves(df, depth_col, edited_map, depth_type, null_values)
            if long_df.empty:
                st.warning("No valid curve points were found. Check the depth column, mapped columns and null-value settings.")
                return
            calc = calculate_curve_equivalents(long_df, survey, datum)
            batch_id = create_import_batch(conn, "curves", uploaded.name if uploaded else "", notes)
            count = 0
            for curve_name, group in calc.groupby("Curve_Name"):
                first = group.iloc[0]
                curve_id = upsert_curve_series(
                    conn,
                    curve_name=str(curve_name),
                    curve_type=str(first.get("Curve_Type", "Custom")),
                    scenario=str(first.get("Scenario", "User")),
                    unit=str(first.get("Unit", "sg")),
                    depth_type=str(first.get("Depth_Type", datum.default_depth_basis)),
                    track=str(first.get("Track", "pressure")),
                )
                count += insert_curve_points(conn, curve_id, group, batch_id)
            st.success(f"Imported {count} curve points from {calc['Curve_Name'].nunique()} curve(s).")
            if calc["tvdrkb_m"].isna().any():
                st.warning("Some curve points have no TVDRKB. If these were MD-based, import a survey first so SG/bar conversions can be calculated.")
        except Exception as exc:
            st.error(f"Curve import failed: {exc}")
        return

    # Long format import path.
    with st.form("curve_import_form"):
        depth_col = st.selectbox("Depth column", list(df.columns), key="long_depth_col")
        curve_name_col = st.selectbox("Curve name column", list(df.columns), key="long_name_col")
        value_col = st.selectbox("Value column", list(df.columns), key="long_value_col")
        unit_col = column_or_none(df, "Unit column optional", "long_unit_col")
        depth_type_col = column_or_none(df, "Depth type column optional", "long_depth_type_col")
        curve_type_col = column_or_none(df, "Curve type column optional", "long_curve_type_col")
        scenario_col = column_or_none(df, "Scenario column optional", "long_scenario_col")
        default_depth_type = st.selectbox("Default depth type", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)), key="long_default_depth")
        default_unit = st.selectbox("Default unit", ["sg", "bar"], key="long_default_unit")
        default_curve_type = st.selectbox("Default curve type", ["Infer from curve name", "PP", "SHMIN", "FG", "OBG", "SFG", "Inclination", "Custom"], key="long_default_curve_type")
        default_scenario = st.selectbox("Default scenario", ["Infer from curve name", "Expected", "High", "Low", "Base", "User", "Other"], key="long_default_scenario")
        notes = st.text_input("Import notes", value="Long curve import")
        submitted = st.form_submit_button("Append curve data")

    if not submitted:
        return
    try:
        long_df = normalize_long_curves(
            df,
            depth_col=depth_col,
            curve_name_col=curve_name_col,
            value_col=value_col,
            unit_col=unit_col,
            depth_type_col=depth_type_col,
            curve_type_col=curve_type_col,
            scenario_col=scenario_col,
            default_unit=default_unit,
            default_depth_type=default_depth_type,
            default_curve_type=default_curve_type,
            default_scenario=default_scenario,
        )
        if long_df.empty:
            st.warning("No valid curve points were found. Check the column mapping and null-value settings.")
            return
        calc = calculate_curve_equivalents(long_df, survey, datum)
        batch_id = create_import_batch(conn, "curves", uploaded.name if uploaded else "", notes)
        count = 0
        for curve_name, group in calc.groupby("Curve_Name"):
            first = group.iloc[0]
            curve_id = upsert_curve_series(
                conn,
                curve_name=str(curve_name),
                curve_type=str(first.get("Curve_Type", "Custom")),
                scenario=str(first.get("Scenario", "User")),
                unit=str(first.get("Unit", "sg")),
                depth_type=str(first.get("Depth_Type", datum.default_depth_basis)),
                track="pressure",
            )
            count += insert_curve_points(conn, curve_id, group, batch_id)
        st.success(f"Imported {count} curve points from {calc['Curve_Name'].nunique()} curve(s).")
        if calc["tvdrkb_m"].isna().any():
            st.warning("Some curve points have no TVDRKB. If these were MD-based, import a survey first so SG/bar conversions can be calculated.")
    except Exception as exc:
        st.error(f"Curve import failed: {exc}")


def import_survey(conn) -> None:
    st.subheader("Import survey / trajectory")
    datum = load_datum(conn)
    uploaded = st.file_uploader("Upload survey CSV or Excel", type=["csv", "xlsx", "xlsm", "xls"], key="survey_upload")
    df = file_to_df(uploaded, "survey")
    if df is None:
        return
    st.dataframe(df.head(50), use_container_width=True)

    with st.form("survey_import_form"):
        md_col = st.selectbox("MD column", list(df.columns), key="survey_md")
        inc_col = column_or_none(df, "Inclination column", "survey_inc")
        azi_col = column_or_none(df, "Azimuth column", "survey_azi")
        tvd_col = column_or_none(df, "TVD column optional", "survey_tvd")
        tvd_type = st.selectbox("TVD column datum", ["TVDRKB", "TVDSS", "TVDMSL"], key="survey_tvd_type")
        use_imported_tvd = st.checkbox("Use imported TVD if available", value=True)
        survey_name = st.text_input("Survey name", value="Main bore survey")
        submitted = st.form_submit_button("Import survey")

    if not submitted:
        return
    try:
        survey_df = prepare_imported_survey(df, md_col, inc_col, azi_col, datum, tvd_col, tvd_type, use_imported_tvd)
        method = "Imported TVD" if use_imported_tvd and tvd_col else "Minimum curvature"
        save_survey(conn, survey_df, survey_name=survey_name, source_file=uploaded.name if uploaded else "", calculation_method=method)
        st.success(f"Imported survey with {len(survey_df)} stations using {method}.")
        st.dataframe(survey_df.head(100), use_container_width=True)
    except Exception as exc:
        st.error(f"Survey import failed: {exc}")


def import_intervals(conn, table_type: str) -> None:
    labels = {
        "formations": "formation tops",
        "lithology_intervals": "lithology intervals",
        "casing_design": "casing design",
    }
    st.subheader(f"Import {labels[table_type]}")
    uploaded = st.file_uploader(f"Upload {labels[table_type]} CSV or Excel", type=["csv", "xlsx", "xlsm", "xls"], key=f"{table_type}_upload")
    df = file_to_df(uploaded, table_type)
    if df is None:
        return
    st.dataframe(df.head(50), use_container_width=True)
    datum = load_datum(conn)

    with st.form(f"{table_type}_form"):
        depth_type = st.selectbox("Depth type for interval depths", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)), key=f"{table_type}_depth_type")
        if table_type == "formations":
            name = st.selectbox("Formation name column", list(df.columns), key="form_name")
            top = st.selectbox("Top depth column", list(df.columns), key="form_top")
            base = st.selectbox("Base depth column", list(df.columns), key="form_base")
            group = column_or_none(df, "Group column optional", "form_group")
            label = column_or_none(df, "Display label column optional", "form_label")
            color = column_or_none(df, "Color column optional", "form_color")
            mapping = {"name": name, "top": top, "base": base, "group": group, "label": label, "color": color}
            defaults = {"depth_type": depth_type}
        elif table_type == "lithology_intervals":
            lithology = st.selectbox("Lithology column", list(df.columns), key="lith_lithology")
            top = st.selectbox("Top depth column", list(df.columns), key="lith_top")
            base = st.selectbox("Base depth column", list(df.columns), key="lith_base")
            color = column_or_none(df, "Color column optional", "lith_color")
            hatch = column_or_none(df, "Hatch column optional", "lith_hatch")
            source = column_or_none(df, "Source column optional", "lith_source")
            mapping = {"lithology": lithology, "top": top, "base": base, "color": color, "hatch": hatch, "source": source}
            defaults = {"depth_type": depth_type}
        else:
            item = st.selectbox("Item column", list(df.columns), key="casing_item")
            top = st.selectbox("Top depth column", list(df.columns), key="casing_top")
            shoe = st.selectbox("Shoe depth column", list(df.columns), key="casing_shoe")
            hole_size = column_or_none(df, "Hole size column optional", "casing_hole")
            casing_size = column_or_none(df, "Casing size column optional", "casing_size")
            label = column_or_none(df, "Label column optional", "casing_label")
            mapping = {"item": item, "top": top, "shoe": shoe, "hole_size": hole_size, "casing_size": casing_size, "label": label}
            defaults = {"depth_type": depth_type}
        mode = st.radio("Import mode", ["Replace existing", "Append"], horizontal=True, key=f"{table_type}_mode")
        submitted = st.form_submit_button("Import")

    if not submitted:
        return
    try:
        rows = prepare_interval_rows(df, mapping, defaults, table_type)
        count = replace_table(conn, table_type, rows) if mode == "Replace existing" else append_table(conn, table_type, rows)
        create_import_batch(conn, table_type, uploaded.name if uploaded else "", f"{mode} {labels[table_type]}")
        st.success(f"Imported {count} row(s).")
    except Exception as exc:
        st.error(f"Import failed: {exc}")


def page_import(conn) -> None:
    st.header("Import Data")
    tab1, tab2, tab3, tab4, tab5 = st.tabs(["Curves", "Survey", "Formations", "Lithology", "Casing"])
    with tab1:
        import_curves(conn)
    with tab2:
        import_survey(conn)
    with tab3:
        import_intervals(conn, "formations")
    with tab4:
        import_intervals(conn, "lithology_intervals")
    with tab5:
        import_intervals(conn, "casing_design")


def page_curve_manager(conn) -> None:
    st.header("Curve Manager")
    df = load_curve_series(conn)
    if df.empty:
        st.info("No curves imported yet.")
        return
    editable = df[["id", "visible", "curve_name", "display_name", "curve_type", "scenario", "track", "color", "line_style", "line_width"]].copy()
    st.caption("Colours can be typed as hex values, or use the colour helper below and then save settings.")
    edited = st.data_editor(
        editable,
        use_container_width=True,
        hide_index=True,
        disabled=["id", "curve_name"],
        column_config={
            "visible": st.column_config.CheckboxColumn("Visible"),
            "color": st.column_config.TextColumn("Colour / hex", help="Example: #B22222"),
            "curve_type": st.column_config.SelectboxColumn("Type", options=["PP", "SHMIN", "FG", "OBG", "SFG", "Inclination", "Custom"]),
            "scenario": st.column_config.SelectboxColumn("Scenario", options=["Expected", "High", "Low", "Base", "User", "Other"]),
            "track": st.column_config.SelectboxColumn("Track", options=["pressure", "inclination", "custom"]),
            "line_style": st.column_config.SelectboxColumn("Line style", options=["solid", "dashed", "dotted", "dashdot"]),
            "line_width": st.column_config.NumberColumn("Line width", min_value=0.2, max_value=5.0, step=0.1),
        },
    )

    with st.expander("Colour helper", expanded=False):
        curve_options = edited["curve_name"].astype(str).tolist()
        selected_curve = st.selectbox("Curve to colour", curve_options, key="color_helper_curve")
        current_color = str(edited.loc[edited["curve_name"].astype(str).eq(selected_curve), "color"].iloc[0] or "#666666")
        picked = st.color_picker("Pick colour", value=current_color if current_color.startswith("#") else "#666666", key="curve_color_picker")
        if st.button("Apply colour to selected curve"):
            row = edited.loc[edited["curve_name"].astype(str).eq(selected_curve)].iloc[0].copy()
            row["color"] = picked
            temp = pd.DataFrame([row])
            update_curve_series_from_df(conn, temp)
            st.success(f"Applied {picked} to {selected_curve}.")
            st.rerun()

    if st.button("Save curve settings"):
        update_curve_series_from_df(conn, edited)
        st.success("Curve settings saved.")

    st.subheader("Import history")
    batches = load_table(conn, "import_batches")
    if not batches.empty:
        st.dataframe(batches.sort_values("id", ascending=False), use_container_width=True)


def render_curve_manager_panel(conn, key_prefix: str = "plot_workspace") -> None:
    """Compact curve manager used beside the live plot preview."""
    df = load_curve_series(conn)
    if df.empty:
        st.info("No curves imported yet.")
        return

    editable = df[["id", "visible", "curve_name", "display_name", "curve_type", "scenario", "track", "color", "line_style", "line_width"]].copy()
    st.caption("Edit visibility, colour and line style here, then save and the plot refreshes.")
    edited = st.data_editor(
        editable,
        use_container_width=True,
        hide_index=True,
        disabled=["id", "curve_name"],
        key=f"{key_prefix}_curve_manager_editor",
        column_config={
            "visible": st.column_config.CheckboxColumn("Show"),
            "display_name": st.column_config.TextColumn("Label"),
            "curve_type": st.column_config.SelectboxColumn("Type", options=["PP", "SHMIN", "FG", "OBG", "SFG", "Inclination", "Custom"]),
            "scenario": st.column_config.SelectboxColumn("Scenario", options=["Expected", "High", "Low", "Base", "User", "Other"]),
            "track": st.column_config.SelectboxColumn("Track", options=["pressure", "inclination", "custom"]),
            "color": st.column_config.TextColumn("Colour", help="Hex colour, e.g. #B22222"),
            "line_style": st.column_config.SelectboxColumn("Style", options=["solid", "dashed", "dotted", "dashdot"]),
            "line_width": st.column_config.NumberColumn("Width", min_value=0.2, max_value=5.0, step=0.1),
        },
    )

    c1, c2 = st.columns([1, 1])
    with c1:
        if st.button("Save curve settings", type="primary", key=f"{key_prefix}_save_curves"):
            update_curve_series_from_df(conn, edited)
            st.success("Saved. Plot refreshed.")
            st.rerun()
    with c2:
        with st.popover("Colour picker"):
            curve_options = edited["curve_name"].astype(str).tolist()
            selected_curve = st.selectbox("Curve", curve_options, key=f"{key_prefix}_color_curve")
            current_color = str(edited.loc[edited["curve_name"].astype(str).eq(selected_curve), "color"].iloc[0] or "#666666")
            picked = st.color_picker("Pick colour", value=current_color if current_color.startswith("#") else "#666666", key=f"{key_prefix}_color_picker")
            if st.button("Apply", key=f"{key_prefix}_apply_color"):
                row = edited.loc[edited["curve_name"].astype(str).eq(selected_curve)].iloc[0].copy()
                row["color"] = picked
                update_curve_series_from_df(conn, pd.DataFrame([row]))
                st.success(f"Applied {picked} to {selected_curve}.")
                st.rerun()



def render_quick_add_curve_point(
    conn,
    *,
    curve_id: int,
    selected_curve: pd.Series,
    editor_depth_type: str,
    editor_unit: str,
    datum: DatumSettings,
    survey: pd.DataFrame,
    key_prefix: str,
    default_depth: float = 0.0,
    default_value: float = 1.0,
) -> None:
    """Add a single depth/value point without exposing database IDs.

    This is the fast Predict-style workflow: choose the curve, type depth and
    value, click Add Point, and the point is appended as a manual import batch.
    """
    with st.container(border=True):
        st.markdown("**Quick add point**")
        c1, c2, c3 = st.columns([1, 1, 0.9])
        with c1:
            new_depth = st.number_input(
                f"New depth ({editor_depth_type})",
                value=float(default_depth),
                step=0.1,
                format="%.2f",
                key=f"{key_prefix}_quick_add_depth",
            )
        with c2:
            new_value = st.number_input(
                f"New value ({editor_unit})",
                value=float(default_value),
                step=0.001 if editor_unit == "sg" else 1.0,
                format="%.4f" if editor_unit == "sg" else "%.2f",
                key=f"{key_prefix}_quick_add_value",
            )
        with c3:
            st.write("")
            st.write("")
            add_now = st.button("Add point", type="primary", key=f"{key_prefix}_quick_add_button")

        if add_now:
            try:
                long_df = pd.DataFrame({
                    "Depth": [float(new_depth)],
                    "Curve_Name": [selected_curve["curve_name"]],
                    "Value": [float(new_value)],
                    "Unit": [editor_unit],
                    "Depth_Type": [editor_depth_type],
                    "Curve_Type": [selected_curve.get("curve_type", "Custom")],
                    "Scenario": [selected_curve.get("scenario", "User")],
                    "Track": [selected_curve.get("track", "pressure")],
                })
                calc = calculate_curve_equivalents(long_df, survey, datum).reset_index(drop=True)
                batch_id = create_import_batch(
                    conn,
                    "manual_quick_add_point",
                    "quick add point",
                    f"Quick-added point to {selected_curve['curve_name']}",
                )
                insert_curve_points(conn, int(curve_id), calc, batch_id)
                st.success(f"Added {selected_curve['curve_name']} point at {new_depth:.2f} {editor_depth_type}.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not add point: {exc}")

def render_single_curve_editor_panel(conn, key_prefix: str = "plot_workspace") -> None:
    """Compact Predict-style single-channel editor used beside the live plot preview."""
    curve_series = load_curve_series(conn)
    if curve_series.empty:
        st.info("No curves imported yet. Import or paste curves first.")
        return

    curve_series = curve_series.sort_values(["track", "curve_name"]).reset_index(drop=True)
    curve_labels = [f"{r.curve_name}  [{r.curve_type} / {r.scenario}]" for r in curve_series.itertuples()]
    selected_label = st.selectbox("Curve/channel", curve_labels, key=f"{key_prefix}_single_curve_select")
    selected_idx = curve_labels.index(selected_label)
    selected_curve = curve_series.iloc[selected_idx]
    curve_id = int(selected_curve["id"])
    datum = load_datum(conn)
    survey = load_latest_survey(conn)

    c1, c2 = st.columns(2)
    with c1:
        editor_depth_type = st.selectbox(
            "Depth",
            DEPTH_TYPES,
            index=DEPTH_TYPES.index(clean_depth_type(selected_curve.get("default_depth_type", datum.default_depth_basis))),
            key=f"{key_prefix}_single_curve_depth_type",
        )
    with c2:
        default_unit = clean_unit(selected_curve.get("default_unit", "sg"))
        editor_unit = st.selectbox(
            "Value unit",
            ["sg", "bar"],
            index=["sg", "bar"].index(default_unit) if default_unit in ["sg", "bar"] else 0,
            key=f"{key_prefix}_single_curve_unit",
        )

    show_mode = st.selectbox("Rows", ["Latest active points", "All active points", "All points including inactive"], key=f"{key_prefix}_single_curve_show_mode")
    max_rows = st.number_input("Max rows", min_value=50, max_value=50000, value=2000, step=50, key=f"{key_prefix}_single_curve_max_rows")

    points = pd.read_sql_query(
        """
        SELECT cp.id, cp.depth_input, cp.depth_type, cp.md_m, cp.tvdrkb_m, cp.tvdss_m,
               cp.value_original, cp.unit_original, cp.value_sg, cp.value_bar, cp.active,
               cp.created_at, ib.imported_at
        FROM curve_points cp
        LEFT JOIN import_batches ib ON cp.import_batch_id = ib.id
        WHERE cp.curve_series_id = ?
        ORDER BY cp.depth_input, ib.imported_at, cp.id
        """,
        conn,
        params=(curve_id,),
    )

    if points.empty:
        display_points = pd.DataFrame(columns=points.columns)
    else:
        display_points = points.copy()
        if show_mode != "All points including inactive":
            display_points = display_points[display_points["active"].astype(bool)].copy()
        if show_mode == "Latest active points" and not display_points.empty:
            display_points = display_points.sort_values(["depth_input", "imported_at", "id"]).drop_duplicates(subset=["depth_input"], keep="last")
        display_points = display_points.head(int(max_rows)).copy()

    def _editor_depth(row):
        if editor_depth_type == "MD":
            return row.get("md_m") if pd.notna(row.get("md_m")) else row.get("depth_input")
        if editor_depth_type in {"TVDSS", "TVDMSL"}:
            return row.get("tvdss_m") if pd.notna(row.get("tvdss_m")) else row.get("depth_input")
        return row.get("tvdrkb_m") if pd.notna(row.get("tvdrkb_m")) else row.get("depth_input")

    if display_points.empty:
        edit_df = pd.DataFrame({"id": pd.Series(dtype="float"), "Depth": pd.Series(dtype="float"), "Value": pd.Series(dtype="float"), "SG": pd.Series(dtype="float"), "Bar": pd.Series(dtype="float"), "Active": pd.Series(dtype="bool"), "Delete": pd.Series(dtype="bool")})
    else:
        edit_df = pd.DataFrame({
            "id": display_points["id"].astype("Int64"),
            "Depth": display_points.apply(_editor_depth, axis=1),
            "Value": display_points["value_sg"] if editor_unit == "sg" else display_points["value_bar"],
            "SG": display_points["value_sg"],
            "Bar": display_points["value_bar"],
            "Active": display_points["active"].astype(bool),
            "Delete": False,
        })
    edit_df = edit_df.sort_values("Depth", na_position="last").reset_index(drop=True)
    if not edit_df.empty:
        last_row = edit_df.dropna(subset=["Depth", "Value"]).tail(1)
        default_depth = float(last_row["Depth"].iloc[0]) if not last_row.empty else 0.0
        default_value = float(last_row["Value"].iloc[0]) if not last_row.empty else (1.0 if editor_unit == "sg" else 0.0)
    else:
        default_depth = 0.0
        default_value = 1.0 if editor_unit == "sg" else 0.0
    render_quick_add_curve_point(
        conn,
        curve_id=curve_id,
        selected_curve=selected_curve,
        editor_depth_type=editor_depth_type,
        editor_unit=editor_unit,
        datum=datum,
        survey=survey,
        key_prefix=key_prefix,
        default_depth=default_depth,
        default_value=default_value,
    )

    st.caption(f"Editing `{selected_curve['curve_name']}`. Existing rows can be corrected or deactivated. Use **Quick add point** above for new depths; no database ID is required.")
    edited = st.data_editor(
        edit_df,
        use_container_width=True,
        hide_index=True,
        num_rows="fixed",
        key=f"{key_prefix}_single_curve_channel_editor",
        disabled=["id", "SG", "Bar"],
        column_config={
            "id": None,
            "Depth": st.column_config.NumberColumn(f"Depth ({editor_depth_type})", step=0.1, format="%.2f"),
            "Value": st.column_config.NumberColumn(f"Value ({editor_unit})", step=0.001 if editor_unit == "sg" else 1.0, format="%.4f" if editor_unit == "sg" else "%.2f"),
            "SG": st.column_config.NumberColumn("SG", format="%.4f"),
            "Bar": st.column_config.NumberColumn("Bar", format="%.2f"),
            "Active": st.column_config.CheckboxColumn("Active"),
            "Delete": st.column_config.CheckboxColumn("Delete"),
        },
    )

    if st.button("Save channel", type="primary", key=f"{key_prefix}_save_single_curve"):
        try:
            work = edited.copy()
            if "Active" not in work.columns:
                work["Active"] = True
            if "Delete" not in work.columns:
                work["Delete"] = False
            if "id" not in work.columns:
                work["id"] = pd.NA
            work["Depth"] = pd.to_numeric(work["Depth"], errors="coerce")
            work["Value"] = pd.to_numeric(work["Value"], errors="coerce")

            delete_ids = work.loc[work["Delete"].fillna(False).astype(bool) & work["id"].notna(), "id"].astype(int).tolist()
            for pid in delete_ids:
                conn.execute("UPDATE curve_points SET active = 0 WHERE id = ?", (pid,))
            conn.commit()

            keep = work[~work["Delete"].fillna(False).astype(bool)].dropna(subset=["Depth", "Value"]).copy()
            updated_count = 0
            inserted_count = 0
            if not keep.empty:
                long_df = pd.DataFrame({
                    "Depth": keep["Depth"],
                    "Curve_Name": selected_curve["curve_name"],
                    "Value": keep["Value"],
                    "Unit": editor_unit,
                    "Depth_Type": editor_depth_type,
                    "Curve_Type": selected_curve.get("curve_type", "Custom"),
                    "Scenario": selected_curve.get("scenario", "User"),
                    "Track": selected_curve.get("track", "pressure"),
                })
                calc = calculate_curve_equivalents(long_df, survey, datum).reset_index(drop=True)
                calc["active"] = keep["Active"].fillna(True).astype(bool).values
                calc["_point_id"] = keep["id"].values

                existing = calc[calc["_point_id"].notna()].copy()
                if not existing.empty:
                    upd = pd.DataFrame({
                        "id": existing["_point_id"].astype(int),
                        "depth_input": existing["depth_input"],
                        "depth_type": existing["depth_type"],
                        "md_m": existing["md_m"],
                        "tvdrkb_m": existing["tvdrkb_m"],
                        "tvdss_m": existing["tvdss_m"],
                        "value_original": existing["value_original"],
                        "unit_original": existing["unit_original"],
                        "value_sg": existing["value_sg"],
                        "value_bar": existing["value_bar"],
                        "active": existing["active"],
                    })
                    updated_count = update_curve_points_from_df(conn, upd)

                new_rows = calc[calc["_point_id"].isna()].copy()
                if not new_rows.empty:
                    batch_id = create_import_batch(conn, "manual_curve_channel_edit", "manual channel editor", f"Manual edits to {selected_curve['curve_name']}")
                    inserted_count = insert_curve_points(conn, curve_id, new_rows, batch_id)

            st.success(f"Saved {selected_curve['curve_name']}: updated {updated_count}, added {inserted_count}, deactivated {len(delete_ids)}.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save this curve: {exc}")

    if not edit_df.empty:
        csv_export = edit_df[["Depth", "Value", "SG", "Bar", "Active"]].to_csv(index=False).encode("utf-8")
        st.download_button("Download channel CSV", csv_export, file_name=f"{selected_curve['curve_name']}_channel.csv", mime="text/csv", key=f"{key_prefix}_channel_csv")



def _interval_column_config(table_name: str) -> dict:
    base_depth = st.column_config.NumberColumn("Top depth", step=0.1, format="%.2f")
    if table_name == "formations":
        return {
            "id": None,
            "name": st.column_config.TextColumn("Formation"),
            "top_depth": base_depth,
            "base_depth": st.column_config.NumberColumn("Base depth", step=0.1, format="%.2f"),
            "depth_type": st.column_config.SelectboxColumn("Depth type", options=DEPTH_TYPES),
            "group_name": st.column_config.TextColumn("Group"),
            "display_label": st.column_config.TextColumn("Display label"),
            "color": st.column_config.TextColumn("Colour", help="Hex colour, e.g. #EEF3F8"),
            "sort_order": st.column_config.NumberColumn("Sort", step=1),
        }
    if table_name == "lithology_intervals":
        return {
            "id": None,
            "lithology": st.column_config.TextColumn("Lithology"),
            "top_depth": base_depth,
            "base_depth": st.column_config.NumberColumn("Base depth", step=0.1, format="%.2f"),
            "depth_type": st.column_config.SelectboxColumn("Depth type", options=DEPTH_TYPES),
            "color": st.column_config.TextColumn("Colour", help="Hex colour, e.g. #F4D03F"),
            "hatch": st.column_config.SelectboxColumn("Pattern", options=["", "....", "---", "xx", "++", "oo", "//", "\\\\", "||", "--", "**"]),
            "source": st.column_config.TextColumn("Source"),
            "sort_order": st.column_config.NumberColumn("Sort", step=1),
        }
    return {
        "id": None,
        "item": st.column_config.TextColumn("Item"),
        "top_depth": base_depth,
        "shoe_depth": st.column_config.NumberColumn("Shoe depth", step=0.1, format="%.2f"),
        "depth_type": st.column_config.SelectboxColumn("Depth type", options=DEPTH_TYPES),
        "hole_size": st.column_config.TextColumn("Hole size"),
        "casing_size": st.column_config.TextColumn("Casing size"),
        "label": st.column_config.TextColumn("Label"),
        "sort_order": st.column_config.NumberColumn("Sort", step=1),
    }


def render_interval_editor_panel(conn, key_prefix: str = "plot_workspace") -> None:
    """Side-dock editor for formations/groups, lithology and casing."""
    table_names = {
        "Formations / groups": "formations",
        "Lithology intervals": "lithology_intervals",
        "Casing / hole sections": "casing_design",
    }
    label = st.selectbox("Table", list(table_names.keys()), key=f"{key_prefix}_interval_table_select")
    table = table_names[label]
    df = load_table(conn, table)
    if df.empty:
        if table == "formations":
            df = pd.DataFrame(columns=["name", "top_depth", "base_depth", "depth_type", "group_name", "display_label", "color", "sort_order"])
        elif table == "lithology_intervals":
            df = pd.DataFrame(columns=["lithology", "top_depth", "base_depth", "depth_type", "color", "hatch", "source", "sort_order"])
        else:
            df = pd.DataFrame(columns=["item", "top_depth", "shoe_depth", "depth_type", "hole_size", "casing_size", "label", "sort_order"])
    st.caption("Add, delete or edit rows here while the plot stays visible. Save to refresh the plot.")
    edited = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        key=f"{key_prefix}_interval_editor_{table}",
        column_config=_interval_column_config(table),
    )
    c1, c2 = st.columns([1, 1])
    with c1:
        if st.button("Save table", type="primary", key=f"{key_prefix}_save_interval_{table}"):
            try:
                count = replace_editable_table(conn, table, edited)
                create_import_batch(conn, f"manual_{table}", "plot workspace editor", f"Manual edit of {table}")
                st.success(f"Saved {count} row(s).")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save {table}: {exc}")
    with c2:
        if table == "formations":
            groups = sorted([g for g in edited.get("group_name", pd.Series(dtype=str)).dropna().astype(str).unique().tolist() if g.strip()]) if not edited.empty else []
            with st.popover("Groups"):
                st.write("Formation groups are edited in the **Group** column of the formation table.")
                if groups:
                    st.write(", ".join(groups))
                else:
                    st.write("No groups defined yet.")


def _extract_plotly_depth_range(chart_event) -> tuple[float | None, float | None]:
    """Return top/base depth from a Streamlit Plotly box-selection event.

    Streamlit has changed the exact event payload shape across versions, so this
    function accepts both dict-like and object-like states and falls back to
    selected marker y-values when the box payload is not present.
    """
    if chart_event is None:
        return None, None

    def _as_dict(obj):
        if obj is None:
            return {}
        if isinstance(obj, dict):
            return obj
        try:
            return dict(obj)
        except Exception:
            return {}

    state = _as_dict(chart_event)
    selection = state.get("selection") or getattr(chart_event, "selection", None)
    selection = _as_dict(selection)

    ys: list[float] = []
    for point in selection.get("points", []) or []:
        p = _as_dict(point)
        if "y" in p:
            try:
                ys.append(float(p["y"]))
            except Exception:
                pass

    # Some Streamlit/Plotly versions also provide the box coordinates.
    for box in selection.get("box", []) or []:
        b = _as_dict(box)
        y_obj = b.get("y")
        if isinstance(y_obj, (list, tuple)):
            for y in y_obj:
                try:
                    ys.append(float(y))
                except Exception:
                    pass
        for key in ("y0", "y1"):
            if key in b:
                try:
                    ys.append(float(b[key]))
                except Exception:
                    pass

    if len(ys) < 2:
        return None, None
    return min(ys), max(ys)


def render_lithology_drag_canvas(conn, top: float, base: float, depth_type: str, key_prefix: str) -> tuple[float | None, float | None]:
    """Interactive Plotly strip used for mouse-dragging a lithology interval."""
    try:
        import numpy as np
        import plotly.graph_objects as go
    except Exception as exc:
        st.warning(f"Interactive drag drawing needs Plotly. Install/update requirements, then restart. Details: {exc}")
        return None, None

    if base <= top:
        st.warning("Set a valid plot/depth range before using drag drawing.")
        return None, None

    existing = load_table(conn, "lithology_intervals")
    fig = go.Figure()

    # Add existing lithology intervals as background blocks.
    if not existing.empty:
        view = existing.copy()
        if "top_depth" in view.columns and "base_depth" in view.columns:
            view["top_depth"] = pd.to_numeric(view["top_depth"], errors="coerce")
            view["base_depth"] = pd.to_numeric(view["base_depth"], errors="coerce")
            view = view.dropna(subset=["top_depth", "base_depth"])
            for r in view.itertuples(index=False):
                rtop = max(float(getattr(r, "top_depth", top)), float(top))
                rbase = min(float(getattr(r, "base_depth", base)), float(base))
                if rbase <= rtop:
                    continue
                lith = str(getattr(r, "lithology", "Lithology"))
                color = str(getattr(r, "color", "#DDDDDD") or "#DDDDDD")
                fig.add_shape(
                    type="rect", x0=0.0, x1=1.0, y0=rtop, y1=rbase,
                    line={"width": 0.7, "color": "rgba(60,60,60,0.55)"},
                    fillcolor=color, opacity=0.55, layer="below",
                )
                mid = (rtop + rbase) / 2.0
                fig.add_annotation(x=0.5, y=mid, text=lith, showarrow=False, font={"size": 10}, opacity=0.75)

    # Dense selectable markers make the selected depth range reliable even when
    # Streamlit does not expose raw box y0/y1 values.
    n = max(60, min(500, int((float(base) - float(top)) / 2.0)))
    y_grid = np.linspace(float(top), float(base), n)
    fig.add_trace(
        go.Scatter(
            x=[0.5] * len(y_grid), y=y_grid, mode="markers", name="drag selection ruler",
            marker={"size": 8, "opacity": 0.04},
            hovertemplate="Depth: %{y:.2f} " + depth_type + "<extra></extra>",
            selected={"marker": {"opacity": 0.45, "size": 8}},
            unselected={"marker": {"opacity": 0.04}},
        )
    )

    fig.update_layout(
        height=520,
        margin={"l": 55, "r": 20, "t": 28, "b": 28},
        title="Drag a box over the lithology strip",
        dragmode="select",
        showlegend=False,
        selectdirection="v",
        xaxis={"range": [0, 1], "visible": False, "fixedrange": True},
        yaxis={"range": [float(base), float(top)], "title": depth_type, "fixedrange": False},
        plot_bgcolor="white",
    )

    kwargs = {"use_container_width": True, "key": f"{key_prefix}_lith_drag_canvas"}
    try:
        sig = inspect.signature(st.plotly_chart)
        if "on_select" in sig.parameters:
            chart_event = st.plotly_chart(fig, on_select="rerun", selection_mode="box", **kwargs)
        else:
            st.plotly_chart(fig, **kwargs)
            st.info("Your Streamlit version does not support Plotly box-selection events. Run `py -m pip install --user --upgrade -r requirements.txt` and restart WellPlot Studio.")
            chart_event = None
    except TypeError:
        st.plotly_chart(fig, **kwargs)
        st.info("Your Streamlit version does not support Plotly box-selection events. Update Streamlit from requirements.txt and restart WellPlot Studio.")
        chart_event = None

    return _extract_plotly_depth_range(chart_event)




def _snapshot_lithology_for_undo(conn, key: str = "lithology_undo_stack") -> None:
    """Store a small in-session undo snapshot before a lithology edit."""
    stack = st.session_state.setdefault(key, [])
    df = load_table(conn, "lithology_intervals")
    stack.append(df.to_dict("records"))
    if len(stack) > 20:
        del stack[0]


def _undo_last_lithology_edit(conn, key: str = "lithology_undo_stack") -> bool:
    stack = st.session_state.setdefault(key, [])
    if not stack:
        return False
    records = stack.pop()
    df = pd.DataFrame(records)
    replace_editable_table(conn, "lithology_intervals", df)
    return True

def render_lithology_draw_panel(conn, key_prefix: str = "plot_workspace") -> None:
    """Quick interval drawer for manually building a lithology column."""
    datum = load_datum(conn)
    existing = load_table(conn, "lithology_intervals")
    names = sorted([x for x in existing.get("lithology", pd.Series(dtype=str)).dropna().astype(str).unique().tolist() if x.strip()]) if not existing.empty else []
    st.caption("Manual lithology draw mode: drag a depth interval on the strip, then click Add dragged interval. Numeric top/base entry is still available as a fallback.")

    mode = st.radio("Lithology", ["Existing / typed", "Common list"], horizontal=True, key=f"{key_prefix}_lith_draw_mode")
    common = list(NPD_LITHOLOGY_STYLES.keys())
    if mode == "Common list":
        lith_name = st.selectbox("Lithology type", common, key=f"{key_prefix}_lith_draw_common")
    else:
        default_name = names[0] if names else "Sandstone"
        lith_name = st.text_input("Lithology type", value=default_name, key=f"{key_prefix}_lith_draw_name")

    c1, c2 = st.columns(2)
    with c1:
        top_default = float(st.session_state.get(f"{key_prefix}_lith_next_top", st.session_state.get("plot_top_depth", 0.0)))
        top_depth = st.number_input("Top depth", value=top_default, step=0.1, format="%.2f", key=f"{key_prefix}_lith_draw_top")
    with c2:
        base_default = float(st.session_state.get(f"{key_prefix}_lith_next_base", max(top_default + 10.0, top_default)))
        base_depth = st.number_input("Base depth", value=base_default, step=0.1, format="%.2f", key=f"{key_prefix}_lith_draw_base")
    c3, c4 = st.columns(2)
    with c3:
        depth_type = st.selectbox("Depth type", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)), key=f"{key_prefix}_lith_draw_depth_type")
    with c4:
        hatch = st.selectbox("Pattern", ["", "....", "---", "xx", "++", "oo", "//", "\\\\", "||", "--", "**"], key=f"{key_prefix}_lith_draw_hatch")
    default_style = default_lithology_style(lith_name)
    cstyle1, cstyle2 = st.columns([1, 1])
    with cstyle1:
        color = st.color_picker("Colour", value=default_style.get("color", "#F4D03F"), key=f"{key_prefix}_lith_draw_color")
    with cstyle2:
        overwrite_existing = st.checkbox("Overwrite/trim overlaps", value=True, key=f"{key_prefix}_lith_overwrite", help="Predict-style behaviour: new lithology replaces existing intervals over the selected depth range.")
    snap_to_formations = st.checkbox("Snap top/base to formation boundaries", value=True, key=f"{key_prefix}_lith_snap_to_formations")
    snap_tolerance = st.number_input("Snap tolerance", min_value=0.0, value=2.0, step=0.5, format="%.2f", key=f"{key_prefix}_lith_snap_tolerance", disabled=not snap_to_formations)

    draw_method = st.radio(
        "Drawing method",
        ["Mouse drag on chart", "Manual top/base entry"],
        horizontal=True,
        key=f"{key_prefix}_lith_draw_method",
    )

    selected_top = selected_base = None
    if draw_method == "Mouse drag on chart":
        st.caption("Click the box-select tool if needed, then drag vertically over the interval you want to add. The selected top/base will appear below.")
        canvas_top = float(st.session_state.get("plot_top_depth", top_depth))
        canvas_base = float(st.session_state.get("plot_base_depth", base_depth))
        selected_top, selected_base = render_lithology_drag_canvas(conn, canvas_top, canvas_base, depth_type, key_prefix)
        if selected_top is not None and selected_base is not None:
            st.session_state[f"{key_prefix}_lith_selected_top"] = float(selected_top)
            st.session_state[f"{key_prefix}_lith_selected_base"] = float(selected_base)

        saved_top = st.session_state.get(f"{key_prefix}_lith_selected_top")
        saved_base = st.session_state.get(f"{key_prefix}_lith_selected_base")
        if saved_top is not None and saved_base is not None:
            st.success(f"Selected interval: {float(saved_top):.2f}–{float(saved_base):.2f} {depth_type}")
        else:
            st.info("No interval selected yet. Drag a vertical box on the strip.")

        c5, c6 = st.columns([1, 1])
        with c5:
            add_dragged = st.button("Add dragged interval", type="primary", key=f"{key_prefix}_lith_draw_add_dragged")
        with c6:
            clear_sel = st.button("Clear selection", key=f"{key_prefix}_lith_draw_clear_selection")
        if clear_sel:
            st.session_state.pop(f"{key_prefix}_lith_selected_top", None)
            st.session_state.pop(f"{key_prefix}_lith_selected_base", None)
            st.rerun()
        if add_dragged:
            saved_top = st.session_state.get(f"{key_prefix}_lith_selected_top")
            saved_base = st.session_state.get(f"{key_prefix}_lith_selected_base")
            if saved_top is None or saved_base is None:
                st.error("Drag an interval on the lithology strip first.")
            else:
                try:
                    _snapshot_lithology_for_undo(conn)
                    quick_add_lithology_interval(conn, lith_name, float(saved_top), float(saved_base), depth_type, color, hatch, "manual_mouse_drag", overwrite=overwrite_existing, snap_tolerance=(snap_tolerance if snap_to_formations else None))
                    create_import_batch(conn, "manual_lithology_mouse_drag", "plot workspace", f"Mouse-drew lithology interval {lith_name}")
                    st.session_state.pop(f"{key_prefix}_lith_selected_top", None)
                    st.session_state.pop(f"{key_prefix}_lith_selected_base", None)
                    st.success(f"Added {lith_name}: {float(saved_top):.2f}–{float(saved_base):.2f} {depth_type}.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not add dragged lithology interval: {exc}")
    else:
        c5, c6 = st.columns([1, 1])
        with c5:
            add = st.button("Add lithology interval", type="primary", key=f"{key_prefix}_lith_draw_add")
        with c6:
            chain = st.checkbox("Next top = this base", value=True, key=f"{key_prefix}_lith_draw_chain")
        if add:
            try:
                _snapshot_lithology_for_undo(conn)
                quick_add_lithology_interval(conn, lith_name, float(top_depth), float(base_depth), depth_type, color, hatch, "manual_draw", overwrite=overwrite_existing, snap_tolerance=(snap_tolerance if snap_to_formations else None))
                create_import_batch(conn, "manual_lithology_draw", "plot workspace", f"Drew lithology interval {lith_name}")
                if chain:
                    st.session_state[f"{key_prefix}_lith_next_top"] = float(base_depth)
                    st.session_state[f"{key_prefix}_lith_next_base"] = float(base_depth) + max(1.0, float(base_depth) - float(top_depth))
                st.success(f"Added {lith_name}: {top_depth:.2f}–{base_depth:.2f} {depth_type}.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not add lithology interval: {exc}")

    with st.expander("Lithology editing tools", expanded=False):
        st.caption("Tools operate on the active lithology table. Depth uses the selected depth type above.")
        tool_depth = st.number_input("Edit depth", value=float(top_depth), step=0.1, format="%.2f", key=f"{key_prefix}_lith_tool_depth")
        t1, t2, t3, t4 = st.columns(4)
        with t1:
            if st.button("Split at depth", key=f"{key_prefix}_lith_split"):
                _snapshot_lithology_for_undo(conn)
                split_lithology_interval_at_depth(conn, float(tool_depth), depth_type)
                create_import_batch(conn, "manual_lithology_split", "lithology editor", f"Split lithology at {tool_depth}")
                st.rerun()
        with t2:
            if st.button("Delete at depth", key=f"{key_prefix}_lith_delete"):
                _snapshot_lithology_for_undo(conn)
                delete_lithology_interval_at_depth(conn, float(tool_depth), depth_type)
                create_import_batch(conn, "manual_lithology_delete", "lithology editor", f"Delete lithology at {tool_depth}")
                st.rerun()
        with t3:
            if st.button("Normalise / merge", key=f"{key_prefix}_lith_normalise"):
                _snapshot_lithology_for_undo(conn)
                normalize_lithology_intervals(conn)
                create_import_batch(conn, "manual_lithology_normalise", "lithology editor", "Normalised lithology intervals")
                st.rerun()
        with t4:
            if st.button("Undo", key=f"{key_prefix}_lith_undo"):
                if _undo_last_lithology_edit(conn):
                    create_import_batch(conn, "manual_lithology_undo", "lithology editor", "Undo lithology edit")
                    st.rerun()
                else:
                    st.info("No lithology undo snapshot available in this session.")
        predict_df = export_lithology_predict_dataframe(conn)
        st.download_button(
            "Download Predict-style lithology CSV",
            predict_df.to_csv(index=False).encode("utf-8"),
            file_name="predict_lithology_tab3.csv",
            mime="text/csv",
            key=f"{key_prefix}_predict_lith_csv",
        )

    with st.expander("Current lithology intervals", expanded=False):
        render_interval_editor_panel(conn, key_prefix=f"{key_prefix}_lith_draw_table")


def render_survey_editor_panel(conn, key_prefix: str = "plot_workspace") -> None:
    """Side-dock survey editor for imported survey metadata and stations."""
    surveys = load_surveys(conn)
    if surveys.empty:
        st.info("No surveys imported yet. Import or paste a survey first.")
        return
    st.caption("Edit survey names/active survey and station data. Save metadata and station edits separately.")
    meta_cols = [c for c in ["id", "active", "survey_name", "wellbore_name", "source_file", "calculation_method", "created_at"] if c in surveys.columns]
    edited_meta = st.data_editor(
        surveys[meta_cols],
        use_container_width=True,
        hide_index=True,
        disabled=["id", "created_at"],
        key=f"{key_prefix}_survey_meta_editor",
        column_config={"id": None, "active": st.column_config.CheckboxColumn("Active")},
    )
    if st.button("Save survey list", key=f"{key_prefix}_save_survey_meta"):
        try:
            count = update_survey_metadata_from_df(conn, edited_meta)
            st.success(f"Updated {count} survey record(s).")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save survey metadata: {exc}")

    active = load_surveys(conn)
    labels = [f"{int(r.id)} - {r.survey_name}{' (active)' if int(r.active) == 1 else ''}" for r in active.itertuples()]
    selected = st.selectbox("Survey stations to edit", labels, key=f"{key_prefix}_survey_points_select")
    survey_id = int(selected.split(" - ", 1)[0])
    points = load_survey_points(conn, survey_id)
    if points.empty:
        points = pd.DataFrame(columns=["md_m", "inc_deg", "azi_deg", "tvdrkb_m", "tvdss_m", "northing_m", "easting_m", "dogleg_deg_per_30m"])
    show_cols = [c for c in ["id", "md_m", "inc_deg", "azi_deg", "tvdrkb_m", "tvdss_m", "northing_m", "easting_m", "dogleg_deg_per_30m"] if c in points.columns]
    edited_points = st.data_editor(
        points[show_cols],
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        disabled=["id"],
        key=f"{key_prefix}_survey_points_editor",
        column_config={
            "id": None,
            "md_m": st.column_config.NumberColumn("MD", step=0.1, format="%.2f"),
            "inc_deg": st.column_config.NumberColumn("Inc", step=0.01, format="%.2f"),
            "azi_deg": st.column_config.NumberColumn("Azi", step=0.01, format="%.2f"),
            "tvdrkb_m": st.column_config.NumberColumn("TVDRKB", step=0.1, format="%.2f"),
            "tvdss_m": st.column_config.NumberColumn("TVDSS", step=0.1, format="%.2f"),
            "northing_m": st.column_config.NumberColumn("Northing", step=0.1, format="%.2f"),
            "easting_m": st.column_config.NumberColumn("Easting", step=0.1, format="%.2f"),
            "dogleg_deg_per_30m": st.column_config.NumberColumn("DLS / 30m", step=0.01, format="%.2f"),
        },
    )
    c1, c2 = st.columns([1, 1])
    with c1:
        if st.button("Save survey stations", type="primary", key=f"{key_prefix}_save_survey_points"):
            try:
                count = replace_survey_points_from_df(conn, survey_id, edited_points)
                create_import_batch(conn, "manual_survey_edit", "survey editor", f"Manual edit of survey {survey_id}")
                st.success(f"Saved {count} station(s).")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save survey stations: {exc}")
    with c2:
        if st.button("Make this survey active", key=f"{key_prefix}_make_active_survey"):
            set_active_survey(conn, survey_id)
            st.success("Active survey changed.")
            st.rerun()

def page_plot(conn) -> None:
    st.header("Plot Workspace")
    metadata = load_project_metadata(conn)
    datum = load_datum(conn)

    # Work out a sensible default plot range from imported data.
    depth_basis_default = clean_depth_type(datum.default_depth_basis)
    curves_for_range = pd.read_sql_query("SELECT tvdrkb_m, tvdss_m, md_m FROM curve_points WHERE active = 1", conn)
    if depth_basis_default == "MD":
        range_col = "md_m"
    elif depth_basis_default in {"TVDSS", "TVDMSL"}:
        range_col = "tvdss_m"
    else:
        range_col = "tvdrkb_m"
    vals = pd.to_numeric(curves_for_range.get(range_col, pd.Series(dtype=float)), errors="coerce").dropna()
    auto_top = float(vals.min()) if not vals.empty else 0.0
    auto_base = float(vals.max()) if not vals.empty else 4200.0

    st.caption("Curve manager and single-channel editing are now docked beside the live plot preview, so you can save changes and immediately see the result.")

    left, right = st.columns([0.42, 0.58], gap="large")

    with left:
        dock_mode = st.radio(
            "Dock",
            ["Plot setup", "Curve manager", "Edit one curve", "Edit intervals", "Draw lithology", "Edit survey", "Export notes"],
            horizontal=True,
            key="plot_workspace_dock_mode",
        )

        with st.container(border=True):
            if dock_mode == "Plot setup":
                st.subheader("Plot setup")
                plot_template = st.selectbox(
                    "Template type",
                    INTERNAL_TEMPLATE_NAMES,
                    help=(
                        "Templates are generic internal/report styles derived from the uploaded plot-style review. "
                        "Window templates shade the approximate PP-to-FG window when representative PP and FG curves are visible."
                    ),
                    key="plot_template_workspace",
                )
                template_notes = {
                    "Template A - PPFG Well Plan": "Default well-planning plot: PP, FG/SHMIN/OBG, casing, formations and optional shaded window.",
                    "Template A2 - Casing Seat / Well Architecture": "Casing-seat review: pressure window plus larger casing/well-architecture track.",
                    "Template B - PP Prediction Review": "Interpretation review: cleaner pressure track for PP evidence/calibration curves.",
                    "Template C - 1D MEM / WBS Full Track": "Dense internal geomechanics/WBS review with full tracks and plot-area/right legend.",
                    "Template D - Safe MW Window": "Clean engineering window showing lower/upper bounds and selected mud-window curves.",
                    "Template G - MPD/ECD Operational Window": "Operational planning style for static/dynamic MW/ECD/BHP profiles against PP/FG.",
                    "Template H - Journal/SPE Clean Figure": "Cleaner external figure with fewer tracks and publication-style grid.",
                    "Internal Dense PPFG Report": "Dense internal report style for many curves, full depth range and active legend management.",
                    "Management Summary": "Simplified shaded pressure-window plot for meetings and review packs.",
                }
                st.caption(template_notes.get(plot_template, "Legacy/simple plotting template."))

                c1, c2 = st.columns(2)
                with c1:
                    depth_basis = st.selectbox("Depth basis", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)), key="plot_depth_basis_workspace")
                    display_unit = st.selectbox("Display unit", ["sg", "bar"], key="plot_display_unit_workspace")
                    range_mode = st.radio("Depth range", ["Manual", "Use imported data extent"], key="plot_range_mode_workspace")
                    if range_mode == "Use imported data extent":
                        top_default, base_default = auto_top, auto_base
                    else:
                        top_default = float(st.session_state.get("plot_top_depth", auto_top))
                        base_default = float(st.session_state.get("plot_base_depth", auto_base))
                    top = st.number_input("Top depth", value=float(top_default), step=10.0, key="plot_top_depth")
                    base = st.number_input("Base depth", value=float(base_default), step=10.0, key="plot_base_depth")
                    st.caption(f"Data extent: {auto_top:.1f}–{auto_base:.1f} m")
                with c2:
                    default_x_min = 0.4 if st.session_state.get("plot_display_unit_workspace", "sg") == "sg" else 0.0
                    default_x_max = 2.4 if st.session_state.get("plot_display_unit_workspace", "sg") == "sg" else 1000.0
                    x_min = st.number_input("X-axis minimum", value=float(default_x_min), step=0.1 if st.session_state.get("plot_display_unit_workspace", "sg") == "sg" else 10.0, key="plot_x_min_workspace")
                    x_max = st.number_input("X-axis maximum", value=float(default_x_max), step=0.1 if st.session_state.get("plot_display_unit_workspace", "sg") == "sg" else 10.0, key="plot_x_max_workspace")
                    style = st.selectbox("Figure size", ["Publication", "PowerPoint", "Tall report", "A4 portrait", "A3 landscape"], key="plot_style_workspace")
                    title = st.text_input("Figure title", value=metadata.get("well_name") or metadata.get("project_name") or "WellPlot Studio", key="plot_title_workspace")
                    subtitle = st.text_input("Subtitle / note", value="", key="plot_subtitle_workspace")

                comparison_only = plot_template == "Curve comparison only"
                t1, t2, t3 = st.columns(3)
                with t1:
                    show_formations = st.checkbox("Formations", value=not comparison_only, key="plot_show_formations_workspace")
                    show_lithology = st.checkbox("Lithology", value=not comparison_only, key="plot_show_lithology_workspace")
                    show_lithology_legend = st.checkbox("Lithology legend", value=True, key="plot_show_lithology_legend_workspace")
                with t2:
                    show_casing = st.checkbox("Casing", value=not comparison_only, key="plot_show_casing_workspace")
                    show_lithology_labels = st.checkbox("Lithology text", value=False, key="plot_show_lithology_labels_workspace", help="Normally off; use the lithology legend instead.")
                    show_inclination = st.checkbox("Inclination", value=True, key="plot_show_inclination_workspace")
                with t3:
                    show_minor_grid = st.checkbox("Minor grid", value=plot_template in {"Classic dense well-planning", "Template C - 1D MEM / WBS Full Track", "Internal Dense PPFG Report", "Template G - MPD/ECD Operational Window"}, key="plot_show_minor_grid_workspace")
                    show_legend = st.checkbox("Legend", value=True, key="plot_show_legend_workspace")

                st.markdown("**Legend placement**")
                legend_position = st.selectbox(
                    "Position",
                    [
                        "Outside right",
                        "Outside bottom",
                        "Inside upper right",
                        "Inside upper left",
                        "Inside lower right",
                        "Inside lower left",
                        "Inside centre right",
                        "Inside centre left",
                        "Floating custom",
                        "Template default",
                    ],
                    index=0,
                    key="plot_legend_position_workspace",
                    help="Outside right is best when many channels are active. Floating custom lets you place the legend inside the pressure track.",
                )
                l1, l2, l3 = st.columns(3)
                with l1:
                    legend_columns = st.number_input("Columns", min_value=1, max_value=8, value=1 if legend_position == "Outside right" else 3, step=1, key="plot_legend_columns_workspace")
                with l2:
                    legend_font_size = st.number_input("Font size", min_value=4.0, max_value=14.0, value=7.0, step=0.5, key="plot_legend_font_workspace")
                with l3:
                    legend_frame = st.checkbox("Frame", value=True, key="plot_legend_frame_workspace")
                if legend_position == "Floating custom":
                    f1, f2 = st.columns(2)
                    with f1:
                        legend_x = st.slider("Legend X", min_value=0.0, max_value=1.0, value=0.82, step=0.01, key="plot_legend_x_workspace")
                    with f2:
                        legend_y = st.slider("Legend Y", min_value=0.0, max_value=1.0, value=0.92, step=0.01, key="plot_legend_y_workspace")
                else:
                    legend_x = float(st.session_state.get("plot_legend_x_workspace", 0.82))
                    legend_y = float(st.session_state.get("plot_legend_y_workspace", 0.92))

                logo_file = st.file_uploader("Company logo optional", type=["png", "jpg", "jpeg"], key="company_logo_upload_workspace")
                logo_path = None
                if logo_file is not None:
                    suffix = Path(logo_file.name).suffix.lower() or ".png"
                    logo_path = str(OUTPUT_DIR / f"_current_logo{suffix}")
                    Path(logo_path).write_bytes(logo_file.getvalue())
                    st.caption("Logo will be placed in the upper-right of exported figures.")

            elif dock_mode == "Curve manager":
                st.subheader("Curve manager")
                render_curve_manager_panel(conn, key_prefix="plot_workspace")
            elif dock_mode == "Edit one curve":
                st.subheader("Single-channel editor")
                render_single_curve_editor_panel(conn, key_prefix="plot_workspace")
            elif dock_mode == "Edit intervals":
                st.subheader("Formations / groups / lithology / casing")
                render_interval_editor_panel(conn, key_prefix="plot_workspace")
            elif dock_mode == "Draw lithology":
                st.subheader("Manual lithology drawing")
                render_lithology_draw_panel(conn, key_prefix="plot_workspace")
            elif dock_mode == "Edit survey":
                st.subheader("Survey editor")
                render_survey_editor_panel(conn, key_prefix="plot_workspace")
            else:
                st.subheader("Export notes")
                st.markdown(
                    """
                    - Use **Outside right** legend for crowded technical plots.
                    - Use **Floating custom** when you want a publication-style legend inside the pressure track.
                    - Use the **Curve manager** dock to rename labels, change colours and hide curves while keeping the plot visible.
                    - Use **Edit one curve** to quickly add or correct PP/FG/SHMIN points.
                    - Use **Edit intervals** for formations/groups/casing, and **Draw lithology** to mouse-drag or manually enter lithology intervals.
                    """
                )
                st.info("Export buttons are under the plot preview on the right.")

    # Read plot settings from session state so the plot can still render while other docks are open.
    plot_template = st.session_state.get("plot_template_workspace", "Template A - PPFG Well Plan")
    depth_basis = st.session_state.get("plot_depth_basis_workspace", clean_depth_type(datum.default_depth_basis))
    display_unit = st.session_state.get("plot_display_unit_workspace", "sg")
    top = st.session_state.get("plot_top_depth", auto_top)
    base = st.session_state.get("plot_base_depth", auto_base)
    x_min = st.session_state.get("plot_x_min_workspace", 0.4 if display_unit == "sg" else 0.0)
    x_max = st.session_state.get("plot_x_max_workspace", 2.4 if display_unit == "sg" else 1000.0)
    style = st.session_state.get("plot_style_workspace", "Publication")
    title = st.session_state.get("plot_title_workspace", metadata.get("well_name") or metadata.get("project_name") or "WellPlot Studio")
    subtitle = st.session_state.get("plot_subtitle_workspace", "")
    comparison_only = plot_template == "Curve comparison only"
    show_formations = st.session_state.get("plot_show_formations_workspace", not comparison_only)
    show_lithology = st.session_state.get("plot_show_lithology_workspace", not comparison_only)
    show_lithology_legend = st.session_state.get("plot_show_lithology_legend_workspace", True)
    show_lithology_labels = st.session_state.get("plot_show_lithology_labels_workspace", False)
    show_casing = st.session_state.get("plot_show_casing_workspace", not comparison_only)
    show_inclination = st.session_state.get("plot_show_inclination_workspace", True)
    show_legend = st.session_state.get("plot_show_legend_workspace", True)
    show_minor_grid = st.session_state.get("plot_show_minor_grid_workspace", plot_template in {"Classic dense well-planning", "Template C - 1D MEM / WBS Full Track", "Internal Dense PPFG Report", "Template G - MPD/ECD Operational Window"})
    legend_position = st.session_state.get("plot_legend_position_workspace", "Outside right")
    legend_columns = int(st.session_state.get("plot_legend_columns_workspace", 1) or 1)
    legend_font_size = float(st.session_state.get("plot_legend_font_workspace", 7.0) or 7.0)
    legend_frame = bool(st.session_state.get("plot_legend_frame_workspace", True))
    legend_x = float(st.session_state.get("plot_legend_x_workspace", 0.82) or 0.82)
    legend_y = float(st.session_state.get("plot_legend_y_workspace", 0.92) or 0.92)
    # Reuse last uploaded logo path if it exists.
    logo_path = None
    for ext in [".png", ".jpg", ".jpeg"]:
        p = OUTPUT_DIR / f"_current_logo{ext}"
        if p.exists():
            logo_path = str(p)
            break

    cfg = PlotConfig(
        depth_basis=depth_basis,
        display_unit=display_unit,
        top_depth=top,
        base_depth=base,
        x_min=x_min,
        x_max=x_max,
        show_formations=show_formations,
        show_lithology=show_lithology,
        show_lithology_labels=show_lithology_labels,
        show_lithology_legend=show_lithology_legend,
        show_casing=show_casing,
        show_inclination=show_inclination,
        show_legend=show_legend,
        show_minor_grid=show_minor_grid,
        style_preset=style,
        plot_template=plot_template,
        title=title,
        subtitle=subtitle,
        logo_path=logo_path,
        legend_position=legend_position,
        legend_columns=legend_columns,
        legend_font_size=legend_font_size,
        legend_frame=legend_frame,
        legend_x=legend_x,
        legend_y=legend_y,
    )

    with right:
        st.subheader("Live plot preview")
        try:
            fig = build_well_plot(conn, cfg)
            st.pyplot(fig, clear_figure=False, use_container_width=True)

            st.subheader("Export")
            c1, c2, c3 = st.columns(3)
            png = figure_to_bytes(fig, "png", dpi=600)
            pdf = figure_to_bytes(fig, "pdf")
            svg = figure_to_bytes(fig, "svg")
            safe_name = (metadata.get("well_name") or metadata.get("project_name") or "wellplot").replace("/", "_").replace(" ", "_")
            with c1:
                st.download_button("PNG 600 dpi", png, file_name=f"{safe_name}.png", mime="image/png", key="workspace_png")
            with c2:
                st.download_button("PDF", pdf, file_name=f"{safe_name}.pdf", mime="application/pdf", key="workspace_pdf")
            with c3:
                st.download_button("SVG", svg, file_name=f"{safe_name}.svg", mime="image/svg+xml", key="workspace_svg")
            if st.button("Save exports to output folder", key="workspace_save_exports"):
                (OUTPUT_DIR / f"{safe_name}.png").write_bytes(png)
                (OUTPUT_DIR / f"{safe_name}.pdf").write_bytes(pdf)
                (OUTPUT_DIR / f"{safe_name}.svg").write_bytes(svg)
                st.success(f"Saved exports to {OUTPUT_DIR}")
        except Exception as exc:
            st.error(f"Plot failed: {exc}")
            with st.expander("Show technical traceback"):
                st.code(traceback.format_exc())


def page_manual_entry(conn) -> None:
    st.header("Manual Entry & Editing")
    st.write("Paste data copied from Excel, edit one curve/channel directly, or make targeted corrections without preparing a separate file.")

    tab0, tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(["Edit one curve", "Paste curves", "Paste survey", "Draw lithology", "Edit intervals", "Edit survey", "Advanced curve table"])

    with tab0:
        st.subheader("Edit one curve / channel")
        st.caption("Designed to work like a simple channel editor: choose PPexp, FGExp, SHMINhigh, etc., review the depth-value table, add rows, edit values, or deactivate points from the plot.")
        curve_series = load_curve_series(conn)
        if curve_series.empty:
            st.info("No curves imported yet. Import or paste curves first.")
        else:
            curve_series = curve_series.sort_values(["track", "curve_name"]).reset_index(drop=True)
            curve_labels = [f"{r.curve_name}  [{r.curve_type} / {r.scenario}]" for r in curve_series.itertuples()]
            selected_label = st.selectbox("Curve/channel to edit", curve_labels, key="single_curve_select")
            selected_idx = curve_labels.index(selected_label)
            selected_curve = curve_series.iloc[selected_idx]
            curve_id = int(selected_curve["id"])
            datum = load_datum(conn)
            survey = load_latest_survey(conn)

            c1, c2, c3, c4 = st.columns([1, 1, 1, 1])
            with c1:
                editor_depth_type = st.selectbox(
                    "Depth column to edit",
                    DEPTH_TYPES,
                    index=DEPTH_TYPES.index(clean_depth_type(selected_curve.get("default_depth_type", datum.default_depth_basis))),
                    key="single_curve_depth_type",
                    help="Use TVDRKB for normal pressure plots. Use MD only if a survey has been imported so TVD can be calculated.",
                )
            with c2:
                editor_unit = st.selectbox(
                    "Value column to edit",
                    ["sg", "bar"],
                    index=["sg", "bar"].index(clean_unit(selected_curve.get("default_unit", "sg"))) if clean_unit(selected_curve.get("default_unit", "sg")) in ["sg", "bar"] else 0,
                    key="single_curve_unit",
                )
            with c3:
                show_mode = st.selectbox("Rows to show", ["Latest active points", "All active points", "All points including inactive"], key="single_curve_show_mode")
            with c4:
                max_rows = st.number_input("Max rows shown", min_value=50, max_value=50000, value=5000, step=50, key="single_curve_max_rows")

            points = pd.read_sql_query(
                """
                SELECT cp.id, cp.depth_input, cp.depth_type, cp.md_m, cp.tvdrkb_m, cp.tvdss_m,
                       cp.value_original, cp.unit_original, cp.value_sg, cp.value_bar, cp.active,
                       cp.created_at, ib.imported_at
                FROM curve_points cp
                LEFT JOIN import_batches ib ON cp.import_batch_id = ib.id
                WHERE cp.curve_series_id = ?
                ORDER BY cp.depth_input, ib.imported_at, cp.id
                """,
                conn,
                params=(curve_id,),
            )

            if points.empty:
                st.info("This curve has no points yet. Add rows in the table below and save.")
                display_points = pd.DataFrame(columns=points.columns)
            else:
                display_points = points.copy()
                if show_mode != "All points including inactive":
                    display_points = display_points[display_points["active"].astype(bool)].copy()
                if show_mode == "Latest active points" and not display_points.empty:
                    display_points = display_points.sort_values(["depth_input", "imported_at", "id"]).drop_duplicates(subset=["depth_input"], keep="last")
                display_points = display_points.head(int(max_rows)).copy()

            def _editor_depth(row):
                if editor_depth_type == "MD":
                    return row.get("md_m") if pd.notna(row.get("md_m")) else row.get("depth_input")
                if editor_depth_type in {"TVDSS", "TVDMSL"}:
                    return row.get("tvdss_m") if pd.notna(row.get("tvdss_m")) else row.get("depth_input")
                return row.get("tvdrkb_m") if pd.notna(row.get("tvdrkb_m")) else row.get("depth_input")

            if display_points.empty:
                edit_df = pd.DataFrame({"id": pd.Series(dtype="float"), "Depth": pd.Series(dtype="float"), "Value": pd.Series(dtype="float"), "SG": pd.Series(dtype="float"), "Bar": pd.Series(dtype="float"), "Active": pd.Series(dtype="bool"), "Delete from plot": pd.Series(dtype="bool")})
            else:
                edit_df = pd.DataFrame({
                    "id": display_points["id"].astype("Int64"),
                    "Depth": display_points.apply(_editor_depth, axis=1),
                    "Value": display_points["value_sg"] if editor_unit == "sg" else display_points["value_bar"],
                    "SG": display_points["value_sg"],
                    "Bar": display_points["value_bar"],
                    "Active": display_points["active"].astype(bool),
                    "Delete from plot": False,
                })
            edit_df = edit_df.sort_values("Depth", na_position="last").reset_index(drop=True)
            if not edit_df.empty:
                last_row = edit_df.dropna(subset=["Depth", "Value"]).tail(1)
                default_depth = float(last_row["Depth"].iloc[0]) if not last_row.empty else 0.0
                default_value = float(last_row["Value"].iloc[0]) if not last_row.empty else (1.0 if editor_unit == "sg" else 0.0)
            else:
                default_depth = 0.0
                default_value = 1.0 if editor_unit == "sg" else 0.0
            render_quick_add_curve_point(
                conn,
                curve_id=curve_id,
                selected_curve=selected_curve,
                editor_depth_type=editor_depth_type,
                editor_unit=editor_unit,
                datum=datum,
                survey=survey,
                key_prefix="manual_single_curve",
                default_depth=default_depth,
                default_value=default_value,
            )

            st.markdown(f"**Editing:** `{selected_curve['curve_name']}` — existing points only. Use **Quick add point** above for new depths; no database ID is required.")
            edited = st.data_editor(
                edit_df,
                use_container_width=True,
                hide_index=True,
                num_rows="fixed",
                key="single_curve_channel_editor",
                disabled=["id", "SG", "Bar"],
                column_config={
                    "id": None,
                    "Depth": st.column_config.NumberColumn(f"Depth ({editor_depth_type})", step=0.1, format="%.2f"),
                    "Value": st.column_config.NumberColumn(f"Value ({editor_unit})", step=0.001 if editor_unit == "sg" else 1.0, format="%.4f" if editor_unit == "sg" else "%.2f"),
                    "SG": st.column_config.NumberColumn("SG calc", format="%.4f"),
                    "Bar": st.column_config.NumberColumn("Bar calc", format="%.2f"),
                    "Active": st.column_config.CheckboxColumn("Active"),
                    "Delete from plot": st.column_config.CheckboxColumn("Delete / deactivate"),
                },
            )

            below = st.columns([1, 1, 2])
            with below[0]:
                save_channel = st.button("Save this curve", type="primary", key="save_single_curve")
            with below[1]:
                clear_inactive = st.checkbox("Hide deactivated after save", value=True, key="single_curve_hide_inactive")
            with below[2]:
                st.caption("Delete/deactivate keeps the old data in the database but removes it from plotting. New rows are appended as a manual import batch.")

            if save_channel:
                try:
                    work = edited.copy()
                    if "Active" not in work.columns:
                        work["Active"] = True
                    if "Delete from plot" not in work.columns:
                        work["Delete from plot"] = False
                    if "id" not in work.columns:
                        work["id"] = pd.NA
                    work["Depth"] = pd.to_numeric(work["Depth"], errors="coerce")
                    work["Value"] = pd.to_numeric(work["Value"], errors="coerce")
                    # Deactivate explicit deletions first.
                    delete_ids = work.loc[work["Delete from plot"].fillna(False).astype(bool) & work["id"].notna(), "id"].astype(int).tolist()
                    for pid in delete_ids:
                        conn.execute("UPDATE curve_points SET active = 0 WHERE id = ?", (pid,))
                    conn.commit()

                    keep = work[~work["Delete from plot"].fillna(False).astype(bool)].dropna(subset=["Depth", "Value"]).copy()
                    updated_count = 0
                    inserted_count = 0
                    if not keep.empty:
                        long_df = pd.DataFrame({
                            "Depth": keep["Depth"],
                            "Curve_Name": selected_curve["curve_name"],
                            "Value": keep["Value"],
                            "Unit": editor_unit,
                            "Depth_Type": editor_depth_type,
                            "Curve_Type": selected_curve.get("curve_type", "Custom"),
                            "Scenario": selected_curve.get("scenario", "User"),
                            "Track": selected_curve.get("track", "pressure"),
                        })
                        calc = calculate_curve_equivalents(long_df, survey, datum).reset_index(drop=True)
                        calc["active"] = keep["Active"].fillna(True).astype(bool).values
                        calc["_point_id"] = keep["id"].values

                        existing = calc[calc["_point_id"].notna()].copy()
                        if not existing.empty:
                            upd = pd.DataFrame({
                                "id": existing["_point_id"].astype(int),
                                "depth_input": existing["depth_input"],
                                "depth_type": existing["depth_type"],
                                "md_m": existing["md_m"],
                                "tvdrkb_m": existing["tvdrkb_m"],
                                "tvdss_m": existing["tvdss_m"],
                                "value_original": existing["value_original"],
                                "unit_original": existing["unit_original"],
                                "value_sg": existing["value_sg"],
                                "value_bar": existing["value_bar"],
                                "active": existing["active"],
                            })
                            updated_count = update_curve_points_from_df(conn, upd)

                        new_rows = calc[calc["_point_id"].isna()].copy()
                        if not new_rows.empty:
                            batch_id = create_import_batch(conn, "manual_curve_channel_edit", "manual channel editor", f"Manual edits to {selected_curve['curve_name']}")
                            inserted_count = insert_curve_points(conn, curve_id, new_rows, batch_id)

                        # Keep curve defaults aligned with this editor choice.
                        tmp = pd.DataFrame([{
                            "id": curve_id,
                            "visible": bool(selected_curve.get("visible", True)),
                            "curve_name": selected_curve["curve_name"],
                            "display_name": selected_curve.get("display_name") or selected_curve["curve_name"],
                            "curve_type": selected_curve.get("curve_type", "Custom"),
                            "scenario": selected_curve.get("scenario", "User"),
                            "track": selected_curve.get("track", "pressure"),
                            "color": selected_curve.get("color") or "#666666",
                            "line_style": selected_curve.get("line_style") or "solid",
                            "line_width": selected_curve.get("line_width") or 1.2,
                        }])
                        update_curve_series_from_df(conn, tmp)

                    st.success(f"Saved {selected_curve['curve_name']}: updated {updated_count}, added {inserted_count}, deactivated {len(delete_ids)} point(s).")
                    if clear_inactive:
                        st.rerun()
                except Exception as exc:
                    st.error(f"Could not save this curve: {exc}")

            if not display_points.empty:
                csv_export = edit_df[["Depth", "Value", "SG", "Bar", "Active"]].to_csv(index=False).encode("utf-8")
                st.download_button("Download this channel as CSV", csv_export, file_name=f"{selected_curve['curve_name']}_channel.csv", mime="text/csv")

    with tab1:
        st.subheader("Paste curve data")
        st.caption("For long format, use columns like Depth, Curve_Name, Value, Unit. For wide format, use Depth plus one column per curve.")
        delimiter = st.selectbox("Delimiter", ["Auto", "Tab", "Comma", "Semicolon", "Whitespace"], key="paste_curve_delim")
        text = st.text_area("Paste curve table here", height=220, key="paste_curve_text")
        pasted = pd.DataFrame()
        if text.strip():
            try:
                pasted = parse_pasted_table(text, delimiter)
                st.dataframe(pasted.head(50), use_container_width=True)
            except Exception as exc:
                st.error(f"Could not parse pasted table: {exc}")
        if not pasted.empty:
            datum = load_datum(conn)
            survey = load_latest_survey(conn)
            format_type = st.radio("Pasted curve format", ["Wide", "Long"], horizontal=True, key="paste_curve_format")
            if format_type == "Wide":
                cols = list(pasted.columns)
                depth_col = st.selectbox("Depth column", cols, key="paste_wide_depth")
                depth_type = st.selectbox("Depth type", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)), key="paste_wide_depth_type")
                value_cols = [c for c in cols if c != depth_col]
                unit = st.selectbox("Unit for pasted curves", ["sg", "bar"], key="paste_wide_unit")
                mapping = pd.DataFrame(
                    {
                        "include": [True] * len(value_cols),
                        "source_column": value_cols,
                        "curve_name": [str(c) for c in value_cols],
                        "unit": [unit] * len(value_cols),
                        "depth_type": [depth_type] * len(value_cols),
                        "curve_type": ["Infer from curve name"] * len(value_cols),
                        "scenario": ["Infer from curve name"] * len(value_cols),
                        "track": ["pressure"] * len(value_cols),
                    }
                )
                mapping = st.data_editor(mapping, use_container_width=True, hide_index=True, key="paste_wide_map")
                if st.button("Append pasted wide curves"):
                    try:
                        long_df = build_mapped_wide_curves(pasted, depth_col, mapping, depth_type, [])
                        calc = calculate_curve_equivalents(long_df, survey, datum)
                        batch_id = create_import_batch(conn, "pasted_curves", "clipboard", "Pasted wide curve data")
                        count = 0
                        for curve_name, group in calc.groupby("Curve_Name"):
                            first = group.iloc[0]
                            curve_id = upsert_curve_series(
                                conn,
                                curve_name=str(curve_name),
                                curve_type=str(first.get("Curve_Type", "Custom")),
                                scenario=str(first.get("Scenario", "User")),
                                unit=str(first.get("Unit", "sg")),
                                depth_type=str(first.get("Depth_Type", datum.default_depth_basis)),
                                track=str(first.get("Track", "pressure")),
                            )
                            count += insert_curve_points(conn, curve_id, group, batch_id)
                        st.success(f"Appended {count} pasted curve points.")
                    except Exception as exc:
                        st.error(f"Pasted curve import failed: {exc}")
            else:
                cols = list(pasted.columns)
                depth_col = st.selectbox("Depth column", cols, key="paste_long_depth")
                curve_name_col = st.selectbox("Curve name column", cols, key="paste_long_name")
                value_col = st.selectbox("Value column", cols, key="paste_long_value")
                unit_col = column_or_none(pasted, "Unit column optional", "paste_long_unit")
                depth_type_col = column_or_none(pasted, "Depth type column optional", "paste_long_depth_type")
                default_unit = st.selectbox("Default unit", ["sg", "bar"], key="paste_long_default_unit")
                default_depth_type = st.selectbox("Default depth type", DEPTH_TYPES, index=DEPTH_TYPES.index(clean_depth_type(datum.default_depth_basis)), key="paste_long_default_depth")
                if st.button("Append pasted long curves"):
                    try:
                        long_df = normalize_long_curves(
                            pasted,
                            depth_col=depth_col,
                            curve_name_col=curve_name_col,
                            value_col=value_col,
                            unit_col=unit_col,
                            depth_type_col=depth_type_col,
                            default_unit=default_unit,
                            default_depth_type=default_depth_type,
                        )
                        calc = calculate_curve_equivalents(long_df, survey, datum)
                        batch_id = create_import_batch(conn, "pasted_curves", "clipboard", "Pasted long curve data")
                        count = 0
                        for curve_name, group in calc.groupby("Curve_Name"):
                            first = group.iloc[0]
                            curve_id = upsert_curve_series(
                                conn,
                                curve_name=str(curve_name),
                                curve_type=str(first.get("Curve_Type", "Custom")),
                                scenario=str(first.get("Scenario", "User")),
                                unit=str(first.get("Unit", "sg")),
                                depth_type=str(first.get("Depth_Type", datum.default_depth_basis)),
                                track="pressure",
                            )
                            count += insert_curve_points(conn, curve_id, group, batch_id)
                        st.success(f"Appended {count} pasted curve points.")
                    except Exception as exc:
                        st.error(f"Pasted curve import failed: {exc}")

    with tab2:
        st.subheader("Paste survey data")
        delimiter = st.selectbox("Delimiter", ["Auto", "Tab", "Comma", "Semicolon", "Whitespace"], key="paste_survey_delim")
        text = st.text_area("Paste survey table here", height=220, key="paste_survey_text")
        survey_table = pd.DataFrame()
        if text.strip():
            try:
                survey_table = parse_pasted_table(text, delimiter)
                st.dataframe(survey_table.head(50), use_container_width=True)
            except Exception as exc:
                st.error(f"Could not parse pasted survey: {exc}")
        if not survey_table.empty:
            datum = load_datum(conn)
            cols = list(survey_table.columns)
            md_col = st.selectbox("MD column", cols, key="paste_survey_md")
            inc_col = column_or_none(survey_table, "Inclination column", "paste_survey_inc")
            azi_col = column_or_none(survey_table, "Azimuth column", "paste_survey_azi")
            tvd_col = column_or_none(survey_table, "TVD column optional", "paste_survey_tvd")
            tvd_type = st.selectbox("TVD column datum", ["TVDRKB", "TVDSS", "TVDMSL"], key="paste_survey_tvd_type")
            use_imported_tvd = st.checkbox("Use imported TVD if available", value=True, key="paste_survey_use_tvd")
            survey_name = st.text_input("Survey name", value="Pasted survey", key="paste_survey_name")
            if st.button("Import pasted survey"):
                try:
                    survey_df = prepare_imported_survey(survey_table, md_col, inc_col, azi_col, datum, tvd_col, tvd_type, use_imported_tvd)
                    method = "Imported TVD" if use_imported_tvd and tvd_col else "Minimum curvature"
                    save_survey(conn, survey_df, survey_name=survey_name, source_file="clipboard", calculation_method=method)
                    st.success(f"Imported pasted survey with {len(survey_df)} stations.")
                except Exception as exc:
                    st.error(f"Pasted survey import failed: {exc}")

    with tab3:
        st.subheader("Draw lithology manually")
        render_lithology_draw_panel(conn, key_prefix="manual_entry")

    with tab4:
        st.subheader("Edit interval tables")
        table = st.selectbox("Editable interval table", ["formations", "lithology_intervals", "casing_design"], key="manual_interval_table")
        df = load_table(conn, table)
        edited = st.data_editor(df, use_container_width=True, num_rows="dynamic", hide_index=True, key=f"manual_edit_{table}")
        if st.button("Save edited interval table"):
            try:
                count = replace_editable_table(conn, table, edited)
                create_import_batch(conn, f"manual_{table}", "manual editor", f"Manual replacement of {table}")
                st.success(f"Saved {count} row(s) to {table}.")
            except Exception as exc:
                st.error(f"Could not save edited table: {exc}")

    with tab5:
        st.subheader("Edit surveys")
        render_survey_editor_panel(conn, key_prefix="manual_entry")

    with tab6:
        st.subheader("Edit existing curve points")
        st.caption("Shows the latest 5000 stored curve points. For recalculated SG/bar values, re-import is safer; this editor is for quick corrections/activating/deactivating points.")
        points = pd.read_sql_query(
            """
            SELECT cp.id, cs.curve_name, cp.depth_input, cp.depth_type, cp.md_m, cp.tvdrkb_m, cp.tvdss_m,
                   cp.value_original, cp.unit_original, cp.value_sg, cp.value_bar, cp.active
            FROM curve_points cp
            JOIN curve_series cs ON cp.curve_series_id = cs.id
            ORDER BY cp.id DESC
            LIMIT 5000
            """,
            conn,
        )
        if points.empty:
            st.info("No curve points to edit yet.")
        else:
            edited_points = st.data_editor(
                points,
                use_container_width=True,
                hide_index=True,
                disabled=["id", "curve_name"],
                num_rows="fixed",
                key="manual_curve_points_editor",
                column_config={"active": st.column_config.CheckboxColumn("Active")},
            )
            if st.button("Save edited curve points"):
                try:
                    count = update_curve_points_from_df(conn, edited_points)
                    create_import_batch(conn, "manual_curve_point_edit", "manual editor", "Manual curve point edits")
                    st.success(f"Updated {count} curve point row(s).")
                except Exception as exc:
                    st.error(f"Could not save curve point edits: {exc}")



def page_data_view(conn) -> None:
    st.header("Data Viewer")
    table = st.selectbox("Table", ["curve_series", "curve_points", "formations", "lithology_intervals", "casing_design", "surveys", "survey_points", "import_batches"])
    if table in {"formations", "lithology_intervals", "casing_design", "surveys", "survey_points", "import_batches"}:
        df = load_table(conn, table)
    elif table == "curve_series":
        df = pd.read_sql_query("SELECT * FROM curve_series", conn)
    elif table == "curve_points":
        df = pd.read_sql_query("SELECT * FROM curve_points LIMIT 5000", conn)
    else:
        df = pd.read_sql_query("SELECT * FROM survey_points LIMIT 5000", conn)
    st.dataframe(df, use_container_width=True)


def main() -> None:
    st.sidebar.title("WellPlot Studio")
    db_path = get_db_path()
    conn = init_db(db_path)
    st.sidebar.caption("Runs locally. Data stays in this SQLite project file.")
    sidebar_project_tools(conn, db_path)
    page = st.sidebar.radio("Page", ["Project & Datum", "Import Data", "Manual Entry & Editing", "Curve Manager", "Plot Builder", "Data Viewer"])

    if page == "Project & Datum":
        page_project(conn)
    elif page == "Import Data":
        page_import(conn)
    elif page == "Manual Entry & Editing":
        page_manual_entry(conn)
    elif page == "Curve Manager":
        page_curve_manager(conn)
    elif page == "Plot Builder":
        page_plot(conn)
    else:
        page_data_view(conn)


if __name__ == "__main__":
    main()
