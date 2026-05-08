# core/io_import_reference_curves_excel.py

from __future__ import annotations

from typing import Dict, List, Optional, Tuple
from openpyxl import load_workbook

from core.core_data_models import LogCurve


class ReferenceCurveExcelImporter:
    """
    Import reference log curves from Excel.

    Expected behavior:
    - detect header row automatically
    - detect depth column
    - detect curve columns for GR / NEU / DEN
    - skip invalid rows safely
    - return a list of LogCurve objects

    Curves are returned in the current project LogCurve format:
        LogCurve(
            depth_tvdrkb=...,
            values=...,
            curve_type="GR" / "NEU" / "DEN",
            is_offset=True,
        )
    """

    DEPTH_ALIASES = {
        "depth",
        "dept",
        "md",
        "tvd",
        "tvdss",
        "tvdrkb",
        "tvdmsl",
        "measured depth",
        "true vertical depth",
        "depth(m)",
        "depth m",
    }

    CURVE_ALIASES = {
        "GR": {
            "gr",
            "gamma",
            "gamma ray",
            "gammaray",
            "gamma_ray",
            "api",
        },
        "NEU": {
            "neu",
            "nphi",
            "neutron",
            "neutron porosity",
            "neutron_porosity",
            "cnl",
        },
        "DEN": {
            "den",
            "rhob",
            "density",
            "bulk density",
            "bulk_density",
            "rho",
        },
    }

    def import_file(self, filepath: str) -> List[LogCurve]:
        """
        Read an Excel file and return imported LogCurve objects.
        """
        workbook = load_workbook(filepath, data_only=True, read_only=True)
        sheet = workbook.active

        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            raise ValueError("Excel file is empty.")

        header_row_index, column_map = self._detect_header_and_columns(rows)

        if header_row_index is None:
            raise ValueError(
                "Could not detect a valid header row with depth and curve columns."
            )

        if column_map["depth"] is None:
            raise ValueError("Could not detect a depth column.")

        found_curve_columns = {
            key: value
            for key, value in column_map["curves"].items()
            if value is not None
        }

        if not found_curve_columns:
            raise ValueError("No GR, NEU, or DEN columns were detected.")

        data_start_index = header_row_index + 1

        depth_values: List[float] = []
        curve_buffers: Dict[str, List[float]] = {
            "GR": [],
            "NEU": [],
            "DEN": [],
        }

        depth_col = column_map["depth"]

        for row in rows[data_start_index:]:
            if row is None:
                continue

            depth = self._safe_float(self._get_cell(row, depth_col))
            if depth is None:
                continue

            row_curve_values: Dict[str, Optional[float]] = {}
            has_any_curve_value = False

            for curve_type, col_index in found_curve_columns.items():
                value = self._safe_float(self._get_cell(row, col_index))
                row_curve_values[curve_type] = value
                if value is not None:
                    has_any_curve_value = True

            # Ignore rows with depth but no usable curve values
            if not has_any_curve_value:
                continue

            depth_values.append(depth)

            for curve_type in curve_buffers:
                value = row_curve_values.get(curve_type)
                if value is None:
                    curve_buffers[curve_type].append(float("nan"))
                else:
                    curve_buffers[curve_type].append(value)

        if not depth_values:
            raise ValueError("No valid depth/curve data rows were found.")

        curves: List[LogCurve] = []

        for curve_type in ("GR", "NEU", "DEN"):
            values = curve_buffers[curve_type]

            if curve_type not in found_curve_columns:
                continue

            if not values:
                continue

            if self._all_nan(values):
                continue

            curves.append(
                LogCurve(
                    depth_tvdrkb=depth_values,
                    values=values,
                    curve_type=curve_type,
                    is_offset=True,
                )
            )

        if not curves:
            raise ValueError("Curve columns were found, but no usable curve data was imported.")

        return curves

    # --------------------------------------------------
    # Header / column detection
    # --------------------------------------------------

    def _detect_header_and_columns(
        self,
        rows: List[Tuple],
        max_scan_rows: int = 25,
    ) -> Tuple[Optional[int], Dict]:
        """
        Find the most likely header row and map columns.

        Returns:
            (
                header_row_index,
                {
                    "depth": int | None,
                    "curves": {
                        "GR": int | None,
                        "NEU": int | None,
                        "DEN": int | None,
                    }
                }
            )
        """
        best_row_index: Optional[int] = None
        best_map: Optional[Dict] = None
        best_score = -1

        scan_limit = min(len(rows), max_scan_rows)

        for row_index in range(scan_limit):
            row = rows[row_index]
            if row is None:
                continue

            normalized = [self._normalize_header(cell) for cell in row]

            depth_col = self._find_depth_column(normalized)
            curve_cols = self._find_curve_columns(normalized)

            score = 0
            if depth_col is not None:
                score += 3
            score += sum(1 for v in curve_cols.values() if v is not None)

            if score > best_score:
                best_score = score
                best_row_index = row_index
                best_map = {
                    "depth": depth_col,
                    "curves": curve_cols,
                }

        if best_score <= 0 or best_map is None:
            return None, {
                "depth": None,
                "curves": {"GR": None, "NEU": None, "DEN": None},
            }

        return best_row_index, best_map

    def _find_depth_column(self, headers: List[str]) -> Optional[int]:
        for i, header in enumerate(headers):
            if not header:
                continue

            if header in self.DEPTH_ALIASES:
                return i

            compact = header.replace(" ", "")
            if compact in self.DEPTH_ALIASES:
                return i

            if "depth" in header:
                return i
            if "tvdrkb" in header:
                return i
            if "tvdss" in header:
                return i
            if "tvdmsl" in header:
                return i

        return None

    def _find_curve_columns(self, headers: List[str]) -> Dict[str, Optional[int]]:
        result: Dict[str, Optional[int]] = {
            "GR": None,
            "NEU": None,
            "DEN": None,
        }

        for curve_type, aliases in self.CURVE_ALIASES.items():
            for i, header in enumerate(headers):
                if not header:
                    continue

                compact = header.replace(" ", "")

                if header in aliases or compact in aliases:
                    result[curve_type] = i
                    break

                if curve_type == "GR" and (
                    "gamma" in header or header == "gr" or compact == "gr"
                ):
                    result[curve_type] = i
                    break

                if curve_type == "NEU" and (
                    "neutron" in header or "nphi" in header or compact == "neu"
                ):
                    result[curve_type] = i
                    break

                if curve_type == "DEN" and (
                    "density" in header or "rhob" in header or compact == "den"
                ):
                    result[curve_type] = i
                    break

        return result

    # --------------------------------------------------
    # Utilities
    # --------------------------------------------------

    @staticmethod
    def _get_cell(row: Tuple, index: Optional[int]):
        if index is None:
            return None
        if index < 0 or index >= len(row):
            return None
        return row[index]

    @staticmethod
    def _normalize_header(value) -> str:
        if value is None:
            return ""
        text = str(value).strip().lower()
        text = text.replace("\n", " ")
        text = " ".join(text.split())
        return text

    @staticmethod
    def _safe_float(value) -> Optional[float]:
        if value is None:
            return None

        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None

            value = value.replace(",", ".")

        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _all_nan(values: List[float]) -> bool:
        for value in values:
            if value == value:  # NaN is never equal to itself
                return False
        return True