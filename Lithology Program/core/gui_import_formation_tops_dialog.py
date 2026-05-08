# core/gui_import_formation_tops_dialog.py

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QSplitter,
)

from core.io_formation_tops_importer import (
    ImportedTopRow,
    find_header_row,
    list_sheet_names,
    parse_tops_from_excel,
)


IMPORT_LABELS = {
    "formation": "Formation",
    "group": "Group",
    "skip": "Skip",
}

IMPORT_VALUES = ["formation", "group", "skip"]


class FormationTopsImportDialog(QDialog):
    """
    Excel tops import dialog with:
    - file picker
    - sheet picker
    - raw sheet preview
    - click-to-map columns
    - column mapping controls
    - tops-only option
    - parsed import preview
    - per-row import classification
    """

    NAME_COL_COLOR = QColor(220, 235, 255)   # light blue
    TYPE_COL_COLOR = QColor(255, 245, 210)   # light yellow
    DEPTH_COL_COLOR = QColor(220, 245, 220)  # light green
    HEADER_ROW_COLOR = QColor(235, 235, 235) # light gray

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowTitle("Import Formation Tops from Excel")
        self.resize(1200, 800)

        self.filepath = ""
        self.preview_rows: list[ImportedTopRow] = []

        self._build_ui()

    # --------------------------------------------------
    # UI
    # --------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # --------------------------------------------------
        # File row
        # --------------------------------------------------
        file_row = QHBoxLayout()

        self.file_label = QLabel("No file selected")
        self.file_label.setWordWrap(True)

        browse_btn = QPushButton("Browse Excel...")
        browse_btn.clicked.connect(self._browse_file)

        file_row.addWidget(self.file_label, 1)
        file_row.addWidget(browse_btn)

        layout.addLayout(file_row)

        # --------------------------------------------------
        # Mapping form
        # --------------------------------------------------
        form = QFormLayout()

        self.sheet_combo = QComboBox()
        self.sheet_combo.currentIndexChanged.connect(self._on_sheet_changed)

        self.name_col_spin = QSpinBox()
        self.name_col_spin.setMinimum(1)
        self.name_col_spin.setMaximum(999)
        self.name_col_spin.valueChanged.connect(self._on_mapping_changed)

        self.type_col_spin = QSpinBox()
        self.type_col_spin.setMinimum(0)
        self.type_col_spin.setMaximum(999)
        self.type_col_spin.setSpecialValueText("None")
        self.type_col_spin.valueChanged.connect(self._on_mapping_changed)

        self.depth_col_spin = QSpinBox()
        self.depth_col_spin.setMinimum(1)
        self.depth_col_spin.setMaximum(999)
        self.depth_col_spin.valueChanged.connect(self._on_mapping_changed)

        self.start_row_spin = QSpinBox()
        self.start_row_spin.setMinimum(1)
        self.start_row_spin.setMaximum(999999)
        self.start_row_spin.valueChanged.connect(self._auto_preview_if_ready)

        self.tops_only_checkbox = QCheckBox(
            "Import only tops (skip rows containing 'Base')"
        )
        self.tops_only_checkbox.setChecked(True)
        self.tops_only_checkbox.toggled.connect(self._auto_preview_if_ready)

        form.addRow("Sheet", self.sheet_combo)
        form.addRow("Name column", self.name_col_spin)
        form.addRow("Type column", self.type_col_spin)
        form.addRow("Depth column", self.depth_col_spin)
        form.addRow("Start row", self.start_row_spin)
        form.addRow("", self.tops_only_checkbox)

        layout.addLayout(form)

        # --------------------------------------------------
        # Buttons
        # --------------------------------------------------
        top_buttons_row = QHBoxLayout()

        preview_btn = QPushButton("Preview Import")
        preview_btn.clicked.connect(self._preview_import)

        set_formation_btn = QPushButton("Set selected → Formation")
        set_formation_btn.clicked.connect(
            lambda: self._set_selected_import_as("formation")
        )

        set_group_btn = QPushButton("Set selected → Group")
        set_group_btn.clicked.connect(
            lambda: self._set_selected_import_as("group")
        )

        set_skip_btn = QPushButton("Set selected → Skip")
        set_skip_btn.clicked.connect(
            lambda: self._set_selected_import_as("skip")
        )

        top_buttons_row.addWidget(preview_btn)
        top_buttons_row.addStretch()
        top_buttons_row.addWidget(set_formation_btn)
        top_buttons_row.addWidget(set_group_btn)
        top_buttons_row.addWidget(set_skip_btn)

        layout.addLayout(top_buttons_row)

        # --------------------------------------------------
        # Split view
        # --------------------------------------------------
        splitter = QSplitter(Qt.Vertical)

        # Raw sheet preview
        raw_widget = QWidget()
        raw_layout = QVBoxLayout(raw_widget)
        raw_layout.setContentsMargins(0, 0, 0, 0)

        raw_label = QLabel("Raw Sheet Preview")
        raw_layout.addWidget(raw_label)

        self.raw_table = QTableWidget()
        self.raw_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.raw_table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.raw_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.raw_table.setAlternatingRowColors(True)
        self.raw_table.verticalHeader().setVisible(True)
        self.raw_table.horizontalHeader().sectionClicked.connect(
            self._on_raw_header_clicked
        )
        raw_layout.addWidget(self.raw_table)

        splitter.addWidget(raw_widget)

        # Parsed import preview
        import_widget = QWidget()
        import_layout = QVBoxLayout(import_widget)
        import_layout.setContentsMargins(0, 0, 0, 0)

        import_label = QLabel("Parsed Import Preview")
        import_layout.addWidget(import_label)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels([
            "Import As",
            "Name",
            "Source Type",
            "Depth",
            "Include?",
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)

        import_layout.addWidget(self.table)

        splitter.addWidget(import_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        layout.addWidget(splitter, 1)

        # --------------------------------------------------
        # Bottom buttons
        # --------------------------------------------------
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self._validate_before_accept)
        buttons.rejected.connect(self.reject)

        layout.addWidget(buttons)

    # --------------------------------------------------
    # File / sheet handling
    # --------------------------------------------------

    def _browse_file(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "Select Formation Tops Excel File",
            "",
            "Excel Files (*.xlsx *.xlsm *.xltx *.xltm)",
        )
        if not filepath:
            return

        self.filepath = filepath
        self.file_label.setText(os.path.basename(filepath))

        self.sheet_combo.blockSignals(True)
        self.sheet_combo.clear()
        self.sheet_combo.addItems(list_sheet_names(filepath))
        self.sheet_combo.blockSignals(False)

        self._on_sheet_changed()

    def _on_sheet_changed(self):
        if not self.filepath or not self.sheet_combo.currentText():
            return

        self._auto_detect_headers()
        self._load_sheet_preview()
        self._preview_import()

    def _on_mapping_changed(self):
        self._highlight_raw_preview_columns()
        self._auto_preview_if_ready()

    def _auto_detect_headers(self):
        if not self.filepath or not self.sheet_combo.currentText():
            return

        from openpyxl import load_workbook

        wb = load_workbook(self.filepath, data_only=True, read_only=True)
        ws = wb[self.sheet_combo.currentText()]

        header_row, mapping = find_header_row(ws)
        if header_row and mapping:
            self.name_col_spin.blockSignals(True)
            self.type_col_spin.blockSignals(True)
            self.depth_col_spin.blockSignals(True)
            self.start_row_spin.blockSignals(True)

            self.name_col_spin.setValue(mapping["name"])
            self.type_col_spin.setValue(mapping["type"] or 0)
            self.depth_col_spin.setValue(mapping["depth"])
            self.start_row_spin.setValue(header_row + 1)

            self.name_col_spin.blockSignals(False)
            self.type_col_spin.blockSignals(False)
            self.depth_col_spin.blockSignals(False)
            self.start_row_spin.blockSignals(False)
        else:
            self.name_col_spin.blockSignals(True)
            self.type_col_spin.blockSignals(True)
            self.depth_col_spin.blockSignals(True)
            self.start_row_spin.blockSignals(True)

            self.name_col_spin.setValue(1)
            self.type_col_spin.setValue(2)
            self.depth_col_spin.setValue(3)
            self.start_row_spin.setValue(2)

            self.name_col_spin.blockSignals(False)
            self.type_col_spin.blockSignals(False)
            self.depth_col_spin.blockSignals(False)
            self.start_row_spin.blockSignals(False)

    def _load_sheet_preview(self):
        """
        Load a raw preview of the selected sheet so the user can
        visually inspect the real columns before importing.
        """
        if not self.filepath or not self.sheet_combo.currentText():
            return

        try:
            from openpyxl import load_workbook

            wb = load_workbook(
                self.filepath,
                data_only=True,
                read_only=True,
            )
            ws = wb[self.sheet_combo.currentText()]

            max_preview_rows = 100
            max_preview_cols = min(ws.max_column, 30) if ws.max_column else 20

            rows = list(
                ws.iter_rows(
                    min_row=1,
                    max_row=max_preview_rows,
                    max_col=max_preview_cols,
                    values_only=True,
                )
            )

            if not rows:
                self.raw_table.setRowCount(0)
                self.raw_table.setColumnCount(0)
                return

            column_count = max(len(r) for r in rows) if rows else 0

            self.raw_table.clear()
            self.raw_table.setRowCount(len(rows))
            self.raw_table.setColumnCount(column_count)
            self.raw_table.setHorizontalHeaderLabels(
                [f"Col {i + 1}" for i in range(column_count)]
            )

            for r, row_data in enumerate(rows):
                for c in range(column_count):
                    value = row_data[c] if c < len(row_data) else ""
                    text = "" if value is None else str(value)

                    item = QTableWidgetItem(text)
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    self.raw_table.setItem(r, c, item)

            raw_header = self.raw_table.horizontalHeader()
            for c in range(column_count):
                raw_header.setSectionResizeMode(c, QHeaderView.ResizeToContents)

            self.raw_table.resizeRowsToContents()
            self._highlight_raw_preview_columns()

        except Exception as e:
            QMessageBox.warning(
                self,
                "Sheet preview failed",
                str(e),
            )

    def _highlight_raw_preview_columns(self):
        """
        Highlight mapped columns in the raw preview so the user can
        instantly see which columns are being used.
        """
        if self.raw_table.columnCount() == 0 or self.raw_table.rowCount() == 0:
            return

        name_col = self.name_col_spin.value() - 1
        type_col = self.type_col_spin.value() - 1 if self.type_col_spin.value() > 0 else -1
        depth_col = self.depth_col_spin.value() - 1

        for row in range(self.raw_table.rowCount()):
            for col in range(self.raw_table.columnCount()):
                item = self.raw_table.item(row, col)
                if item is None:
                    continue

                color = None

                if col == name_col:
                    color = self.NAME_COL_COLOR
                elif col == type_col:
                    color = self.TYPE_COL_COLOR
                elif col == depth_col:
                    color = self.DEPTH_COL_COLOR

                if row == 0:
                    if color is None:
                        color = self.HEADER_ROW_COLOR

                if color is None:
                    item.setBackground(Qt.white)
                else:
                    item.setBackground(color)

        # Also label mapped columns in the header text
        labels = []
        for c in range(self.raw_table.columnCount()):
            label = f"Col {c + 1}"
            tags = []

            if c == name_col:
                tags.append("Name")
            if c == type_col:
                tags.append("Type")
            if c == depth_col:
                tags.append("Depth")

            if tags:
                label += " [" + ", ".join(tags) + "]"

            labels.append(label)

        self.raw_table.setHorizontalHeaderLabels(labels)

    def _on_raw_header_clicked(self, section_index: int):
        """
        Click a raw preview column header to assign that column
        to Name / Type / Depth mapping.
        """
        col_num = section_index + 1

        choice, ok = QInputDialog.getItem(
            self,
            "Assign Column",
            f"Assign Column {col_num} as:",
            ["Name", "Type", "Depth"],
            0,
            False,
        )
        if not ok or not choice:
            return

        if choice == "Name":
            self.name_col_spin.setValue(col_num)
        elif choice == "Type":
            self.type_col_spin.setValue(col_num)
        elif choice == "Depth":
            self.depth_col_spin.setValue(col_num)

        self._highlight_raw_preview_columns()
        self._preview_import()

    def _auto_preview_if_ready(self):
        if not self.filepath or not self.sheet_combo.currentText():
            return
        self._preview_import()

    # --------------------------------------------------
    # Parsed import preview
    # --------------------------------------------------

    def _preview_import(self):
        if not self.filepath:
            return

        try:
            self.preview_rows = parse_tops_from_excel(
                filepath=self.filepath,
                sheet_name=self.sheet_combo.currentText(),
                name_col=self.name_col_spin.value(),
                type_col=self.type_col_spin.value() or None,
                depth_col=self.depth_col_spin.value(),
                start_row=self.start_row_spin.value(),
                tops_only=self.tops_only_checkbox.isChecked(),
            )
        except Exception as e:
            self.preview_rows = []
            self.table.setRowCount(0)
            QMessageBox.critical(
                self,
                "Import preview failed",
                str(e),
            )
            return

        self._populate_import_table()

    def _populate_import_table(self):
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.preview_rows))

        for row_idx, row in enumerate(self.preview_rows):
            combo = QComboBox()
            for value in IMPORT_VALUES:
                combo.addItem(IMPORT_LABELS[value], userData=value)
            combo.setCurrentIndex(IMPORT_VALUES.index(row.import_as))
            combo.currentIndexChanged.connect(
                lambda _=None, r=row_idx: self._update_include_cell(r)
            )
            self.table.setCellWidget(row_idx, 0, combo)

            item_name = QTableWidgetItem(row.name)
            item_name.setFlags(item_name.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row_idx, 1, item_name)

            item_type = QTableWidgetItem(row.source_type)
            item_type.setFlags(item_type.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row_idx, 2, item_type)

            item_depth = QTableWidgetItem(f"{row.depth:.2f}")
            item_depth.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            item_depth.setFlags(item_depth.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row_idx, 3, item_depth)

            item_include = QTableWidgetItem("")
            item_include.setFlags(item_include.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row_idx, 4, item_include)
            self._update_include_cell(row_idx)

        self.table.resizeRowsToContents()

    def _update_include_cell(self, row_idx: int):
        combo = self.table.cellWidget(row_idx, 0)
        include_item = self.table.item(row_idx, 4)

        if combo is None or include_item is None:
            return

        import_as = combo.currentData()
        include_item.setText("Yes" if import_as != "skip" else "No")

    def _set_selected_import_as(self, value: str):
        selection_model = self.table.selectionModel()
        if selection_model is None:
            return

        selected_rows = sorted(
            {index.row() for index in selection_model.selectedRows()}
        )
        if not selected_rows:
            return

        for row_idx in selected_rows:
            combo = self.table.cellWidget(row_idx, 0)
            if combo is None:
                continue
            combo.setCurrentIndex(IMPORT_VALUES.index(value))
            self._update_include_cell(row_idx)

    # --------------------------------------------------
    # Accept / return rows
    # --------------------------------------------------

    def _validate_before_accept(self):
        if self.table.rowCount() == 0:
            QMessageBox.warning(
                self,
                "No preview",
                "No importable rows were found. Check sheet and column mapping.",
            )
            return

        accepted_count = len(self.get_import_rows())
        if accepted_count == 0:
            QMessageBox.warning(
                self,
                "Nothing selected",
                "No rows are marked for import.",
            )
            return

        self.accept()

    def get_import_rows(self) -> list[ImportedTopRow]:
        results = []

        for row_idx, base_row in enumerate(self.preview_rows):
            combo = self.table.cellWidget(row_idx, 0)
            if combo is None:
                continue

            import_as = combo.currentData()
            if import_as == "skip":
                continue

            results.append(
                ImportedTopRow(
                    name=base_row.name,
                    source_type=base_row.source_type,
                    depth=base_row.depth,
                    import_as=import_as,
                )
            )

        return results