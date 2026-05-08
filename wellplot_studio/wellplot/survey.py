from __future__ import annotations

import numpy as np
import pandas as pd

from .units import DatumSettings, clean_depth_type


def calculate_minimum_curvature(
    df: pd.DataFrame,
    md_col: str,
    inc_col: str,
    azi_col: str,
    rkb_elevation_m: float = 0.0,
) -> pd.DataFrame:
    """Calculate TVD, northing, easting and dogleg by minimum curvature.

    Inputs are expected in metres/degrees. TVDRKB starts at 0 at MD=0 unless the first row is deeper.
    """
    out = df[[md_col, inc_col, azi_col]].copy()
    out.columns = ["md_m", "inc_deg", "azi_deg"]
    out = out.dropna(subset=["md_m"]).copy()
    out["md_m"] = pd.to_numeric(out["md_m"], errors="coerce")
    out["inc_deg"] = pd.to_numeric(out["inc_deg"], errors="coerce").fillna(0.0)
    out["azi_deg"] = pd.to_numeric(out["azi_deg"], errors="coerce").fillna(0.0)
    out = out.sort_values("md_m").drop_duplicates(subset=["md_m"], keep="last").reset_index(drop=True)

    tvd = [float(out.loc[0, "md_m"]) * np.cos(np.deg2rad(float(out.loc[0, "inc_deg"]))) if len(out) else 0.0]
    north = [0.0]
    east = [0.0]
    dogleg = [0.0]

    for i in range(1, len(out)):
        md1 = float(out.loc[i - 1, "md_m"])
        md2 = float(out.loc[i, "md_m"])
        dmd = md2 - md1
        inc1 = np.deg2rad(float(out.loc[i - 1, "inc_deg"]))
        inc2 = np.deg2rad(float(out.loc[i, "inc_deg"]))
        azi1 = np.deg2rad(float(out.loc[i - 1, "azi_deg"]))
        azi2 = np.deg2rad(float(out.loc[i, "azi_deg"]))

        cos_dl = np.cos(inc1) * np.cos(inc2) + np.sin(inc1) * np.sin(inc2) * np.cos(azi2 - azi1)
        cos_dl = float(np.clip(cos_dl, -1.0, 1.0))
        dl = float(np.arccos(cos_dl))
        rf = 1.0 if abs(dl) < 1e-12 else float(2.0 / dl * np.tan(dl / 2.0))

        dtvd = 0.5 * dmd * (np.cos(inc1) + np.cos(inc2)) * rf
        dn = 0.5 * dmd * (np.sin(inc1) * np.cos(azi1) + np.sin(inc2) * np.cos(azi2)) * rf
        de = 0.5 * dmd * (np.sin(inc1) * np.sin(azi1) + np.sin(inc2) * np.sin(azi2)) * rf

        tvd.append(tvd[-1] + float(dtvd))
        north.append(north[-1] + float(dn))
        east.append(east[-1] + float(de))
        dogleg.append(np.rad2deg(dl) / dmd * 30.0 if dmd else 0.0)

    out["tvdrkb_m"] = tvd[: len(out)]
    out["tvdss_m"] = out["tvdrkb_m"] - float(rkb_elevation_m)
    out["northing_m"] = north[: len(out)]
    out["easting_m"] = east[: len(out)]
    out["dogleg_deg_per_30m"] = dogleg[: len(out)]
    return out


def prepare_imported_survey(
    df: pd.DataFrame,
    md_col: str,
    inc_col: str | None,
    azi_col: str | None,
    datum: DatumSettings,
    tvd_col: str | None = None,
    tvd_col_type: str = "TVDRKB",
    use_imported_tvd: bool = True,
) -> pd.DataFrame:
    """Create a normalized survey table from imported data."""
    if use_imported_tvd and tvd_col and tvd_col in df.columns:
        keep_cols = [md_col]
        if inc_col and inc_col in df.columns:
            keep_cols.append(inc_col)
        if azi_col and azi_col in df.columns:
            keep_cols.append(azi_col)
        keep_cols.append(tvd_col)
        out = df[keep_cols].copy()
        rename = {md_col: "md_m", tvd_col: "tvd_in"}
        if inc_col and inc_col in out.columns:
            rename[inc_col] = "inc_deg"
        if azi_col and azi_col in out.columns:
            rename[azi_col] = "azi_deg"
        out = out.rename(columns=rename)
        out["md_m"] = pd.to_numeric(out["md_m"], errors="coerce")
        out["inc_deg"] = pd.to_numeric(out.get("inc_deg", 0.0), errors="coerce").fillna(0.0)
        out["azi_deg"] = pd.to_numeric(out.get("azi_deg", 0.0), errors="coerce").fillna(0.0)
        out["tvd_in"] = pd.to_numeric(out["tvd_in"], errors="coerce")
        tvd_type = clean_depth_type(tvd_col_type)
        if tvd_type == "TVDRKB":
            out["tvdrkb_m"] = out["tvd_in"]
            out["tvdss_m"] = out["tvdrkb_m"] - datum.rkb_elevation_m
        else:
            out["tvdss_m"] = out["tvd_in"]
            out["tvdrkb_m"] = out["tvdss_m"] + datum.rkb_elevation_m
        out = out.drop(columns=["tvd_in"])
        out["northing_m"] = np.nan
        out["easting_m"] = np.nan
        out["dogleg_deg_per_30m"] = np.nan
        return out.sort_values("md_m").dropna(subset=["md_m", "tvdrkb_m"]).drop_duplicates("md_m", keep="last").reset_index(drop=True)

    if not inc_col or not azi_col:
        raise ValueError("Minimum curvature calculation requires MD, inclination and azimuth columns.")
    return calculate_minimum_curvature(df, md_col, inc_col, azi_col, datum.rkb_elevation_m)


def interpolate_survey_for_depths(depths: pd.Series, depth_type: str, survey_df: pd.DataFrame, datum: DatumSettings) -> pd.DataFrame:
    """Return MD/TVDRKB/TVDSS columns for imported curve depths."""
    depth_type = clean_depth_type(depth_type)
    depths = pd.to_numeric(depths, errors="coerce")
    out = pd.DataFrame({"depth_input": depths})

    if depth_type == "MD":
        out["md_m"] = depths
        if survey_df is not None and not survey_df.empty and {"md_m", "tvdrkb_m"}.issubset(survey_df.columns):
            survey = survey_df.dropna(subset=["md_m", "tvdrkb_m"]).sort_values("md_m")
            out["tvdrkb_m"] = np.interp(depths, survey["md_m"], survey["tvdrkb_m"], left=np.nan, right=np.nan)
            out["tvdss_m"] = out["tvdrkb_m"] - datum.rkb_elevation_m
        else:
            out["tvdrkb_m"] = np.nan
            out["tvdss_m"] = np.nan
        return out

    out["md_m"] = np.nan
    if depth_type == "TVDRKB":
        out["tvdrkb_m"] = depths
        out["tvdss_m"] = depths - datum.rkb_elevation_m
    else:
        out["tvdss_m"] = depths
        out["tvdrkb_m"] = depths + datum.rkb_elevation_m
    return out
