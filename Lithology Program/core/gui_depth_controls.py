from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QDoubleSpinBox,
    QPushButton,
    QGroupBox,
    QGridLayout,
    QCheckBox,
    QComboBox,
    QSizePolicy,
)
from PySide6.QtCore import QSignalBlocker


class DepthControlWidget(QWidget):
    """
    UI for controlling depth window explicitly, plus simple curve range controls.
    """

    def __init__(self, canvas):
        super().__init__()
        self.canvas = canvas
        self._build_ui()
        self._sync_from_canvas(self.canvas.depth_top, self.canvas.depth_base)
        self._sync_curve_ranges_from_canvas()
        self._sync_curve_visibility_from_canvas()
        self._sync_gr_cutoff_from_canvas()
        self._sync_crossover_mode_from_canvas()
        self.canvas.depthChanged.connect(self._sync_from_canvas)

    def _build_ui(self):
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ==================================================
        # Depth window
        # ==================================================
        depth_group = QGroupBox("Depth Window")
        depth_group_layout = QVBoxLayout(depth_group)

        depth_layout = QHBoxLayout()

        self.top_spin = QDoubleSpinBox()
        self.top_spin.setRange(0.0, 100000.0)
        self.top_spin.setDecimals(1)
        self.top_spin.setSingleStep(10.0)

        self.base_spin = QDoubleSpinBox()
        self.base_spin.setRange(0.1, 100000.0)
        self.base_spin.setDecimals(1)
        self.base_spin.setSingleStep(10.0)

        depth_layout.addWidget(QLabel("Top"))
        depth_layout.addWidget(self.top_spin)
        depth_layout.addWidget(QLabel("Base"))
        depth_layout.addWidget(self.base_spin)

        btn_layout = QHBoxLayout()

        btn_zoom_in = QPushButton("Zoom In")
        btn_zoom_out = QPushButton("Zoom Out")
        btn_reset = QPushButton("Reset")

        btn_layout.addWidget(btn_zoom_in)
        btn_layout.addWidget(btn_zoom_out)
        btn_layout.addWidget(btn_reset)

        snap_layout = QHBoxLayout()

        self.snap_spin = QDoubleSpinBox()
        self.snap_spin.setRange(0.0, 100.0)
        self.snap_spin.setDecimals(2)
        self.snap_spin.setSingleStep(0.1)
        self.snap_spin.setSuffix(" m")
        self.snap_spin.setValue(getattr(self.canvas, "_snap_tolerance", 0.5))

        snap_layout.addWidget(QLabel("Snap"))
        snap_layout.addWidget(self.snap_spin)

        depth_group_layout.addLayout(depth_layout)
        depth_group_layout.addLayout(btn_layout)
        depth_group_layout.addLayout(snap_layout)

        layout.addWidget(depth_group)

        # ==================================================
        # Curve visibility
        # ==================================================
        visibility_group = QGroupBox("Curve Visibility")
        visibility_layout = QHBoxLayout(visibility_group)

        self.gr_visible_checkbox = QCheckBox("GR")
        self.neu_visible_checkbox = QCheckBox("NEU")
        self.den_visible_checkbox = QCheckBox("DEN")

        visibility_layout.addWidget(self.gr_visible_checkbox)
        visibility_layout.addWidget(self.neu_visible_checkbox)
        visibility_layout.addWidget(self.den_visible_checkbox)
        visibility_layout.addStretch()

        layout.addWidget(visibility_group)

        # ==================================================
        # Curve ranges
        # ==================================================
        curve_group = QGroupBox("Curve Ranges")
        curve_layout = QGridLayout(curve_group)
        curve_layout.setHorizontalSpacing(6)
        curve_layout.setVerticalSpacing(6)

        curve_layout.addWidget(QLabel("Curve"), 0, 0)
        curve_layout.addWidget(QLabel("Min"), 0, 1)
        curve_layout.addWidget(QLabel("Max"), 0, 2)
        curve_layout.addWidget(QLabel(""), 0, 3)

        self.gr_min_spin = self._make_curve_spinbox()
        self.gr_max_spin = self._make_curve_spinbox()
        self.neu_min_spin = self._make_curve_spinbox()
        self.neu_max_spin = self._make_curve_spinbox()
        self.den_min_spin = self._make_curve_spinbox()
        self.den_max_spin = self._make_curve_spinbox()

        self.gr_auto_btn = QPushButton("Auto")
        self.neu_auto_btn = QPushButton("Auto")
        self.den_auto_btn = QPushButton("Auto")
        self.auto_all_curves_btn = QPushButton("Auto All Curves")

        curve_layout.addWidget(QLabel("GR"), 1, 0)
        curve_layout.addWidget(self.gr_min_spin, 1, 1)
        curve_layout.addWidget(self.gr_max_spin, 1, 2)
        curve_layout.addWidget(self.gr_auto_btn, 1, 3)

        curve_layout.addWidget(QLabel("NEU"), 2, 0)
        curve_layout.addWidget(self.neu_min_spin, 2, 1)
        curve_layout.addWidget(self.neu_max_spin, 2, 2)
        curve_layout.addWidget(self.neu_auto_btn, 2, 3)

        curve_layout.addWidget(QLabel("DEN"), 3, 0)
        curve_layout.addWidget(self.den_min_spin, 3, 1)
        curve_layout.addWidget(self.den_max_spin, 3, 2)
        curve_layout.addWidget(self.den_auto_btn, 3, 3)

        curve_layout.addWidget(self.auto_all_curves_btn, 4, 0, 1, 4)

        layout.addWidget(curve_group)

        # ==================================================
        # GR shading
        # ==================================================
        gr_shading_group = QGroupBox("GR Shading")
        gr_shading_layout = QHBoxLayout(gr_shading_group)

        self.gr_cutoff_spin = QDoubleSpinBox()
        self.gr_cutoff_spin.setRange(-1000000.0, 1000000.0)
        self.gr_cutoff_spin.setDecimals(2)
        self.gr_cutoff_spin.setSingleStep(1.0)
        self.gr_cutoff_spin.setSuffix(" API")

        gr_shading_layout.addWidget(QLabel("Cutoff"))
        gr_shading_layout.addWidget(self.gr_cutoff_spin)
        gr_shading_layout.addStretch()

        layout.addWidget(gr_shading_group)

        # ==================================================
        # Crossover
        # ==================================================
        crossover_group = QGroupBox("Crossover")
        crossover_layout = QHBoxLayout(crossover_group)

        self.crossover_mode_combo = QComboBox()
        self.crossover_mode_combo.addItem("NEU over DEN", "NEU_OVER_DEN")
        self.crossover_mode_combo.addItem("DEN over NEU", "DEN_OVER_NEU")

        crossover_layout.addWidget(QLabel("Polarity"))
        crossover_layout.addWidget(self.crossover_mode_combo)

        layout.addWidget(crossover_group)
        layout.addStretch()

        # ==================================================
        # Connections
        # ==================================================
        self.top_spin.valueChanged.connect(self._apply_depth)
        self.base_spin.valueChanged.connect(self._apply_depth)

        btn_zoom_in.clicked.connect(lambda: self.canvas.zoom(0.5))
        btn_zoom_out.clicked.connect(lambda: self.canvas.zoom(2.0))
        btn_reset.clicked.connect(self._reset_depth)

        self.snap_spin.valueChanged.connect(self._apply_snap_tolerance)

        self.gr_visible_checkbox.toggled.connect(
            lambda checked: self.canvas.set_curve_visible("GR", checked)
        )
        self.neu_visible_checkbox.toggled.connect(
            lambda checked: self.canvas.set_curve_visible("NEU", checked)
        )
        self.den_visible_checkbox.toggled.connect(
            lambda checked: self.canvas.set_curve_visible("DEN", checked)
        )

        self.gr_min_spin.valueChanged.connect(lambda: self._apply_curve_range("GR"))
        self.gr_max_spin.valueChanged.connect(lambda: self._apply_curve_range("GR"))

        self.neu_min_spin.valueChanged.connect(lambda: self._apply_curve_range("NEU"))
        self.neu_max_spin.valueChanged.connect(lambda: self._apply_curve_range("NEU"))

        self.den_min_spin.valueChanged.connect(lambda: self._apply_curve_range("DEN"))
        self.den_max_spin.valueChanged.connect(lambda: self._apply_curve_range("DEN"))

        self.gr_auto_btn.clicked.connect(lambda: self._reset_curve_range("GR"))
        self.neu_auto_btn.clicked.connect(lambda: self._reset_curve_range("NEU"))
        self.den_auto_btn.clicked.connect(lambda: self._reset_curve_range("DEN"))
        self.auto_all_curves_btn.clicked.connect(self._reset_all_curve_ranges)

        self.gr_cutoff_spin.valueChanged.connect(self._apply_gr_cutoff)
        self.crossover_mode_combo.currentIndexChanged.connect(
            self._apply_crossover_mode
        )

    def _make_curve_spinbox(self):
        spin = QDoubleSpinBox()
        spin.setRange(-1000000.0, 1000000.0)
        spin.setDecimals(4)
        spin.setSingleStep(1.0)
        return spin

    # ==================================================
    # Depth controls
    # ==================================================

    def _apply_depth(self):
        self.canvas.set_depth_window(
            self.top_spin.value(),
            self.base_spin.value(),
        )

    def _apply_snap_tolerance(self):
        self.canvas.set_snap_tolerance(self.snap_spin.value())

    def _sync_from_canvas(self, top, base):
        top_blocker = QSignalBlocker(self.top_spin)
        base_blocker = QSignalBlocker(self.base_spin)

        self.top_spin.setValue(top)
        self.base_spin.setValue(base)

        del top_blocker
        del base_blocker

    def _reset_depth(self):
        self.canvas.reset_depth()

    # ==================================================
    # Curve visibility
    # ==================================================

    def _sync_curve_visibility_from_canvas(self):
        gr_blocker = QSignalBlocker(self.gr_visible_checkbox)
        neu_blocker = QSignalBlocker(self.neu_visible_checkbox)
        den_blocker = QSignalBlocker(self.den_visible_checkbox)

        self.gr_visible_checkbox.setChecked(self.canvas.is_curve_visible("GR"))
        self.neu_visible_checkbox.setChecked(self.canvas.is_curve_visible("NEU"))
        self.den_visible_checkbox.setChecked(self.canvas.is_curve_visible("DEN"))

        del gr_blocker
        del neu_blocker
        del den_blocker

    # ==================================================
    # Curve range controls
    # ==================================================

    def _apply_curve_range(self, curve_type):
        if curve_type == "GR":
            min_value = self.gr_min_spin.value()
            max_value = self.gr_max_spin.value()
        elif curve_type == "NEU":
            min_value = self.neu_min_spin.value()
            max_value = self.neu_max_spin.value()
        elif curve_type == "DEN":
            min_value = self.den_min_spin.value()
            max_value = self.den_max_spin.value()
        else:
            return

        self.canvas.set_curve_range(
            curve_type,
            min_value=min_value,
            max_value=max_value,
        )

    def _reset_curve_range(self, curve_type):
        self.canvas.reset_curve_range(curve_type)
        self._sync_curve_ranges_from_canvas()

    def _reset_all_curve_ranges(self):
        self.canvas.reset_all_curve_ranges()
        self._sync_curve_ranges_from_canvas()

    def _sync_curve_ranges_from_canvas(self):
        self._sync_single_curve_range("GR", self.gr_min_spin, self.gr_max_spin)
        self._sync_single_curve_range("NEU", self.neu_min_spin, self.neu_max_spin)
        self._sync_single_curve_range("DEN", self.den_min_spin, self.den_max_spin)

    def _sync_single_curve_range(self, curve_type, min_spin, max_spin):
        range_info = self.canvas.get_curve_range(curve_type)

        min_value = range_info.get("min")
        max_value = range_info.get("max")

        min_blocker = QSignalBlocker(min_spin)
        max_blocker = QSignalBlocker(max_spin)

        min_spin.setValue(0.0 if min_value is None else float(min_value))
        max_spin.setValue(0.0 if max_value is None else float(max_value))

        del min_blocker
        del max_blocker

    # ==================================================
    # GR shading control
    # ==================================================

    def _apply_gr_cutoff(self):
        self.canvas.set_gr_cutoff(self.gr_cutoff_spin.value())

    def _sync_gr_cutoff_from_canvas(self):
        blocker = QSignalBlocker(self.gr_cutoff_spin)
        self.gr_cutoff_spin.setValue(self.canvas.get_gr_cutoff())
        del blocker

    # ==================================================
    # Crossover control
    # ==================================================

    def _apply_crossover_mode(self):
        mode = self.crossover_mode_combo.currentData()
        self.canvas.set_crossover_mode(mode)

    def _sync_crossover_mode_from_canvas(self):
        mode = self.canvas.get_crossover_mode()
        blocker = QSignalBlocker(self.crossover_mode_combo)

        index = self.crossover_mode_combo.findData(mode)
        if index >= 0:
            self.crossover_mode_combo.setCurrentIndex(index)

        del blocker