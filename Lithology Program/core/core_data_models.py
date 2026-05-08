# core/core_data_models.py

from dataclasses import dataclass
from typing import List
import numpy as np


# --------------------------------------------------
# Depth Model (TVDRKB domain)
# --------------------------------------------------

@dataclass
class DepthModel:
    """Holds air gap information for depth conversions."""
    current_airgap: float = 0.0
    offset_airgap: float = 0.0

    def __post_init__(self):
        self.current_airgap = float(self.current_airgap)
        self.offset_airgap = float(self.offset_airgap)

    def offset_to_display_depth(self, tvdrkb_array: np.ndarray) -> np.ndarray:
        """
        Convert offset-well TVDRKB to displayed depth aligned to current well.

        Steps:
        1. Convert to TVDMSL = TVDRKB - offset_airgap
        2. Convert back to displayed TVDRKB using current well datum
        """
        tvdrkb_array = np.asarray(tvdrkb_array, dtype=float)
        tvdmsl = tvdrkb_array - self.offset_airgap
        displayed = tvdmsl + self.current_airgap
        return displayed


# --------------------------------------------------
# Formation Group
# --------------------------------------------------

@dataclass
class FormationGroup:
    name: str
    top_tvdrkb: float

    def __post_init__(self):
        self.name = str(self.name).strip()
        self.top_tvdrkb = float(self.top_tvdrkb)


# --------------------------------------------------
# Formation Unit (strat tops)
# --------------------------------------------------

@dataclass
class FormationUnit:
    name: str
    top_tvdrkb: float

    def __post_init__(self):
        self.name = str(self.name).strip()
        self.top_tvdrkb = float(self.top_tvdrkb)


# --------------------------------------------------
# Lithology Interval
# --------------------------------------------------

@dataclass
class LithInterval:
    top_tvdrkb: float
    base_tvdrkb: float
    lithology: str

    def __post_init__(self):
        self.top_tvdrkb = float(self.top_tvdrkb)
        self.base_tvdrkb = float(self.base_tvdrkb)
        self.lithology = str(self.lithology).strip()

    def normalized(self) -> "LithInterval":
        """
        Return a new interval with top/base sorted ascending.
        """
        top = min(self.top_tvdrkb, self.base_tvdrkb)
        base = max(self.top_tvdrkb, self.base_tvdrkb)
        return LithInterval(top, base, self.lithology)

    @property
    def thickness(self) -> float:
        """
        Return interval thickness using normalized ordering.
        """
        return abs(self.base_tvdrkb - self.top_tvdrkb)


# --------------------------------------------------
# Log Curve
# --------------------------------------------------

@dataclass
class LogCurve:
    """A single curve (GR, NPHI, RHOB)."""
    depth_tvdrkb: np.ndarray
    values: np.ndarray
    curve_type: str
    is_offset: bool = True

    def __post_init__(self):
        self.depth_tvdrkb = np.asarray(self.depth_tvdrkb, dtype=float)
        self.values = np.asarray(self.values, dtype=float)
        self.curve_type = str(self.curve_type).strip()
        self.is_offset = bool(self.is_offset)

        if self.depth_tvdrkb.shape != self.values.shape:
            raise ValueError(
                "LogCurve depth_tvdrkb and values must have the same shape."
            )

    def shifted_for_display(self, depth_model: DepthModel) -> np.ndarray:
        """Return depth array shifted into current well TVDRKB display."""
        if not self.is_offset:
            return self.depth_tvdrkb
        return depth_model.offset_to_display_depth(self.depth_tvdrkb)


# --------------------------------------------------
# Project Data Container
# --------------------------------------------------

@dataclass
class ProjectData:
    """All persistent project data."""
    formations_groups: List[FormationGroup]
    formations_units: List[FormationUnit]
    lith_intervals: List[LithInterval]
    log_curves: List[LogCurve]
    depth_model: DepthModel