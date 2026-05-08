from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget,
    QFormLayout,
    QVBoxLayout,
    QDoubleSpinBox,
    QComboBox,
    QLabel,
    QPushButton,
    QGroupBox,
)

from core.core_well_reference import DISPLAY_DEPTH_MODES


class WellReferenceWidget(QWidget):
    """
    UI widget for editing the current project's vertical reference settings.
    """

    referenceChanged = Signal()

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project

        self._build_ui()
        self._load_from_project()
        self._connect_signals()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)

        group = QGroupBox("Current Project Well Reference")
        form = QFormLayout(group)

        self.kb_spin = self._make_depth_spinbox()
        self.air_gap_spin = self._make_depth_spinbox()
        self.water_depth_spin = self._make_depth_spinbox()
        self.datum_shift_spin = self._make_depth_spinbox()

        self.display_mode_combo = QComboBox()
        self.display_mode_combo.addItems(DISPLAY_DEPTH_MODES)

        form.addRow("KB elevation (m):", self.kb_spin)
        form.addRow("Air gap (m):", self.air_gap_spin)
        form.addRow("Water depth (m):", self.water_depth_spin)
        form.addRow("Datum shift (m):", self.datum_shift_spin)
        form.addRow("Display depth mode:", self.display_mode_combo)

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)

        self.reset_button = QPushButton("Reset Reference Values")

        main_layout.addWidget(group)
        main_layout.addWidget(self.summary_label)
        main_layout.addWidget(self.reset_button)
        main_layout.addStretch()

    def _make_depth_spinbox(self) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(2)
        spin.setRange(-100000.0, 100000.0)
        spin.setSingleStep(1.0)
        return spin

    def _connect_signals(self):
        self.kb_spin.valueChanged.connect(self._on_value_changed)
        self.air_gap_spin.valueChanged.connect(self._on_value_changed)
        self.water_depth_spin.valueChanged.connect(self._on_value_changed)
        self.datum_shift_spin.valueChanged.connect(self._on_value_changed)
        self.display_mode_combo.currentTextChanged.connect(self._on_value_changed)
        self.reset_button.clicked.connect(self._reset_values)

    def _load_from_project(self):
        ref = self.project.current_well_reference

        self.kb_spin.setValue(ref.kb_elevation_m)
        self.air_gap_spin.setValue(ref.air_gap_m)
        self.water_depth_spin.setValue(ref.water_depth_m)
        self.datum_shift_spin.setValue(ref.datum_shift_m)

        index = self.display_mode_combo.findText(self.project.display_depth_mode)
        if index >= 0:
            self.display_mode_combo.setCurrentIndex(index)

        self._update_summary()

    def _on_value_changed(self):
        ref = self.project.current_well_reference

        ref.kb_elevation_m = self.kb_spin.value()
        ref.air_gap_m = self.air_gap_spin.value()
        ref.water_depth_m = self.water_depth_spin.value()
        ref.datum_shift_m = self.datum_shift_spin.value()

        self.project.display_depth_mode = self.display_mode_combo.currentText()

        self._update_summary()
        self.referenceChanged.emit()

    def _reset_values(self):
        self.kb_spin.setValue(0.0)
        self.air_gap_spin.setValue(0.0)
        self.water_depth_spin.setValue(0.0)
        self.datum_shift_spin.setValue(0.0)
        self.display_mode_combo.setCurrentText("TVDRKB")

    def _update_summary(self):
        ref = self.project.current_well_reference
        mode = self.project.display_depth_mode

        seabed_tvdss = ref.seabed_tvdss()
        offset = ref.reference_offset(mode)

        self.summary_label.setText(
            f"Seabed TVDSS: {seabed_tvdss:.2f} m\n"
            f"Current display mode offset ({mode}): {offset:.2f} m"
        )