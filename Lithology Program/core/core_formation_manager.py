# core_formation_manager.py

from typing import List

from core.core_data_models import FormationGroup, FormationUnit


class FormationManager:
    """
    Manages formation groups and formation units.

    Responsibilities:
    - Keep groups and units sorted by TVDRKB depth
    - Provide snapping support for lithology drawing
    - Provide clean Predict-compatible export rows
    """

    def __init__(self):
        self.groups: List[FormationGroup] = []
        self.units: List[FormationUnit] = []

    # --------------------------------------------------
    # Internal helpers
    # --------------------------------------------------

    @staticmethod
    def _normalize_name(name: str) -> str:
        return str(name).strip()

    def _group_exists(
        self,
        name: str,
        top_tvdrkb: float,
        tol: float = 1e-6,
    ) -> bool:
        """
        True if a group already exists with the same name and depth.
        Same depth alone is NOT treated as duplicate.
        """
        name = self._normalize_name(name).lower()
        top_tvdrkb = float(top_tvdrkb)

        for g in self.groups:
            if (
                g.name.strip().lower() == name
                and abs(g.top_tvdrkb - top_tvdrkb) <= tol
            ):
                return True
        return False

    def _unit_exists(
        self,
        name: str,
        top_tvdrkb: float,
        tol: float = 1e-6,
    ) -> bool:
        """
        True if a unit already exists with the same name and depth.
        Same depth alone is NOT treated as duplicate.
        """
        name = self._normalize_name(name).lower()
        top_tvdrkb = float(top_tvdrkb)

        for u in self.units:
            if (
                u.name.strip().lower() == name
                and abs(u.top_tvdrkb - top_tvdrkb) <= tol
            ):
                return True
        return False

    # --------------------------------------------------
    # Add formations
    # --------------------------------------------------

    def add_group(self, name: str, top_tvdrkb: float):
        """
        Add a formation group and keep the list sorted.

        Exact duplicates (same name + same depth) are ignored.
        Same depth with different names is allowed.
        """
        name = self._normalize_name(name)
        top_tvdrkb = float(top_tvdrkb)

        if not name:
            return

        if self._group_exists(name, top_tvdrkb):
            return

        self.groups.append(FormationGroup(name, top_tvdrkb))
        self._sort_groups()

    def add_unit(self, name: str, top_tvdrkb: float):
        """
        Add a formation unit and keep the list sorted.

        Exact duplicates (same name + same depth) are ignored.
        Same depth with different names is allowed.
        """
        name = self._normalize_name(name)
        top_tvdrkb = float(top_tvdrkb)

        if not name:
            return

        if self._unit_exists(name, top_tvdrkb):
            return

        self.units.append(FormationUnit(name, top_tvdrkb))
        self._sort_units()

    def add_imported_top(self, name: str, top_tvdrkb: float, kind: str):
        """
        Route an imported top into the correct collection.

        Parameters
        ----------
        name : str
            Top name.
        top_tvdrkb : float
            Depth in TVDRKB.
        kind : str
            Expected values:
            - "formation"
            - "unit"
            - "group"

        Notes
        -----
        - "formation" is treated as a unit.
        - Exact duplicates are ignored.
        - Same depth across different names is allowed.
        """
        kind_l = str(kind).strip().lower()

        if kind_l in ("formation", "unit"):
            self.add_unit(name, top_tvdrkb)
        elif kind_l == "group":
            self.add_group(name, top_tvdrkb)

    # --------------------------------------------------
    # Delete
    # --------------------------------------------------

    def delete_group_at_depth(self, depth: float, tol: float = 1e-6):
        """
        Delete all groups whose depth matches within tolerance.
        """
        depth = float(depth)
        self.groups = [
            g for g in self.groups
            if abs(g.top_tvdrkb - depth) > tol
        ]

    def delete_unit_at_depth(self, depth: float, tol: float = 1e-6):
        """
        Delete all units whose depth matches within tolerance.
        """
        depth = float(depth)
        self.units = [
            u for u in self.units
            if abs(u.top_tvdrkb - depth) > tol
        ]

    def clear(self):
        """
        Remove all groups and units.
        """
        self.groups.clear()
        self.units.clear()

    # --------------------------------------------------
    # Sorting
    # --------------------------------------------------

    def _sort_groups(self):
        self.groups.sort(key=lambda g: g.top_tvdrkb)

    def _sort_units(self):
        self.units.sort(key=lambda u: u.top_tvdrkb)

    # --------------------------------------------------
    # Queries
    # --------------------------------------------------

    def get_all_tops(self) -> List[float]:
        """
        Return all formation boundary depths from groups and units.
        """
        return (
            [g.top_tvdrkb for g in self.groups] +
            [u.top_tvdrkb for u in self.units]
        )

    # --------------------------------------------------
    # Snapping logic
    # --------------------------------------------------

    def snap_depth(self, depth: float, tolerance: float = 0.5) -> float:
        """
        Snap to the nearest formation boundary if within tolerance.

        Parameters
        ----------
        depth : float
            Candidate depth in TVDRKB.
        tolerance : float
            Snapping threshold in TVDRKB units.

        Returns
        -------
        float
            Snapped depth if a nearby formation top exists,
            otherwise the original depth.
        """
        depth = float(depth)
        tolerance = max(0.0, float(tolerance))

        all_tops = self.get_all_tops()
        if not all_tops:
            return depth

        closest = min(all_tops, key=lambda x: abs(x - depth))
        if abs(closest - depth) <= tolerance:
            return closest

        return depth

    # --------------------------------------------------
    # Predict export
    # --------------------------------------------------

    def get_predict_group_rows(self):
        """
        Tab 1: Formation Groups
        Columns: Name | Top Depth | Top Age | Description
        """
        return [
            {
                "Name": g.name,
                "Top Depth": g.top_tvdrkb,
                "Top Age": 0,
                "Description": "",
            }
            for g in self.groups
        ]

    def get_predict_unit_rows(self):
        """
        Tab 2: Formation Units
        Columns: Name | Top Depth | Top Age | Lithology | TWT
        """
        return [
            {
                "Name": u.name,
                "Top Depth": u.top_tvdrkb,
                "Top Age": 0,
                "Lithology": "0 - No colour",
                "TWT": 0,
            }
            for u in self.units
        ]

    # --------------------------------------------------
    # Validation / debugging
    # --------------------------------------------------

    def validate_sorted(self) -> bool:
        """
        Check whether groups and units are sorted by ascending depth.
        """
        for collection in (self.groups, self.units):
            for i in range(len(collection) - 1):
                if collection[i].top_tvdrkb > collection[i + 1].top_tvdrkb:
                    return False
        return True

    def __repr__(self):
        return (
            f"<FormationManager "
            f"groups={len(self.groups)} "
            f"units={len(self.units)}>"
        )