from PySide6.QtWidgets import QMessageBox


class StatisticsController:
    """
    Handles GUI statistics dialogs for the main window.
    """

    def __init__(self, main_window):
        self.main_window = main_window

    def show_interval_statistics(self):
        intervals = self.main_window.project.lithology_manager.get_intervals()

        if not intervals:
            QMessageBox.information(
                self.main_window,
                "Interval Statistics",
                "No lithology intervals available.",
            )
            return

        total_coverage = sum(
            interval.base_tvdrkb - interval.top_tvdrkb
            for interval in intervals
        )

        lithology_totals = {}
        min_top = min(interval.top_tvdrkb for interval in intervals)
        max_base = max(interval.base_tvdrkb for interval in intervals)

        for interval in intervals:
            thickness = interval.base_tvdrkb - interval.top_tvdrkb
            lithology_totals.setdefault(interval.lithology, 0.0)
            lithology_totals[interval.lithology] += thickness

        lines = [
            f"Interval count: {len(intervals)}",
            f"Coverage top: {min_top:.1f} m TVDRKB",
            f"Coverage base: {max_base:.1f} m TVDRKB",
            f"Total interpreted thickness: {total_coverage:.1f} m",
            "",
            "Thickness by lithology:",
        ]

        for lithology, thickness in sorted(
            lithology_totals.items(),
            key=lambda item: (-item[1], item[0].lower()),
        ):
            percent = (
                thickness / total_coverage * 100.0
                if total_coverage > 0
                else 0.0
            )
            lines.append(
                f"• {lithology}: {thickness:.1f} m ({percent:.1f}%)"
            )

        QMessageBox.information(
            self.main_window,
            "Interval Statistics",
            "\n".join(lines),
        )