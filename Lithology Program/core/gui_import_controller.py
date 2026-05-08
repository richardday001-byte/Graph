from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.core_data_models import LithInterval
from core.gui_import_dialogs import ImportOptionsDialog
from core.io_import_lithology_excel import (
    read_intervals_from_excel,
    simplify_imported_intervals,
)


class LithologyImportController:
    """
    Handles the GUI-driven lithology Excel import workflow for MainWindow.
    """

    def __init__(self, main_window):
        self.main_window = main_window

    def import_lithology_from_excel(self):
        filename, _ = QFileDialog.getOpenFileName(
            self.main_window,
            "Import Lithology from Excel",
            "",
            "Excel Files (*.xlsx *.xlsm *.xltx *.xltm)",
        )

        if not filename:
            return

        options_dialog = ImportOptionsDialog(
            self.main_window,
            default_simplify=self.main_window.import_simplify_default,
            default_min_thickness=self.main_window.import_min_thickness_default,
        )
        if options_dialog.exec() != ImportOptionsDialog.Accepted:
            return

        simplify_enabled, minimum_thickness = options_dialog.get_values()
        self.main_window.import_simplify_default = simplify_enabled
        self.main_window.import_min_thickness_default = minimum_thickness

        try:
            imported_intervals = read_intervals_from_excel(filename)
        except Exception as exc:
            QMessageBox.critical(
                self.main_window,
                "Import Failed",
                f"Could not import lithology from Excel.\n\n{exc}",
            )
            return

        if not imported_intervals:
            QMessageBox.warning(
                self.main_window,
                "Import Failed",
                "No valid intervals were found in the selected Excel file.",
            )
            return

        confirm_lines = [
            f"Import {len(imported_intervals)} interval(s) from Excel?",
            "",
            "This will replace the current lithology intervals.",
        ]

        if simplify_enabled:
            confirm_lines.extend(
                [
                    "",
                    "Simplification is ON.",
                    f"Minimum thickness: {minimum_thickness:.2f} m",
                ]
            )
        else:
            confirm_lines.extend(
                [
                    "",
                    "Simplification is OFF.",
                ]
            )

        confirm = QMessageBox.question(
            self.main_window,
            "Import Lithology",
            "\n".join(confirm_lines),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )

        if confirm != QMessageBox.Yes:
            return

        original_count = len(imported_intervals)
        intervals_to_apply = [
            LithInterval(
                interval.top_tvdrkb,
                interval.base_tvdrkb,
                interval.lithology,
            )
            for interval in imported_intervals
        ]

        removed_by_simplification = 0
        if simplify_enabled and minimum_thickness > 0.0:
            intervals_to_apply, removed_by_simplification = simplify_imported_intervals(
                intervals_to_apply,
                minimum_thickness,
                epsilon=self.main_window._import_simplify_epsilon,
            )

        before_final_merge_count = len(intervals_to_apply)

        self.main_window.track_canvas._snapshot()
        self.main_window.project.lithology_manager.intervals = intervals_to_apply
        self.main_window.track_canvas._merge_adjacent_identical_intervals()
        self.main_window.track_canvas._cancel_interaction_state()
        self.main_window.track_canvas.redraw()
        self.main_window.track_canvas.contentChanged.emit()

        final_count = len(self.main_window.project.lithology_manager.intervals)
        removed_by_adjacent_merge = before_final_merge_count - final_count
        total_removed = original_count - final_count

        summary_lines = [
            f"Imported {original_count} interval(s) from Excel.",
            f"Remaining after import cleanup: {final_count}.",
        ]

        if simplify_enabled and minimum_thickness > 0.0:
            summary_lines.append(
                f"Simplified away {removed_by_simplification} thin interval(s) below {minimum_thickness:.2f} m."
            )
        else:
            summary_lines.append("Import simplification was disabled.")

        summary_lines.append(
            f"Auto-merged {removed_by_adjacent_merge} adjacent match(es) after simplification."
        )
        summary_lines.append(
            f"Total removed during import cleanup: {total_removed}."
        )

        self.main_window.statusBar().showMessage(" ".join(summary_lines), 8000)

        QMessageBox.information(
            self.main_window,
            "Import Complete",
            "\n".join(summary_lines),
        )