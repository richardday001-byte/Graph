# io_import_logs.py

import csv
import numpy as np
from typing import List
from core_data_models import LogCurve


# -----------------------------------------------------
# Generic CSV / ASCII Log Importer
# -----------------------------------------------------

def import_logs_from_csv(
        filepath: str,
        depth_column: str = "Depth",
        curve_map: dict = None,
        delimiter: str = ",",
) -> List[LogCurve]:
    """
    Import logs from CSV / ASCII file.

    Parameters
    ----------
    filepath : str
        Path to file
    depth_column : str
        Column containing TVDRKB
    curve_map : dict
        Maps file column -> curve type, e.g.:
        {
            "GR": "GR",
            "NPHI": "NEU",
            "RHOB": "DEN"
        }
    delimiter : str
        File delimiter (, ; tab)
    """

    if curve_map is None:
        raise ValueError("curve_map must be provided")

    depths = []
    curves = {ctype: [] for ctype in curve_map.values()}

    with open(filepath, newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        for row in reader:
            depths.append(float(row[depth_column]))
            for file_col, curve_type in curve_map.items():
                curves[curve_type].append(float(row[file_col]))

    depth_array = np.array(depths)

    log_curves = []
    for curve_type, values in curves.items():
        log_curves.append(
            LogCurve(
                depth_tvdrkb=depth_array,
                values=np.array(values),
                curve_type=curve_type,
                is_offset=True
            )
        )

    return log_curves


# -----------------------------------------------------
# Minimal LAS Importer (safe, dependency-free)
# -----------------------------------------------------

def import_logs_from_las(
        filepath: str,
        curve_map: dict
) -> List[LogCurve]:
    """
    Very minimal LAS reader.
    Assumes:
    - ~A section exists
    - Depth is first column
    - Data space-delimited
    - TVDRKB depth reference
    """

    data_started = False
    data_rows = []

    with open(filepath, "r") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue

            if line.upper().startswith("~A"):
                data_started = True
                continue

            if data_started:
                parts = line.split()
                data_rows.append(parts)

    data = np.array(data_rows, dtype=float)

    depth = data[:, 0]

    log_curves = []
    for col_index, curve_type in curve_map.items():
        log_curves.append(
            LogCurve(
                depth_tvdrkb=depth,
                values=data[:, col_index],
                curve_type=curve_type,
                is_offset=True
            )
        )

    return log_curves