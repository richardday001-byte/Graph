from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
)
from PySide6.QtCore import Qt


class FormationManagerWidget(QWidget):
    """
    UI for editing formation units and groups.
    Fully synced with FormationManager.
    """

    def __init__(self, formation_manager, on_changed_callback):
        super().__init__()

        self.formation_manager = formation_manager
        self.on_changed = on_changed_callback

        self._build_ui()
        self.refresh_tables()

    # --------------------------------------------------
    # UI
    # --------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)

        self.tabs = QTabWidget()

        # Units
        self.units_table = self._create_table()
        self.units_table.cellChanged.connect(self._units_cell_changed)
        self.tabs.addTab(
            self._wrap_with_controls(
                self.units_table,
                self.add_unit,
                self.remove_unit,
            ),
            "Formation Units",
        )

        # Groups
        self.groups_table = self._create_table()
        self.groups_table.cellChanged.connect(self._groups_cell_changed)
        self.tabs.addTab(
            self._wrap_with_controls(
                self.groups_table,
                self.add_group,
                self.remove_group,
            ),
            "Formation Groups",
        )

        layout.addWidget(self.tabs)

    def _create_table(self):
        table = QTableWidget(0, 2)
        table.setMinimumHeight(150)
        table.setSizeAdjustPolicy(QTableWidget.AdjustToContents)
        table.setHorizontalHeaderLabels(["Name", "Top TVDRKB"])
        table.horizontalHeader().setStretchLastSection(True)
        table.setEditTriggers(
            QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed
        )
        return table

    def _wrap_with_controls(self, table, add_fn, remove_fn):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(table)

        buttons = QHBoxLayout()
        btn_add = QPushButton("Add")
        btn_remove = QPushButton("Remove")

        btn_add.clicked.connect(add_fn)
        btn_remove.clicked.connect(remove_fn)

        buttons.addWidget(btn_add)
        buttons.addWidget(btn_remove)
        buttons.addStretch()

        layout.addLayout(buttons)
        return widget

    # --------------------------------------------------
    # Add / Remove
    # --------------------------------------------------

    def add_unit(self):
        self.formation_manager.add_unit("New Unit", 0.0)
        self.refresh_tables()
        self.on_changed()

    def remove_unit(self):
        row = self.units_table.currentRow()
        if row < 0:
            return
        self.units_table.removeRow(row)
        self._sync_units_from_table()
        self.on_changed()

    def add_group(self):
        self.formation_manager.add_group("New Group", 0.0)
        self.refresh_tables()
        self.on_changed()

    def remove_group(self):
        row = self.groups_table.currentRow()
        if row < 0:
            return
        self.groups_table.removeRow(row)
        self._sync_groups_from_table()
        self.on_changed()

    # --------------------------------------------------
    # Cell editing → backend sync
    # --------------------------------------------------

    def _units_cell_changed(self, row, column):
        self._sync_units_from_table()
        self.on_changed()

    def _groups_cell_changed(self, row, column):
        self._sync_groups_from_table()
        self.on_changed()

    def _sync_units_from_table(self):
        units = []

        for row in range(self.units_table.rowCount()):
            name_item = self.units_table.item(row, 0)
            depth_item = self.units_table.item(row, 1)

            if name_item is None or depth_item is None:
                continue

            name = name_item.text().strip()
            depth_text = depth_item.text().strip()

            if not name:
                continue

            try:
                depth = float(depth_text)
            except ValueError:
                continue

            units.append((name, depth))

        self.formation_manager.units.clear()
        for name, depth in units:
            self.formation_manager.add_unit(name, depth)

    def _sync_groups_from_table(self):
        groups = []

        for row in range(self.groups_table.rowCount()):
            name_item = self.groups_table.item(row, 0)
            depth_item = self.groups_table.item(row, 1)

            if name_item is None or depth_item is None:
                continue

            name = name_item.text().strip()
            depth_text = depth_item.text().strip()

            if not name:
                continue

            try:
                depth = float(depth_text)
            except ValueError:
                continue

            groups.append((name, depth))

        self.formation_manager.groups.clear()
        for name, depth in groups:
            self.formation_manager.add_group(name, depth)

    # --------------------------------------------------
    # Refresh UI from backend
    # --------------------------------------------------

    def refresh_tables(self):
        self.units_table.blockSignals(True)
        self.groups_table.blockSignals(True)

        self.units_table.setRowCount(0)
        for u in self.formation_manager.units:
            r = self.units_table.rowCount()
            self.units_table.insertRow(r)
            self.units_table.setItem(r, 0, QTableWidgetItem(u.name))
            self.units_table.setItem(r, 1, QTableWidgetItem(str(u.top_tvdrkb)))

        self.groups_table.setRowCount(0)
        for g in self.formation_manager.groups:
            r = self.groups_table.rowCount()
            self.groups_table.insertRow(r)
            self.groups_table.setItem(r, 0, QTableWidgetItem(g.name))
            self.groups_table.setItem(r, 1, QTableWidgetItem(str(g.top_tvdrkb)))

        self.units_table.blockSignals(False)
        self.groups_table.blockSignals(False)