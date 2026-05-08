# core/io_import_reference_curves.py

import os
import numpy as np
from openpyxl import load_workbook
import lasio

from core.core_data_models import LogCurve


class ReferenceCurveImporter:
    """
    Unified importer for reference curves.

    Supports:
        - Excel (.xlsx, .xlsm)
        - LAS (.las)

    Returns:
        List[LogCurve]
    """

    # --------------------------------------------------
    # Public API
    # --------------------------------------------------

    def import_file(self, filepath):
        ext = os.path.splitext(filepath)[1].lower()

        if ext in (".xlsx", ".xlsm"):
            return self._import_excel(filepath)

        if ext == ".las":
            return self._import_las(filepath)

        raise ValueError(f"Unsupported file type: {ext}")

    # --------------------------------------------------
    # Excel Import
    # --------------------------------------------------

    def _import_excel(self, filepath):
        workbook = load_workbook(
            filepath,
            data_only=True,
            read_only=True,
        )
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

        depth_values = []
        curve_buffers = {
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

            row_curve_values = {}
            has_any_curve_value = False

            for curve_type, col_index in found_curve_columns.items():
                value = self._safe_float(self._get_cell(row, col_index))
                row_curve_values[curve_type] = value
                if value is not None:
                    has_any_curve_value = True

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

        curves = []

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
                    depth_tvdrkb=np.asarray(depth_values, dtype=float),
                    values=np.asarray(values, dtype=float),
                    curve_type=curve_type,
                    is_offset=True,
                )
            )

        if not curves:
            raise ValueError(
                "Curve columns were found, but no usable curve data was imported."
            )

        return curves

    # --------------------------------------------------
    # LAS Import
    # --------------------------------------------------

    def _import_las(self, filepath):
        las = lasio.read(filepath)

        depth = self._extract_las_depth(las)
        if depth is None or len(depth) == 0:
            raise ValueError("Could not read depth index from LAS file.")

        aliases = {
            "GR": ["GR", "GAMMA", "SGR", "CGR"],
            "NEU": ["NPHI", "NEU", "TNPH", "NPHI_LS", "CNL"],
            "DEN": ["RHOB", "DEN", "RHOZ", "ZDEN", "DENS"],
        }

        curves = []

        for curve_type, candidate_names in aliases.items():
            values = self._extract_las_curve_by_aliases(las, candidate_names)
            if values is None:
                continue

            values = np.asarray(values, dtype=float)

            if len(values) != len(depth):
                continue

            finite_mask = np.isfinite(depth) & np.isfinite(values)
            if not np.any(finite_mask):
                continue

            curves.append(
                LogCurve(
                    depth_tvdrkb=depth.copy(),
                    values=values,
                    curve_type=curve_type,
                    is_offset=True,
                )
            )

        if not curves:
            raise ValueError("No GR / NEU / DEN curves found in LAS file.")

        return curves

    def _extract_las_depth(self, las):
        try:
            index = las.index
        except Exception:
            index = None

        if index is None:
            return None

        return np.asarray(index, dtype=float)

    def _extract_las_curve_by_aliases(self, las, aliases):
        """
        Return the first matching LAS curve data as a numpy array.
        Handles both:
        - las[curve_name] returning ndarray
        - las[curve_name] returning an object with .data
        """
        alias_set = {alias.strip().upper() for alias in aliases}

        for curve in las.curves:
            mnemonic = str(getattr(curve, "mnemonic", "")).strip().upper()
            if mnemonic not in alias_set:
                continue

            try:
                data = las[mnemonic]
            except Exception:
                data = None

            if data is None:
                data = getattr(curve, "data", None)

            if data is None:
                continue

            return np.asarray(data, dtype=float)

        return None

    # --------------------------------------------------
    # Header / column detection
    # --------------------------------------------------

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
            "tnph",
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

    def _detect_header_and_columns(self, rows, max_scan_rows=25):
        best_row_index = None
        best_map = None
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

    def _find_depth_column(self, headers):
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

    def _find_curve_columns(self, headers):
        result = {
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
    def _get_cell(row, index):
        if index is None:
            return None
        if index < 0 or index >= len(row):
            return None
        return row[index]

    @staticmethod
    def _normalize_header(value):
        if value is None:
            return ""
        text = str(value).strip().lower()
        text = text.replace("\n", " ")
        text = " ".join(text.split())
        return text

    @staticmethod
    def _safe_float(value):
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
    def _all_nan(values):
        for value in values:
            if value == value:
                return False
        return True