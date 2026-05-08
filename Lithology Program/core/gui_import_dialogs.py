from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)


class ImportOptionsDialog(QDialog):
    """
    Small dialog for Excel lithology import options.
    """

    def __init__(self, parent=None, default_simplify=True, default_min_thickness=5.0):
        super().__init__(parent)

        self.setWindowTitle("Import Options")
        self.setModal(True)
        self.resize(360, 140)

        self.simplify_checkbox = QCheckBox("Simplify Imported Lithology")
        self.simplify_checkbox.setChecked(default_simplify)

        self.min_thickness_spin = QDoubleSpinBox()
        self.min_thickness_spin.setRange(0.0, 10000.0)
        self.min_thickness_spin.setDecimals(2)
        self.min_thickness_spin.setSingleStep(0.5)
        self.min_thickness_spin.setValue(default_min_thickness)
        self.min_thickness_spin.setSuffix(" m")
        self.min_thickness_spin.setEnabled(default_simplify)

        self.simplify_checkbox.toggled.connect(self.min_thickness_spin.setEnabled)

        form_layout = QFormLayout()
        form_layout.addRow(self.simplify_checkbox)
        form_layout.addRow("Minimum thickness (m):", self.min_thickness_spin)

        info_label = QLabel(
            "Thin imported intervals will be merged away during import only."
        )
        info_label.setWordWrap(True)

        button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)

        layout = QVBoxLayout()
        layout.addLayout(form_layout)
        layout.addWidget(info_label)
        layout.addWidget(button_box)
        self.setLayout(layout)

    def get_values(self):
        return (
            self.simplify_checkbox.isChecked(),
            float(self.min_thickness_spin.value()),
        )