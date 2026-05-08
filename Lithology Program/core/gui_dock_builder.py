from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QScrollArea

from core.gui_lithology_palette import LithologyPalette
from core.gui_formation_manager import FormationManagerWidget
from core.gui_depth_controls import DepthControlWidget
from core.gui_well_reference import WellReferenceWidget


class MainWindowDockBuilder:
    """
    Builds and rebuilds dock widgets for the main window.
    """

    def __init__(self, main_window):
        self.main_window = main_window

    # ==================================================
    # PUBLIC BUILD ENTRY
    # ==================================================

    def build_all(self):
        self._create_lithology_palette()
        self._create_formation_manager()
        self._create_depth_controls()
        self._create_well_reference_controls()

        # Stack right-side docks cleanly
        self.main_window.tabifyDockWidget(
            self.main_window.formation_manager_dock,
            self.main_window.depth_controls_dock,
        )
        self.main_window.tabifyDockWidget(
            self.main_window.depth_controls_dock,
            self.main_window.well_reference_dock,
        )
        self.main_window.formation_manager_dock.raise_()

    # ==================================================
    # HELPERS
    # ==================================================

    def _apply_standard_dock_features(self, dock: QDockWidget):
        dock.setFeatures(
            QDockWidget.DockWidgetClosable
            | QDockWidget.DockWidgetMovable
            | QDockWidget.DockWidgetFloatable
        )

    def _make_scroll_container(self, widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(widget)
        return scroll

    # ==================================================
    # LITHOLOGY PALETTE
    # ==================================================

    def _create_lithology_palette(self):
        mw = self.main_window

        mw.lithology_palette_dock = QDockWidget(
            "Lithology Palette",
            mw,
        )
        self._apply_standard_dock_features(mw.lithology_palette_dock)

        palette = LithologyPalette(
            mw.set_current_lithology
        )

        mw.lithology_palette_dock.setWidget(
            self._make_scroll_container(palette)
        )

        mw.lithology_palette_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea
        )

        mw.addDockWidget(
            Qt.LeftDockWidgetArea,
            mw.lithology_palette_dock,
        )

    # ==================================================
    # FORMATION MANAGER
    # ==================================================

    def _create_formation_manager(self):
        mw = self.main_window

        mw.formation_manager_dock = QDockWidget(
            "Formations",
            mw,
        )
        self._apply_standard_dock_features(mw.formation_manager_dock)

        self.rebuild_formation_manager_widget()

        mw.formation_manager_dock.setAllowedAreas(
            Qt.RightDockWidgetArea
        )

        mw.addDockWidget(
            Qt.RightDockWidgetArea,
            mw.formation_manager_dock,
        )

    def rebuild_formation_manager_widget(self):
        mw = self.main_window

        mw.formation_manager_widget = FormationManagerWidget(
            mw.project.formation_manager,
            on_changed_callback=mw._on_formation_manager_changed,
        )

        mw.formation_manager_dock.setWidget(
            self._make_scroll_container(mw.formation_manager_widget)
        )

    # ==================================================
    # DEPTH CONTROLS
    # ==================================================

    def _create_depth_controls(self):
        mw = self.main_window

        mw.depth_controls_dock = QDockWidget(
            "Depth Controls",
            mw,
        )
        self._apply_standard_dock_features(mw.depth_controls_dock)

        mw.depth_control_widget = DepthControlWidget(
            mw.track_canvas
        )

        mw.depth_controls_dock.setWidget(
            self._make_scroll_container(mw.depth_control_widget)
        )

        mw.depth_controls_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea
            | Qt.RightDockWidgetArea
        )

        mw.addDockWidget(
            Qt.RightDockWidgetArea,
            mw.depth_controls_dock,
        )

    # ==================================================
    # WELL REFERENCE
    # ==================================================

    def _create_well_reference_controls(self):
        mw = self.main_window

        mw.well_reference_dock = QDockWidget(
            "Well Reference",
            mw,
        )
        self._apply_standard_dock_features(mw.well_reference_dock)

        self.rebuild_well_reference_widget()

        mw.well_reference_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea
            | Qt.RightDockWidgetArea
        )

        mw.addDockWidget(
            Qt.RightDockWidgetArea,
            mw.well_reference_dock,
        )

    def rebuild_well_reference_widget(self):
        mw = self.main_window

        if mw.well_reference_widget is not None:
            try:
                mw.well_reference_widget.referenceChanged.disconnect(
                    mw._on_well_reference_changed
                )
            except Exception:
                pass

        mw.well_reference_widget = WellReferenceWidget(
            mw.project
        )

        mw.well_reference_widget.referenceChanged.connect(
            mw._on_well_reference_changed
        )

        mw.well_reference_dock.setWidget(
            self._make_scroll_container(mw.well_reference_widget)
        )