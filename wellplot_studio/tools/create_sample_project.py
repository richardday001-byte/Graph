from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd

from wellplot.database import (
    create_import_batch,
    init_db,
    insert_curve_points,
    replace_table,
    save_datum,
    save_project_metadata,
    save_survey,
    upsert_curve_series,
)
from wellplot.importers import calculate_curve_equivalents, normalize_long_curves, prepare_interval_rows
from wellplot.survey import prepare_imported_survey
from wellplot.units import DatumSettings
from wellplot.plotting import PlotConfig, build_well_plot


def main() -> None:
    db_path = ROOT / "projects" / "sample_project.sqlite"
    if db_path.exists():
        db_path.unlink()
    conn = init_db(db_path)
    datum = DatumSettings(rkb_elevation_m=25.0, water_depth_m=365.0, seabed_tvd_rkb_m=390.0, default_depth_basis="TVDRKB")
    save_datum(conn, datum)
    save_project_metadata(
        conn,
        {
            "project_name": "WellPlot Studio Sample",
            "well_name": "6406/11-G-3 AH WM Sample",
            "analyst": "RDAY",
            "notes": "Synthetic sample dataset for testing the app.",
        },
    )

    survey_raw = pd.read_csv(ROOT / "examples" / "sample_survey.csv")
    survey_df = prepare_imported_survey(survey_raw, "MD", "Inc", "Azi", datum, "TVDRKB", "TVDRKB", True)
    save_survey(conn, survey_df, "Main bore survey", "sample_survey.csv", "Imported TVD")

    curves = pd.read_csv(ROOT / "examples" / "sample_curves_long.csv")
    long_df = normalize_long_curves(
        curves,
        depth_col="Depth",
        curve_name_col="Curve_Name",
        value_col="Value",
        unit_col="Unit",
        depth_type_col="Depth_Type",
        curve_type_col="Curve_Type",
        scenario_col="Scenario",
    )
    calc = calculate_curve_equivalents(long_df, survey_df, datum)
    batch = create_import_batch(conn, "curves", "sample_curves_long.csv", "Sample curve import")
    for curve_name, group in calc.groupby("Curve_Name"):
        first = group.iloc[0]
        curve_id = upsert_curve_series(conn, curve_name, first["Curve_Type"], first["Scenario"], first["Unit"], first["Depth_Type"])
        insert_curve_points(conn, curve_id, group, batch)

    formations = pd.read_csv(ROOT / "examples" / "sample_formations.csv")
    formation_rows = prepare_interval_rows(
        formations,
        {"name": "Formation", "top": "Top_Depth", "base": "Base_Depth", "group": "Group", "label": "Display_Label", "color": "Colour"},
        {"depth_type": "TVDRKB"},
        "formations",
    )
    replace_table(conn, "formations", formation_rows)

    lithology = pd.read_csv(ROOT / "examples" / "sample_lithology.csv")
    lith_rows = prepare_interval_rows(
        lithology,
        {"lithology": "Lithology", "top": "Top_Depth", "base": "Base_Depth", "color": "Colour", "hatch": "Hatch", "source": "Source"},
        {"depth_type": "TVDRKB"},
        "lithology_intervals",
    )
    replace_table(conn, "lithology_intervals", lith_rows)

    casing = pd.read_csv(ROOT / "examples" / "sample_casing.csv")
    casing_rows = prepare_interval_rows(
        casing,
        {"item": "Item", "top": "Top_Depth", "shoe": "Shoe_Depth", "hole_size": "Hole_Size", "casing_size": "Casing_Size", "label": "Label"},
        {"depth_type": "TVDRKB"},
        "casing_design",
    )
    replace_table(conn, "casing_design", casing_rows)

    fig = build_well_plot(
        conn,
        PlotConfig(
            top_depth=0,
            base_depth=4200,
            x_min=0.4,
            x_max=2.4,
            title="6406/11-G-3 AH WM Sample",
            show_minor_grid=False,
        ),
    )
    out_png = ROOT / "output" / "sample_plot.png"
    out_pdf = ROOT / "output" / "sample_plot.pdf"
    fig.savefig(out_png, dpi=300, bbox_inches="tight")
    fig.savefig(out_pdf, bbox_inches="tight")
    print(f"Created {db_path}")
    print(f"Created {out_png}")
    print(f"Created {out_pdf}")


if __name__ == "__main__":
    main()
