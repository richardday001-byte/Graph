from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import numpy as np
import pandas as pd

BAR_PER_M_PER_SG = 0.0980665
DEPTH_TYPES = ["MD", "TVDRKB", "TVDSS", "TVDMSL"]
PRESSURE_UNITS = ["sg", "bar"]


@dataclass
class DatumSettings:
    rkb_elevation_m: float = 25.0
    water_depth_m: float = 365.0
    seabed_tvd_rkb_m: float | None = None
    default_depth_basis: str = "TVDRKB"

    def resolved_seabed_tvd_rkb(self) -> float:
        if self.seabed_tvd_rkb_m is not None and not math.isnan(float(self.seabed_tvd_rkb_m)):
            return float(self.seabed_tvd_rkb_m)
        return float(self.rkb_elevation_m) + float(self.water_depth_m)

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> "DatumSettings":
        if not data:
            return cls()
        return cls(
            rkb_elevation_m=float(data.get("rkb_elevation_m", 25.0) or 0.0),
            water_depth_m=float(data.get("water_depth_m", 365.0) or 0.0),
            seabed_tvd_rkb_m=(
                None if data.get("seabed_tvd_rkb_m") in (None, "") else float(data.get("seabed_tvd_rkb_m"))
            ),
            default_depth_basis=str(data.get("default_depth_basis", "TVDRKB") or "TVDRKB"),
        )


def clean_unit(unit: Any) -> str:
    text = str(unit or "sg").strip().lower()
    if text in {"sg", "s.g.", "specific gravity", "emw", "g/cc", "gcc", "ppg_eq"}:
        return "sg"
    if text in {"bar", "bars", "bara", "barg"}:
        return "bar"
    return text


def clean_depth_type(depth_type: Any) -> str:
    text = str(depth_type or "TVDRKB").strip().upper().replace(" ", "")
    aliases = {
        "TVDKB": "TVDRKB",
        "TVD/RKB": "TVDRKB",
        "TVDKBM": "TVDRKB",
        "TVDSSM": "TVDSS",
        "TVDMSLM": "TVDMSL",
        "MEASUREDDEPTH": "MD",
    }
    return aliases.get(text, text if text in DEPTH_TYPES else "TVDRKB")


def bar_to_sg(pressure_bar: Any, tvd_m: Any) -> Any:
    pressure = pd.to_numeric(pressure_bar, errors="coerce")
    tvd = pd.to_numeric(tvd_m, errors="coerce")
    return pressure / (BAR_PER_M_PER_SG * tvd.replace(0, np.nan) if isinstance(tvd, pd.Series) else BAR_PER_M_PER_SG * (tvd if tvd != 0 else np.nan))


def sg_to_bar(sg: Any, tvd_m: Any) -> Any:
    return pd.to_numeric(sg, errors="coerce") * BAR_PER_M_PER_SG * pd.to_numeric(tvd_m, errors="coerce")


def convert_depth_value(depth: float, from_type: str, to_type: str, datum: DatumSettings) -> float:
    """Convert between vertical depth datums. MD conversion requires a survey and is handled elsewhere."""
    from_type = clean_depth_type(from_type)
    to_type = clean_depth_type(to_type)
    if pd.isna(depth):
        return float("nan")
    depth = float(depth)
    if from_type == to_type:
        return depth
    if from_type == "MD" or to_type == "MD":
        return depth

    # Treat TVDMSL and TVDSS as positive-down below mean sea level for plotting.
    if from_type == "TVDRKB":
        tvdss = depth - datum.rkb_elevation_m
    else:
        tvdss = depth

    if to_type == "TVDRKB":
        return tvdss + datum.rkb_elevation_m
    return tvdss


def convert_interval_depths(top: float, base: float, from_type: str, to_type: str, datum: DatumSettings) -> tuple[float, float]:
    return (
        convert_depth_value(top, from_type, to_type, datum),
        convert_depth_value(base, from_type, to_type, datum),
    )
