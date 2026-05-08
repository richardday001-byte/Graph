from PySide6.QtWidgets import QInputDialog


class EditingController:
    """
    Handles small editing-related GUI actions for the main window.
    """

    def __init__(self, main_window):
        self.main_window = main_window

    def set_minimum_interval_thickness(self):
        current_value = self.main_window.track_canvas.get_min_interval_thickness()

        value, ok = QInputDialog.getDouble(
            self.main_window,
            "Minimum Interval Thickness",
            "Minimum interval thickness (m TVDRKB):",
            current_value,
            0.0,
            1000.0,
            2,
        )

        if not ok:
            return

        self.main_window.track_canvas.set_min_interval_thickness(value)
        self.main_window.statusBar().showMessage(
            f"Minimum interval thickness set to {value:.2f} m",
            4000,
        )

    def merge_all_adjacent_intervals(self):
        before_count = len(
            self.main_window.project.lithology_manager.get_intervals()
        )

        if before_count == 0:
            self.main_window.statusBar().showMessage(
                "No intervals available to merge.",
                3000,
            )
            return

        self.main_window.track_canvas._snapshot()
        self.main_window.track_canvas._merge_adjacent_identical_intervals()

        after_count = len(
            self.main_window.project.lithology_manager.get_intervals()
        )
        merged_count = before_count - after_count

        self.main_window.track_canvas._cancel_interaction_state()
        self.main_window.track_canvas.redraw()

        if merged_count > 0:
            self.main_window.track_canvas.contentChanged.emit()
            self.main_window.statusBar().showMessage(
                f"Merged {merged_count} adjacent matching interval(s).",
                5000,
            )
        else:
            if self.main_window.track_canvas._undo_stack:
                self.main_window.track_canvas._undo_stack.pop()
            self.main_window.statusBar().showMessage(
                "No adjacent matching intervals found to merge.",
                4000,
            )