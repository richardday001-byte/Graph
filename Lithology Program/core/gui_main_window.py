import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QDialog,
)

# ---- Core imports ----
from core.gui_track_canvas import TrackCanvas
from core.gui_dock_builder import MainWindowDockBuilder
from core.gui_editing_controller import EditingController
from core.gui_import_controller import LithologyImportController
from core.gui_reference_curve_import_controller import (
    ReferenceCurveImportController,
)
from core.gui_menu_builder import MainWindowMenuBuilder
from core.gui_project_file_actions import ProjectFileActions
from core.gui_statistics_controller import StatisticsController
from core.core_project import Project
from core.io_export_predict import PredictExporter
from core.io_import_lithology_excel import IMPORT_SIMPLIFY_EPSILON
from core.gui_import_formation_tops_dialog import FormationTopsImportDialog


class MainWindow(QMainWindow):
    """
    Main application window for the Predict Lithology Editor.
    """

    def __init__(self):
        super().__init__()

        # --------------------------------------------------
        # Backend project
        # --------------------------------------------------
        self.project = Project()
        self.exporter = PredictExporter()

        # Currently selected lithology
        self.current_lithology = "NPD Sandstone"

        # Project state
        self.current_project_path = None
        self._is_dirty = False

        # Autosave
        self.autosave_interval_ms = 60_000
        self.autosave_timer = None

        # Import defaults
        self.import_simplify_default = True
        self.import_min_thickness_default = 5.0
        self._import_simplify_epsilon = IMPORT_SIMPLIFY_EPSILON

        # Keep references to dock widgets / child widgets
        self.lithology_palette_dock = None
        self.formation_manager_dock = None
        self.formation_manager_widget = None
        self.depth_controls_dock = None
        self.depth_control_widget = None
        self.well_reference_dock = None
        self.well_reference_widget = None

        # Actions
        self.minimum_thickness_action = None
        self.split_action = None
        self.replace_action = None
        self.merge_action = None
        self.merge_all_action = None
        self.import_excel_action = None
        self.import_formation_tops_action = None
        self.import_reference_curves_action = None
        self.statistics_action = None
        self.show_formation_labels_action = None

        # Helpers
        self.file_actions = ProjectFileActions(self)
        self.menu_builder = MainWindowMenuBuilder(self)
        self.import_controller = LithologyImportController(self)
        self.reference_curve_import_controller = (
            ReferenceCurveImportController(self)
        )
        self.dock_builder = MainWindowDockBuilder(self)
        self.statistics_controller = StatisticsController(self)
        self.editing_controller = EditingController(self)

        # --------------------------------------------------
        # Window setup
        # --------------------------------------------------
        self.setWindowTitle("Predict Lithology Editor")
        self.setGeometry(100, 100, 1400, 900)

        # --------------------------------------------------
        # CENTRAL CANVAS (must be created FIRST)
        # --------------------------------------------------
        self.track_canvas = TrackCanvas(
            self,
            lithology_manager=self.project.lithology_manager,
            lithology_getter=self.get_current_lithology,
            formation_manager=self.project.formation_manager,
            log_curves=self.project.log_curves,
            depth_model=self.project.depth_model,
        )
        self.setCentralWidget(self.track_canvas)

        # Track content changes
        self.track_canvas.contentChanged.connect(self._on_project_modified)

        # --------------------------------------------------
        # UI components
        # IMPORTANT:
        # Build docks before menus so dock toggle actions
        # exist when the View menu is created.
        # --------------------------------------------------
        self.dock_builder.build_all()
        self._create_menu_bar()
        self._setup_autosave()

        # Status bar
        self.statusBar().showMessage(
            f"Selected lithology: {self.current_lithology}"
        )

    # ==================================================
    # MENU BAR
    # ==================================================

    def _create_menu_bar(self):
        self.menu_builder.build()

    # ==================================================
    # CURRENT LITHOLOGY
    # ==================================================

    def get_current_lithology(self):
        return self.current_lithology

    def set_current_lithology(self, lithology: str):
        self.current_lithology = lithology
        self.statusBar().showMessage(
            f"Selected lithology: {lithology}"
        )

    # ==================================================
    # FORMATION / WELL REFERENCE CHANGE HANDLERS
    # ==================================================

    def _on_formation_manager_changed(self):
        self.track_canvas.redraw()
        self._on_project_modified()

    def _on_well_reference_changed(self):
        """
        Project reference values changed.
        For now this redraws the canvas and marks the project dirty.
        """
        self.track_canvas.redraw()
        self._on_project_modified()

    # ==================================================
    # AUTOSAVE
    # ==================================================

    def _setup_autosave(self):
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave_project)
        self.autosave_timer.start(self.autosave_interval_ms)

    def _autosave_project(self):
        self.file_actions.autosave_project()

    def _on_project_modified(self):
        self._is_dirty = True

    # ==================================================
    # MINIMUM THICKNESS
    # ==================================================

    def set_minimum_interval_thickness(self):
        self.editing_controller.set_minimum_interval_thickness()

    # ==================================================
    # MERGE TOOLS
    # ==================================================

    def merge_all_adjacent_intervals(self):
        self.editing_controller.merge_all_adjacent_intervals()

    # ==================================================
    # IMPORT
    # ==================================================

    def import_lithology_from_excel(self):
        self.import_controller.import_lithology_from_excel()

    def import_reference_curves(self):
        self.reference_curve_import_controller.import_reference_curves()

    def import_formation_tops_from_excel(self):
        dialog = FormationTopsImportDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            print("TOPS IMPORT: dialog cancelled")
            return

        imported_rows = dialog.get_import_rows()
        print(f"TOPS IMPORT: rows returned from dialog = {len(imported_rows)}")

        for row in imported_rows[:10]:
            print(
                f"  row -> name={row.name!r}, depth={row.depth}, import_as={row.import_as!r}"
            )

        if not imported_rows:
            self.statusBar().showMessage("No rows selected for import", 5000)
            return

        fm = self.project.formation_manager
        print(f"TOPS IMPORT: formation manager type = {type(fm)}")
        print(f"TOPS IMPORT: has add_imported_top = {hasattr(fm, 'add_imported_top')}")
        print(f"TOPS IMPORT: has add_group = {hasattr(fm, 'add_group')}")
        print(f"TOPS IMPORT: has add_unit = {hasattr(fm, 'add_unit')}")

        added = 0

        for row in imported_rows:
            if hasattr(fm, "add_imported_top"):
                fm.add_imported_top(
                    name=row.name,
                    top_tvdrkb=row.depth,
                    kind=row.import_as,
                )
                added += 1

            elif row.import_as == "group" and hasattr(fm, "add_group"):
                fm.add_group(row.name, row.depth)
                added += 1

            elif row.import_as == "formation" and hasattr(fm, "add_unit"):
                fm.add_unit(row.name, row.depth)
                added += 1

        print(f"TOPS IMPORT: added counter = {added}")
        print(f"TOPS IMPORT: manager units count = {len(getattr(fm, 'units', []))}")
        print(f"TOPS IMPORT: manager groups count = {len(getattr(fm, 'groups', []))}")

        if added == 0:
            self.statusBar().showMessage("No tops were imported", 5000)
            return

        # Refresh UI
        if self.formation_manager_widget is not None:
            if hasattr(self.formation_manager_widget, "refresh"):
                self.formation_manager_widget.refresh()
            elif hasattr(self.formation_manager_widget, "refresh_tables"):
                self.formation_manager_widget.refresh_tables()

        self.track_canvas.redraw()
        self._on_project_modified()

        self.statusBar().showMessage(f"Imported {added} tops", 5000)

    # ==================================================
    # STATISTICS
    # ==================================================

    def show_interval_statistics(self):
        self.statistics_controller.show_interval_statistics()

    # ==================================================
    # PROJECT REBIND / REFRESH
    # ==================================================

    def _rebind_project_to_ui(self):
        """
        Rebind current project data to the canvas and refresh
        any widgets that hold old manager references.
        """
        self.track_canvas.lithology_manager = self.project.lithology_manager
        self.track_canvas.formation_manager = self.project.formation_manager
        self.track_canvas.log_curves = self.project.log_curves
        self.track_canvas.depth_model = self.project.depth_model

        self.dock_builder.rebuild_formation_manager_widget()
        self.dock_builder.rebuild_well_reference_widget()
        self.track_canvas.redraw()

    # ==================================================
    # FILE ACTIONS
    # ==================================================

    def new_project(self):
        self.file_actions.new_project()

    def save_project(self):
        self.file_actions.save_project()

    def load_project(self):
        self.file_actions.load_project()

    def export_predict(self):
        self.file_actions.export_predict()

    # ==================================================
    # UNSAVED CHANGES
    # ==================================================

    def _confirm_discard_unsaved_changes(self):
        return self.file_actions.confirm_discard_unsaved_changes()

    def closeEvent(self, event):
        self.file_actions.handle_close_event(event)


# ==================================================
# APPLICATION ENTRY POINT
# ==================================================

def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()