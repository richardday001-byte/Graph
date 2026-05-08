# io_export_predict.py

from openpyxl import Workbook
from typing import List, Dict


class PredictExporter:
    """
    Exports the 4 Predict tables into one Excel file:
    - Formation group (Tab 1)
    - Formation unit (Tab 2)
    - Lithology (Tab 3)
    - Lithology Types (Tab 4)
    """

    def __init__(self):
        pass

    # ----------------------------------------------------
    # Main export function
    # ----------------------------------------------------
    def export(
        self,
        groups_rows: List[Dict],
        units_rows: List[Dict],
        lith_rows: List[Dict],
        lith_types: List[str],
        filename: str
    ):
        """
        Creates a 4-sheet Excel file exactly like Predict.
        """
        wb = Workbook()

        # ------------------------
        # Sheet 1: Formation group
        # ------------------------
        s1 = wb.active
        s1.title = "Formation group"
        s1.append(["Name", "Top Depth", "Top Age", "Description"])

        for row in groups_rows:
            s1.append([
                row["Name"],
                row["Top Depth"],
                row["Top Age"],
                row["Description"]
            ])

        # ------------------------
        # Sheet 2: Formation unit
        # ------------------------
        s2 = wb.create_sheet("Formation unit")
        s2.append(["Name", "Top Depth", "Top Age", "Lithology", "TWT"])

        for row in units_rows:
            s2.append([
                row["Name"],
                row["Top Depth"],
                row["Top Age"],
                row["Lithology"],
                row["TWT"]
            ])

        # ------------------------
        # Sheet 3: Lithology
        # ------------------------
        s3 = wb.create_sheet("Lithology")
        s3.append(["Lithology", "Top", "UMV", "PP", "Q"])

        for row in lith_rows:
            s3.append([
                row["Lithology"],
                row["Top"],
                row["UMV"],
                row["PP"],
                row["Q"]
            ])

        # ------------------------
        # Sheet 4: Lithology Types
        # ------------------------
        s4 = wb.create_sheet("Lithology Types")
        for lith in lith_types:
            s4.append([lith])

        # Save Excel file
        wb.save(filename)

        print(f"✅ Predict file exported: {filename}")