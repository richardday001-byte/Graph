import os

from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.core_project import Project


class ProjectFileActions:
    """
    Handles project file workflow for the main window:
    - new project
    - save project
    - load project
    - export Predict
    - unsaved changes confirmation
    - close handling
    - autosave helpers
    """

    def __init__(self, main_window):
        self.main_window = main_window

    def autosave_path(self):
        if self.main_window.current_project_path:
            root, ext = os.path.splitext(self.main_window.current_project_path)
            ext = ext or ".json"
            return f"{root}.autosave{ext}"

        return os.path.abspath("untitled_project.autosave.json")

    def autosave_project(self):
        if not self.main_window._is_dirty:
            return

        try:
            autosave_path = self.autosave_path()
            self.main_window.project.save(autosave_path)
            self.main_window.statusBar().showMessage(
                f"Autosaved: {os.path.basename(autosave_path)}",
                3000,
            )
        except Exception as exc:
            self.main_window.statusBar().showMessage(
                f"Autosave failed: {exc}",
                5000,
            )

    def new_project(self):
        if not self.confirm_discard_unsaved_changes():
            return

        confirm = QMessageBox.question(
            self.main_window,
            "New Project",
            "Discard current project and start a new one?",
            QMessageBox.Yes | QMessageBox.No,
        )

        if confirm == QMessageBox.Yes:
            self.main_window.project = Project()
            self.main_window.current_project_path = None
            self.main_window._is_dirty = False
            self.main_window._rebind_project_to_ui()
            self.main_window.track_canvas.clear()

    def save_project(self):
        filename, _ = QFileDialog.getSaveFileName(
            self.main_window,
            "Save Project",
            "",
            "Lithology Project (*.json)",
        )

        if filename:
            self.main_window.project.save(filename)
            self.main_window.current_project_path = filename
            self.main_window._is_dirty = False
            self.main_window.statusBar().showMessage(
                f"Project saved: {os.path.basename(filename)}",
                3000,
            )

    def load_project(self):
        if not self.confirm_discard_unsaved_changes():
            return

        filename, _ = QFileDialog.getOpenFileName(
            self.main_window,
            "Load Project",
            "",
            "Lithology Project (*.json)",
        )

        if filename:
            self.main_window.project.load(filename)
            self.main_window.current_project_path = filename
            self.main_window._is_dirty = False
            self.main_window._rebind_project_to_ui()
            self.main_window.statusBar().showMessage(
                f"Project loaded: {os.path.basename(filename)}",
                3000,
            )

    def export_predict(self):
        filename, _ = QFileDialog.getSaveFileName(
            self.main_window,
            "Export Predict Excel",
            "",
            "Excel Files (*.xlsx)",
        )

        if not filename:
            return

        groups, units, lith = self.main_window.project.get_predict_export_data()

        lith_types = [
            "NPD Claystone",
            "NPD Marl",
            "NPD Limestone",
            "NPD Sandstone",
            "NPD Siltstone",
            "NPD Tuff",
            "NPD Tuffaceous Claystone",
        ]

        self.main_window.exporter.export(
            groups,
            units,
            lith,
            lith_types,
            filename,
        )

        QMessageBox.information(
            self.main_window,
            "Export Complete",
            "Predict Excel file exported successfully.",
        )

    def confirm_discard_unsaved_changes(self):
        if not self.main_window._is_dirty:
            return True

        result = QMessageBox.question(
            self.main_window,
            "Unsaved Changes",
            "You have unsaved changes. Continue without saving?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )

        return result == QMessageBox.Yes

    def handle_close_event(self, event):
        if not self.main_window._is_dirty:
            event.accept()
            return

        message_box = QMessageBox(self.main_window)
        message_box.setWindowTitle("Unsaved Changes")
        message_box.setText("You have unsaved changes.")
        message_box.setInformativeText("Do you want to save before closing?")
        save_button = message_box.addButton("Save", QMessageBox.AcceptRole)
        discard_button = message_box.addButton("Discard", QMessageBox.DestructiveRole)
        cancel_button = message_box.addButton("Cancel", QMessageBox.RejectRole)
        message_box.setDefaultButton(save_button)
        message_box.exec()

        clicked = message_box.clickedButton()

        if clicked == save_button:
            previous_path = self.main_window.current_project_path
            self.save_project()

            if (
                self.main_window._is_dirty
                and self.main_window.current_project_path == previous_path
            ):
                event.ignore()
                return

            event.accept()
            return

        if clicked == discard_button:
            event.accept()
            return

        event.ignore()