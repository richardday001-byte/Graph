# core_project.py

import json
from typing import List
import numpy as np

from core.core_data_models import (
    DepthModel,
    LogCurve,
    LithInterval,
)
from core.core_intervals import LithologyIntervalManager
from core.core_formation_manager import FormationManager
from core.core_well_reference import WellReference, DISPLAY_DEPTH_MODES


class Project:
    """
    Container for the entire lithology project.
    This is what the GUI interacts with.

    The current project well is the master reference frame.
    Imported / offset data can be aligned to this project using the
    selected display depth mode.
    """

    def __init__(self):
        self.formation_manager = FormationManager()
        self.lithology_manager = LithologyIntervalManager()
        self.log_curves: List[LogCurve] = []
        self.depth_model = DepthModel()

        # --------------------------------------------------
        # Project well reference
        # --------------------------------------------------
        self.current_well_reference = WellReference()
        self.offset_well_reference = WellReference()
        self.display_depth_mode = "TVDRKB"

        # Future placeholder for imported reference well datasets
        self.imported_wells = []

    # --------------------------------------------------
    # Log handling
    # --------------------------------------------------

    def add_logs(self, logs: List[LogCurve]):
        """Append imported log curves."""
        if not logs:
            return
        self.log_curves.extend(logs)

    def add_log_curve(self, log_curve: LogCurve):
        """Append a single imported log curve."""
        if log_curve is None:
            return
        self.log_curves.append(log_curve)

    def clear_logs(self):
        """Remove all log curves."""
        self.log_curves.clear()

    def clear_log_curves(self):
        """Alias for clarity / future use."""
        self.clear_logs()

    def get_log_curves(self) -> List[LogCurve]:
        """Return current project log curves."""
        return self.log_curves

    # --------------------------------------------------
    # Legacy air gap handling
    # --------------------------------------------------

    def set_current_airgap(self, value: float):
        """
        Backward-compatible setter.
        Also updates the project well reference.
        """
        value = float(value)
        self.depth_model.current_airgap = value
        self.current_well_reference.air_gap_m = value

    def set_offset_airgap(self, value: float):
        """
        Backward-compatible setter.
        Also updates the offset well reference.
        """
        value = float(value)
        self.depth_model.offset_airgap = value
        self.offset_well_reference.air_gap_m = value

    # --------------------------------------------------
    # Project well reference helpers
    # --------------------------------------------------

    def set_display_depth_mode(self, mode: str):
        """
        Set project-wide display depth mode.
        """
        mode = str(mode).strip().upper()
        if mode in DISPLAY_DEPTH_MODES:
            self.display_depth_mode = mode

    def set_current_well_reference(
        self,
        kb_elevation_m: float | None = None,
        air_gap_m: float | None = None,
        water_depth_m: float | None = None,
        datum_shift_m: float | None = None,
    ):
        """
        Update current project well reference values.
        """
        if kb_elevation_m is not None:
            self.current_well_reference.kb_elevation_m = float(kb_elevation_m)

        if air_gap_m is not None:
            self.current_well_reference.air_gap_m = float(air_gap_m)
            self.depth_model.current_airgap = float(air_gap_m)

        if water_depth_m is not None:
            self.current_well_reference.water_depth_m = float(water_depth_m)

        if datum_shift_m is not None:
            self.current_well_reference.datum_shift_m = float(datum_shift_m)

    def set_offset_well_reference(
        self,
        kb_elevation_m: float | None = None,
        air_gap_m: float | None = None,
        water_depth_m: float | None = None,
        datum_shift_m: float | None = None,
    ):
        """
        Update offset well reference values.
        """
        if kb_elevation_m is not None:
            self.offset_well_reference.kb_elevation_m = float(kb_elevation_m)

        if air_gap_m is not None:
            self.offset_well_reference.air_gap_m = float(air_gap_m)
            self.depth_model.offset_airgap = float(air_gap_m)

        if water_depth_m is not None:
            self.offset_well_reference.water_depth_m = float(water_depth_m)

        if datum_shift_m is not None:
            self.offset_well_reference.datum_shift_m = float(datum_shift_m)

    def get_reference_shift(
        self,
        imported_reference: WellReference | None = None,
    ) -> float:
        """
        Compute vertical shift needed to align imported well data
        to the current project reference in the selected display mode.

        Positive shift means the imported data plots deeper.
        """
        if imported_reference is None:
            imported_reference = self.offset_well_reference

        project_offset = self.current_well_reference.reference_offset(
            self.display_depth_mode
        )
        imported_offset = imported_reference.reference_offset(
            self.display_depth_mode
        )

        return imported_offset - project_offset

    def get_shifted_depth(
        self,
        depth: float,
        imported_reference: WellReference | None = None,
    ) -> float:
        """
        Return a single shifted depth value for plotting.
        """
        return float(depth) + self.get_reference_shift(imported_reference)

    def get_shifted_depth_array(
        self,
        depth_array,
        imported_reference: WellReference | None = None,
    ) -> np.ndarray:
        """
        Return a shifted numpy depth array for plotting imported data.
        """
        depths = np.asarray(depth_array, dtype=float)
        shift = self.get_reference_shift(imported_reference)
        return depths + shift

    # --------------------------------------------------
    # Serialization helpers
    # --------------------------------------------------

    def to_dict(self) -> dict:
        """
        Convert project state to a JSON-serializable dictionary.
        """
        return {
            "display_depth_mode": self.display_depth_mode,
            "well_reference": {
                "current": {
                    "kb_elevation_m": float(
                        self.current_well_reference.kb_elevation_m
                    ),
                    "air_gap_m": float(
                        self.current_well_reference.air_gap_m
                    ),
                    "water_depth_m": float(
                        self.current_well_reference.water_depth_m
                    ),
                    "datum_shift_m": float(
                        self.current_well_reference.datum_shift_m
                    ),
                },
                "offset": {
                    "kb_elevation_m": float(
                        self.offset_well_reference.kb_elevation_m
                    ),
                    "air_gap_m": float(
                        self.offset_well_reference.air_gap_m
                    ),
                    "water_depth_m": float(
                        self.offset_well_reference.water_depth_m
                    ),
                    "datum_shift_m": float(
                        self.offset_well_reference.datum_shift_m
                    ),
                },
            },
            # Legacy block retained for backward compatibility
            "airgaps": {
                "current": float(self.depth_model.current_airgap),
                "offset": float(self.depth_model.offset_airgap),
            },
            "formations": {
                "groups": [
                    {
                        "name": g.name,
                        "top_tvdrkb": float(g.top_tvdrkb),
                    }
                    for g in self.formation_manager.groups
                ],
                "units": [
                    {
                        "name": u.name,
                        "top_tvdrkb": float(u.top_tvdrkb),
                    }
                    for u in self.formation_manager.units
                ],
            },
            "lithology": [
                {
                    "top": float(i.top_tvdrkb),
                    "base": float(i.base_tvdrkb),
                    "lithology": i.lithology,
                }
                for i in self.lithology_manager.get_intervals()
            ],
            "logs": [
                {
                    "curve_type": log.curve_type,
                    "depth_tvdrkb": log.depth_tvdrkb.tolist(),
                    "values": log.values.tolist(),
                    "is_offset": bool(log.is_offset),
                }
                for log in self.log_curves
            ],
        }

    def from_dict(self, data: dict):
        """
        Load project state from a dictionary.
        Missing sections fall back to safe defaults.
        """
        if not isinstance(data, dict):
            raise ValueError("Project data must be a dictionary.")

        # --------------------------
        # Display mode
        # --------------------------
        mode = str(data.get("display_depth_mode", "TVDRKB")).strip().upper()
        self.display_depth_mode = (
            mode if mode in DISPLAY_DEPTH_MODES else "TVDRKB"
        )

        # --------------------------
        # Well reference
        # --------------------------
        well_reference = data.get("well_reference", {})

        current_ref = well_reference.get("current", {})
        offset_ref = well_reference.get("offset", {})

        self.current_well_reference = WellReference(
            kb_elevation_m=float(current_ref.get("kb_elevation_m", 0.0)),
            air_gap_m=float(current_ref.get("air_gap_m", 0.0)),
            water_depth_m=float(current_ref.get("water_depth_m", 0.0)),
            datum_shift_m=float(current_ref.get("datum_shift_m", 0.0)),
        )

        self.offset_well_reference = WellReference(
            kb_elevation_m=float(offset_ref.get("kb_elevation_m", 0.0)),
            air_gap_m=float(offset_ref.get("air_gap_m", 0.0)),
            water_depth_m=float(offset_ref.get("water_depth_m", 0.0)),
            datum_shift_m=float(offset_ref.get("datum_shift_m", 0.0)),
        )

        # --------------------------
        # Legacy air gaps
        # Fallback if old projects are loaded
        # --------------------------
        airgaps = data.get("airgaps", {})

        current_airgap = float(
            airgaps.get("current", self.current_well_reference.air_gap_m)
        )
        offset_airgap = float(
            airgaps.get("offset", self.offset_well_reference.air_gap_m)
        )

        self.depth_model.current_airgap = current_airgap
        self.depth_model.offset_airgap = offset_airgap

        # If no new-format air gap exists, use legacy values
        if "air_gap_m" not in current_ref:
            self.current_well_reference.air_gap_m = current_airgap

        if "air_gap_m" not in offset_ref:
            self.offset_well_reference.air_gap_m = offset_airgap

        # --------------------------
        # Formations
        # --------------------------
        formations = data.get("formations", {})
        groups_data = formations.get("groups", [])
        units_data = formations.get("units", [])

        self.formation_manager.groups.clear()
        self.formation_manager.units.clear()

        for g in groups_data:
            if not isinstance(g, dict):
                continue

            name = str(g.get("name", "")).strip()
            top = g.get("top_tvdrkb", 0.0)

            if not name:
                continue

            try:
                self.formation_manager.add_group(name, float(top))
            except (TypeError, ValueError):
                continue

        for u in units_data:
            if not isinstance(u, dict):
                continue

            name = str(u.get("name", "")).strip()
            top = u.get("top_tvdrkb", 0.0)

            if not name:
                continue

            try:
                self.formation_manager.add_unit(name, float(top))
            except (TypeError, ValueError):
                continue

        # --------------------------
        # Lithology intervals
        # --------------------------
        lithology_data = data.get("lithology", [])

        if hasattr(self.lithology_manager, "clear"):
            self.lithology_manager.clear()
        else:
            self.lithology_manager.intervals.clear()

        for item in lithology_data:
            if not isinstance(item, dict):
                continue

            try:
                top = float(item.get("top", 0.0))
                base = float(item.get("base", 0.0))
                lithology = str(item.get("lithology", "")).strip()
            except (TypeError, ValueError):
                continue

            if not lithology:
                continue

            try:
                self.lithology_manager.add_interval(
                    LithInterval(top, base, lithology)
                )
            except Exception:
                continue

        # --------------------------
        # Logs
        # --------------------------
        logs_data = data.get("logs", [])
        self.log_curves.clear()

        for log in logs_data:
            if not isinstance(log, dict):
                continue

            try:
                depth_tvdrkb = np.array(
                    log.get("depth_tvdrkb", []),
                    dtype=float,
                )
                values = np.array(
                    log.get("values", []),
                    dtype=float,
                )
                curve_type = str(log.get("curve_type", "")).strip()
                is_offset = bool(log.get("is_offset", False))
            except (TypeError, ValueError):
                continue

            if not curve_type:
                continue

            if len(depth_tvdrkb) != len(values):
                continue

            self.log_curves.append(
                LogCurve(
                    depth_tvdrkb=depth_tvdrkb,
                    values=values,
                    curve_type=curve_type,
                    is_offset=is_offset,
                )
            )

    # --------------------------------------------------
    # Save / Load Project
    # --------------------------------------------------

    def save(self, filepath: str):
        """
        Save project state to JSON.
        """
        data = self.to_dict()

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

        print(f"Project saved: {filepath}")

    def load(self, filepath: str):
        """
        Load project state from JSON into this existing Project instance.
        """
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.from_dict(data)
        print(f"Project loaded: {filepath}")

    # --------------------------------------------------
    # Predict Export Helper
    # --------------------------------------------------

    def get_predict_export_data(self):
        """
        Convenience method for exporter.
        """
        return (
            self.formation_manager.get_predict_group_rows(),
            self.formation_manager.get_predict_unit_rows(),
            self.lithology_manager.get_predict_rows(),
        )

    # --------------------------------------------------
    # Debugging
    # --------------------------------------------------

    def __repr__(self):
        return (
            f"<Project "
            f"groups={len(self.formation_manager.groups)}, "
            f"units={len(self.formation_manager.units)}, "
            f"intervals={len(self.lithology_manager.intervals)}, "
            f"logs={len(self.log_curves)}, "
            f"display_mode={self.display_depth_mode}>"
        )