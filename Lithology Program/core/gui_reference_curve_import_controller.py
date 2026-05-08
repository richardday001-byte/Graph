# core/gui_reference_curve_import_controller.py

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QMessageBox,
    QDoubleSpinBox,
    QVBoxLayout,
)

from core.io_import_reference_curves import ReferenceCurveImporter


class ReferenceCurveImportOptionsDialog(QDialog):
    """
    Small dialog for imported reference well alignment values.
    """

    def __init__(self, parent=None, project=None):
        super().__init__(parent)

        self.setWindowTitle("Reference Curve Import Options")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)

        info_label = QLabel(
            "Enter the imported well reference values used to align "
            "the imported curves to the current project well."
        )
        info_label.setWordWrap(True)
        layout.addWidget(info_label)

        form = QFormLayout()

        self.air_gap_spin = QDoubleSpinBox()
        self.air_gap_spin.setRange(-10000.0, 10000.0)
        self.air_gap_spin.setDecimals(3)
        self.air_gap_spin.setSingleStep(0.5)
        self.air_gap_spin.setSuffix(" m")

        self.kb_elevation_spin = QDoubleSpinBox()
        self.kb_elevation_spin.setRange(-10000.0, 10000.0)
        self.kb_elevation_spin.setDecimals(3)
        self.kb_elevation_spin.setSingleStep(0.5)
        self.kb_elevation_spin.setSuffix(" m")

        self.water_depth_spin = QDoubleSpinBox()
        self.water_depth_spin.setRange(-10000.0, 10000.0)
        self.water_depth_spin.setDecimals(3)
        self.water_depth_spin.setSingleStep(0.5)
        self.water_depth_spin.setSuffix(" m")

        self.datum_shift_spin = QDoubleSpinBox()
        self.datum_shift_spin.setRange(-10000.0, 10000.0)
        self.datum_shift_spin.setDecimals(3)
        self.datum_shift_spin.setSingleStep(0.5)
        self.datum_shift_spin.setSuffix(" m")

        if project is not None:
            imported_ref = getattr(project, "offset_well_reference", None)
            if imported_ref is not None:
                self.air_gap_spin.setValue(
                    float(getattr(imported_ref, "air_gap_m", 0.0))
                )
                self.kb_elevation_spin.setValue(
                    float(getattr(imported_ref, "kb_elevation_m", 0.0))
                )
                self.water_depth_spin.setValue(
                    float(getattr(imported_ref, "water_depth_m", 0.0))
                )
                self.datum_shift_spin.setValue(
                    float(getattr(imported_ref, "datum_shift_m", 0.0))
                )

        form.addRow("Imported air gap:", self.air_gap_spin)
        form.addRow("Imported KB elevation:", self.kb_elevation_spin)
        form.addRow("Imported water depth:", self.water_depth_spin)
        form.addRow("Imported datum shift:", self.datum_shift_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_values(self):
        return {
            "air_gap_m": float(self.air_gap_spin.value()),
            "kb_elevation_m": float(self.kb_elevation_spin.value()),
            "water_depth_m": float(self.water_depth_spin.value()),
            "datum_shift_m": float(self.datum_shift_spin.value()),
        }


class ReferenceCurveImportController:
    """
    Handles GUI flow for importing reference curves.

    Supports:
        - Excel (.xlsx, .xlsm)
        - LAS (.las)

    Responsibilities:
    - open file dialog
    - collect imported well reference values
    - import GR / NEU / DEN curves
    - append to project
    - refresh canvas
    - mark project dirty
    - show success / error messages
    """

    def __init__(self, main_window):
        self.main_window = main_window
        self.importer = ReferenceCurveImporter()

    def import_reference_curves(self):
        """
        Open file chooser and import reference curves.
        """
        filepath, _ = QFileDialog.getOpenFileName(
            self.main_window,
            "Import Reference Curves",
            "",
            "Log Files (*.xlsx *.xlsm *.las);;All Files (*)",
        )

        if not filepath:
            return

        options_dialog = ReferenceCurveImportOptionsDialog(
            parent=self.main_window,
            project=self.main_window.project,
        )

        if options_dialog.exec() != QDialog.Accepted:
            return

        imported_values = options_dialog.get_values()

        try:
            curves = self.importer.import_file(filepath)

            if not curves:
                QMessageBox.information(
                    self.main_window,
                    "No Curves Imported",
                    "No usable GR, NEU, or DEN curves were found.",
                )
                return

            # Update imported well reference for alignment
            self.main_window.project.set_offset_well_reference(
                kb_elevation_m=imported_values["kb_elevation_m"],
                air_gap_m=imported_values["air_gap_m"],
                water_depth_m=imported_values["water_depth_m"],
                datum_shift_m=imported_values["datum_shift_m"],
            )

            # Add to project
            self.main_window.project.add_logs(curves)

            # Update canvas reference
            self.main_window.track_canvas.log_curves = (
                self.main_window.project.log_curves
            )

            # Redraw
            self.main_window.track_canvas.redraw()

            # Mark project dirty
            self.main_window._on_project_modified()

            curve_names = ", ".join(
                curve.curve_type for curve in curves
            )

            QMessageBox.information(
                self.main_window,
                "Reference Curves Imported",
                (
                    f"Imported {len(curves)} curve(s): {curve_names}\n"
                    f"Imported air gap: {imported_values['air_gap_m']:.3f} m"
                ),
            )

        except Exception as exc:
            QMessageBox.critical(
                self.main_window,
                "Import Failed",
                f"Could not import reference curves.\n\n{str(exc)}",
            )