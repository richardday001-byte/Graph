from PySide6.QtWidgets import QWidget, QVBoxLayout
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QGuiApplication
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
import copy

from core.core_data_models import LithInterval
from core.gui_track_canvas_renderer import TrackCanvasRenderer
from core.lithology_styles import LITHOLOGY_STYLES


class TrackCanvas(QWidget):
    """
    Lithology canvas with:
    - Fixed user-controlled depth window
    - Mouse wheel scroll through depth
    - Middle-mouse pan
    - Lithology draw / delete
    - Boundary hover + drag editing
    - Interval hover highlight
    - Formation snapping
    - Shift to temporarily disable snapping
    - Status bar depth readout
    - Undo / redo
    - Depth cursor line
    - Interval split tool
    - Interval replace tool
    - Manual merge tool
    - Minimum interval thickness control
    - Formation labels on track
    - Reference curve range control hooks
    """

    depthChanged = Signal(float, float)
    contentChanged = Signal()

    def __init__(
        self,
        parent=None,
        lithology_manager=None,
        lithology_getter=None,
        formation_manager=None,
        log_curves=None,
        depth_model=None,
    ):
        super().__init__(parent)

        # --------------------------
        # External data
        # --------------------------
        self.lithology_manager = lithology_manager
        self.lithology_getter = lithology_getter
        self.formation_manager = formation_manager
        self.log_curves = log_curves or []
        self.depth_model = depth_model

        # --------------------------
        # Depth window (source of truth)
        # --------------------------
        self.depth_top = 0.0
        self.depth_base = 5000.0
        self._default_depth_top = 0.0
        self._default_depth_base = 5000.0

        # Mouse wheel scroll fraction of visible span
        self._wheel_scroll_fraction = 0.10

        # --------------------------
        # Curve display ranges
        # These are hard-coded startup defaults,
        # but remain user-editable from the controls dock.
        # --------------------------
        self._curve_ranges = {
            "GR": {"min": 0.0, "max": 150.0},
            "NEU": {"min": 0.45, "max": -0.15},
            "DEN": {"min": 1.95, "max": 2.95},
        }

        # Curve visibility
        self._curve_visibility = {
            "GR": True,
            "NEU": True,
            "DEN": True,
        }

        # GR shading cutoff
        self._gr_cutoff = 75.0

        # Crossover polarity
        # Supported:
        # - "NEU_OVER_DEN"
        # - "DEN_OVER_NEU"
        self._crossover_mode = "NEU_OVER_DEN"

        # --------------------------
        # Interaction state
        # --------------------------
        self._is_drawing = False
        self._start_depth = None
        self._preview_rect = None

        self._panning = False
        self._pan_start_y = None

        # Boundary / hover editing
        self._hover_boundary = None
        self._dragging_boundary = None
        self._hover_interval = None
        self._editing_snapshot_taken = False
        self._boundary_pick_tolerance_px = 6
        self._min_interval_thickness = 0.1

        # Cursor line
        self._cursor_depth = None

        # Formation label display
        self._show_formation_labels = True

        # Snapping
        self._snap_tolerance = 0.5

        # Merge tolerance for imported / float-rounded depths
        self._merge_depth_tolerance = 1e-4

        # Undo / redo
        self._undo_stack = []
        self._redo_stack = []

        # --------------------------
        # Matplotlib setup
        # --------------------------
        self.figure = Figure(figsize=(10, 10))
        self.canvas = FigureCanvas(self.figure)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.canvas)
        self.setLayout(layout)

        self.renderer = TrackCanvasRenderer(self)

        self.redraw()

        # --------------------------
        # Mouse events
        # --------------------------
        self.canvas.mpl_connect("scroll_event", self.on_scroll)
        self.canvas.mpl_connect("button_press_event", self.on_mouse_press)
        self.canvas.mpl_connect("motion_notify_event", self.on_mouse_move)
        self.canvas.mpl_connect("button_release_event", self.on_mouse_release)

    # ==================================================
    # STATUS BAR
    # ==================================================

    def _set_status_message(self, message: str):
        """
        Update the main window status bar if available.
        """
        window = self.window()
        if window is not None and hasattr(window, "statusBar"):
            try:
                window.statusBar().showMessage(message)
            except Exception:
                pass

    def _restore_default_status(self):
        """
        Restore the default selected-lithology message.
        """
        lith = self.lithology_getter() if self.lithology_getter else "None"
        self._set_status_message(f"Selected lithology: {lith}")

    def _update_cursor_status(self, ydata):
        """
        Show live depth and hovered lithology under the cursor.
        """
        if ydata is None:
            self._restore_default_status()
            return

        message = f"Depth: {ydata:.1f} m TVDRKB"

        interval = self.lithology_manager.find_interval_at_depth(ydata)
        if interval is not None:
            message += f" | Lithology: {interval.lithology}"

        self._set_status_message(message)

    # ==================================================
    # CONFIG
    # ==================================================

    def set_min_interval_thickness(self, value):
        self._min_interval_thickness = max(0.0, float(value))

    def get_min_interval_thickness(self):
        return self._min_interval_thickness

    def set_snap_tolerance(self, value):
        """
        Set formation snap tolerance in TVDRKB units.
        """
        self._snap_tolerance = max(0.0, float(value))

    def set_show_formation_labels(self, enabled):
        self._show_formation_labels = bool(enabled)
        self.redraw()

    def get_show_formation_labels(self):
        return self._show_formation_labels

    def set_wheel_scroll_fraction(self, value):
        """
        Set mouse-wheel scroll amount as fraction of visible span.
        """
        self._wheel_scroll_fraction = max(0.001, float(value))

    def get_wheel_scroll_fraction(self):
        return self._wheel_scroll_fraction

    # ==================================================
    # CURVE RANGE CONTROL
    # ==================================================

    def set_curve_range(self, curve_type, min_value=None, max_value=None):
        curve_type = str(curve_type).strip().upper()
        if curve_type not in self._curve_ranges:
            return

        min_value = None if min_value is None else float(min_value)
        max_value = None if max_value is None else float(max_value)

        self._curve_ranges[curve_type]["min"] = min_value
        self._curve_ranges[curve_type]["max"] = max_value
        self.redraw()

    def get_curve_range(self, curve_type):
        curve_type = str(curve_type).strip().upper()
        if curve_type not in self._curve_ranges:
            return {"min": None, "max": None}
        return dict(self._curve_ranges[curve_type])

    def reset_curve_range(self, curve_type):
        curve_type = str(curve_type).strip().upper()
        if curve_type not in self._curve_ranges:
            return

        if curve_type == "GR":
            self._curve_ranges[curve_type]["min"] = 0.0
            self._curve_ranges[curve_type]["max"] = 150.0
        elif curve_type == "NEU":
            self._curve_ranges[curve_type]["min"] = 0.45
            self._curve_ranges[curve_type]["max"] = -0.15
        elif curve_type == "DEN":
            self._curve_ranges[curve_type]["min"] = 1.95
            self._curve_ranges[curve_type]["max"] = 2.95

        self.redraw()

    def reset_all_curve_ranges(self):
        self._curve_ranges["GR"]["min"] = 0.0
        self._curve_ranges["GR"]["max"] = 150.0

        self._curve_ranges["NEU"]["min"] = 0.45
        self._curve_ranges["NEU"]["max"] = -0.15

        self._curve_ranges["DEN"]["min"] = 1.95
        self._curve_ranges["DEN"]["max"] = 2.95

        self.redraw()

    # ==================================================
    # CURVE VISIBILITY
    # ==================================================

    def set_curve_visible(self, curve_type, visible):
        curve_type = str(curve_type).strip().upper()
        if curve_type not in self._curve_visibility:
            return
        self._curve_visibility[curve_type] = bool(visible)
        self.redraw()

    def is_curve_visible(self, curve_type):
        curve_type = str(curve_type).strip().upper()
        return bool(self._curve_visibility.get(curve_type, True))

    # ==================================================
    # GR SHADING CONTROL
    # ==================================================

    def set_gr_cutoff(self, value):
        self._gr_cutoff = float(value)
        self.redraw()

    def get_gr_cutoff(self):
        return float(self._gr_cutoff)

    # ==================================================
    # CROSSOVER CONTROL
    # ==================================================

    def set_crossover_mode(self, mode: str):
        mode = str(mode).strip().upper()
        if mode not in {"NEU_OVER_DEN", "DEN_OVER_NEU"}:
            return
        self._crossover_mode = mode
        self.redraw()

    def get_crossover_mode(self):
        return self._crossover_mode

    # ==================================================
    # DEPTH WINDOW API
    # ==================================================

    def set_depth_window(self, top, base, *, emit_signal=True):
        """
        Set the visible depth window.

        Rules:
        - top is clamped to 0.0 minimum
        - base must be greater than top
        """
        top = max(0.0, float(top))
        base = float(base)

        if base <= top:
            base = top + 0.1

        changed = (
            abs(top - self.depth_top) > 1e-9 or
            abs(base - self.depth_base) > 1e-9
        )

        self.depth_top = top
        self.depth_base = base
        self.redraw()

        if changed and emit_signal:
            self.depthChanged.emit(self.depth_top, self.depth_base)

    def zoom(self, factor, center=None):
        """
        Zoom the current depth window by factor around center.

        factor < 1.0 => zoom in
        factor > 1.0 => zoom out
        """
        factor = float(factor)
        span = self.depth_base - self.depth_top
        new_span = max(0.1, span * factor)

        if center is None:
            center = self.depth_top + (span / 2.0)

        center = float(center)

        new_top = center - (center - self.depth_top) * factor
        new_base = new_top + new_span

        self.set_depth_window(new_top, new_base)

    def pan(self, delta):
        """
        Pan the visible depth window by delta TVDRKB.
        Positive delta moves the window deeper.
        Negative delta moves it shallower.
        """
        delta = float(delta)
        self.set_depth_window(
            self.depth_top + delta,
            self.depth_base + delta,
        )

    def reset_depth(self):
        self.set_depth_window(
            self._default_depth_top,
            self._default_depth_base,
        )

    # ==================================================
    # SNAPPING
    # ==================================================

    def _snap_disabled(self):
        """
        Return True while Shift is held.
        """
        modifiers = QGuiApplication.keyboardModifiers()
        return bool(modifiers & Qt.ShiftModifier)

    def _snap_depth(self, depth):
        """
        Snap depth to nearest formation boundary if within tolerance.
        Shift temporarily disables snapping.
        """
        if depth is None:
            return None

        snapped = float(depth)

        if self._snap_disabled():
            return snapped

        if self.formation_manager is not None:
            snapped = self.formation_manager.snap_depth(
                snapped,
                tolerance=self._snap_tolerance,
            )

        return snapped

    # ==================================================
    # INTERVAL HELPERS
    # ==================================================

    def _emit_content_changed(self):
        self.contentChanged.emit()

    def _sort_intervals(self):
        self.lithology_manager.intervals.sort(
            key=lambda interval: (interval.top_tvdrkb, interval.base_tvdrkb)
        )

    def _depths_touch(self, base_depth, top_depth):
        return abs(float(base_depth) - float(top_depth)) <= self._merge_depth_tolerance

    def _merge_adjacent_identical_intervals(self):
        intervals = self.lithology_manager.intervals
        if not intervals:
            return 0

        self._sort_intervals()
        merged = [intervals[0]]
        merges_performed = 0

        for interval in intervals[1:]:
            previous = merged[-1]
            touching = self._depths_touch(
                previous.base_tvdrkb,
                interval.top_tvdrkb,
            )
            same_lithology = previous.lithology == interval.lithology

            if touching and same_lithology:
                previous.base_tvdrkb = interval.base_tvdrkb
                merges_performed += 1
            else:
                merged.append(interval)

        self.lithology_manager.intervals = merged
        return merges_performed

    def _get_hovered_interval(self):
        intervals = self.lithology_manager.get_intervals()

        if self._hover_interval is None:
            return None, None

        if not (0 <= self._hover_interval < len(intervals)):
            return None, None

        return self._hover_interval, intervals[self._hover_interval]

    def split_hovered_interval(self):
        index, interval = self._get_hovered_interval()
        if interval is None:
            self._set_status_message("Split failed: no interval hovered.")
            return

        if self._cursor_depth is None:
            self._set_status_message("Split failed: cursor is not over the track.")
            return

        split_depth = self._snap_depth(self._cursor_depth)

        min_split = interval.top_tvdrkb + self._min_interval_thickness
        max_split = interval.base_tvdrkb - self._min_interval_thickness

        if split_depth is None or split_depth <= min_split or split_depth >= max_split:
            self._set_status_message(
                "Split failed: cursor is too close to interval top or base."
            )
            return

        upper = LithInterval(
            interval.top_tvdrkb,
            split_depth,
            interval.lithology,
        )
        lower = LithInterval(
            split_depth,
            interval.base_tvdrkb,
            interval.lithology,
        )

        self._snapshot()
        self.lithology_manager.intervals[index:index + 1] = [upper, lower]
        self._hover_interval = index
        self.redraw()
        self._emit_content_changed()
        self._set_status_message(
            f"Interval split at {split_depth:.1f} m TVDRKB."
        )

    def replace_hovered_interval(self):
        index, interval = self._get_hovered_interval()
        if interval is None:
            self._set_status_message("Replace failed: no interval hovered.")
            return

        new_lithology = self.lithology_getter() if self.lithology_getter else None
        if not new_lithology:
            self._set_status_message("Replace failed: no lithology selected.")
            return

        if interval.lithology == new_lithology:
            self._set_status_message(
                "Replace skipped: interval already has that lithology."
            )
            return

        self._snapshot()
        self.lithology_manager.intervals[index].lithology = new_lithology
        self._merge_adjacent_identical_intervals()
        self.redraw()
        self._emit_content_changed()
        self._set_status_message(
            f"Interval replaced with {new_lithology}."
        )

    def merge_hovered_interval(self):
        index, interval = self._get_hovered_interval()
        if interval is None:
            self._set_status_message("Merge failed: no interval hovered.")
            return

        intervals = self.lithology_manager.get_intervals()
        merge_index = None

        if index + 1 < len(intervals):
            next_interval = intervals[index + 1]
            touching_next = self._depths_touch(
                interval.base_tvdrkb,
                next_interval.top_tvdrkb,
            )
            same_lithology_next = interval.lithology == next_interval.lithology
            if touching_next and same_lithology_next:
                merge_index = index + 1

        if merge_index is None and index - 1 >= 0:
            prev_interval = intervals[index - 1]
            touching_prev = self._depths_touch(
                prev_interval.base_tvdrkb,
                interval.top_tvdrkb,
            )
            same_lithology_prev = prev_interval.lithology == interval.lithology
            if touching_prev and same_lithology_prev:
                merge_index = index - 1

        if merge_index is None:
            self._set_status_message(
                "Merge failed: no touching interval with matching lithology."
            )
            return

        self._snapshot()

        if merge_index > index:
            interval.base_tvdrkb = intervals[merge_index].base_tvdrkb
            del self.lithology_manager.intervals[merge_index]
            self._hover_interval = index
        else:
            intervals[merge_index].base_tvdrkb = interval.base_tvdrkb
            del self.lithology_manager.intervals[index]
            self._hover_interval = merge_index

        self.redraw()
        self._emit_content_changed()
        self._set_status_message("Intervals merged.")

    # ==================================================
    # BOUNDARY DETECTION / EDITING
    # ==================================================

    def _pixel_to_depth_tolerance(self):
        """
        Convert boundary pick tolerance from pixels to depth units.
        """
        y0 = self.ax_lith.transData.inverted().transform((0, 0))[1]
        y1 = self.ax_lith.transData.inverted().transform(
            (0, self._boundary_pick_tolerance_px)
        )[1]
        return abs(y1 - y0)

    def _find_boundary_hit(self, ydata):
        """
        Return info about a boundary near ydata, or None.
        """
        if ydata is None:
            return None

        intervals = self.lithology_manager.get_intervals()
        if not intervals:
            return None

        tol = self._pixel_to_depth_tolerance()

        for i in range(len(intervals) - 1):
            upper = intervals[i]
            lower = intervals[i + 1]

            if self._depths_touch(upper.base_tvdrkb, lower.top_tvdrkb):
                shared_depth = (upper.base_tvdrkb + lower.top_tvdrkb) / 2.0
                if abs(shared_depth - ydata) <= tol:
                    return {
                        "kind": "shared",
                        "upper_index": i,
                        "lower_index": i + 1,
                        "depth": shared_depth,
                    }

        best_hit = None
        best_distance = None

        for index, interval in enumerate(intervals):
            candidates = [
                ("top", interval.top_tvdrkb),
                ("base", interval.base_tvdrkb),
            ]

            for kind, depth in candidates:
                distance = abs(depth - ydata)
                if distance <= tol:
                    if best_distance is None or distance < best_distance:
                        best_distance = distance
                        best_hit = {
                            "kind": kind,
                            "index": index,
                            "depth": depth,
                        }

        return best_hit

    def _find_interval_hover(self, ydata):
        """
        Return index of interval under cursor,
        or None if not inside any interval.
        """
        if ydata is None:
            return None

        intervals = self.lithology_manager.get_intervals()

        for i, interval in enumerate(intervals):
            if interval.top_tvdrkb <= ydata < interval.base_tvdrkb:
                return i

        return None

    def _get_boundary_limits(self, boundary_info):
        """
        Return allowed movement limits for a boundary.
        """
        kind = boundary_info["kind"]

        if kind == "shared":
            upper_index = boundary_info["upper_index"]
            lower_index = boundary_info["lower_index"]

            upper = self.lithology_manager.intervals[upper_index]
            lower = self.lithology_manager.intervals[lower_index]

            prev_interval = (
                self.lithology_manager.intervals[upper_index - 1]
                if upper_index > 0
                else None
            )
            next_interval = (
                self.lithology_manager.intervals[lower_index + 1]
                if lower_index < len(self.lithology_manager.intervals) - 1
                else None
            )

            min_allowed = upper.top_tvdrkb + self._min_interval_thickness
            max_allowed = lower.base_tvdrkb - self._min_interval_thickness

            if prev_interval is not None:
                min_allowed = max(min_allowed, prev_interval.base_tvdrkb)

            if next_interval is not None:
                max_allowed = min(max_allowed, next_interval.top_tvdrkb)

            return min_allowed, max_allowed

        index = boundary_info["index"]
        interval = self.lithology_manager.intervals[index]
        prev_interval, next_interval = self.lithology_manager.get_neighbors(index)

        if kind == "top":
            min_allowed = 0.0
            if prev_interval is not None:
                min_allowed = prev_interval.base_tvdrkb
            max_allowed = interval.base_tvdrkb - self._min_interval_thickness

        else:  # base
            min_allowed = interval.top_tvdrkb + self._min_interval_thickness
            if next_interval is not None:
                max_allowed = next_interval.top_tvdrkb
            else:
                max_allowed = float("inf")

        return min_allowed, max_allowed

    def _apply_boundary_drag(self, ydata):
        """
        Move the currently dragged boundary, clamped against neighbors.
        """
        if self._dragging_boundary is None or ydata is None:
            return

        boundary = self._dragging_boundary
        kind = boundary["kind"]

        snapped_depth = self._snap_depth(ydata)
        min_allowed, max_allowed = self._get_boundary_limits(boundary)

        new_depth = float(snapped_depth)
        new_depth = max(min_allowed, min(new_depth, max_allowed))

        if kind == "shared":
            upper = self.lithology_manager.intervals[boundary["upper_index"]]
            lower = self.lithology_manager.intervals[boundary["lower_index"]]

            upper.base_tvdrkb = new_depth
            lower.top_tvdrkb = new_depth

        else:
            index = boundary["index"]
            if index < 0 or index >= len(self.lithology_manager.intervals):
                return

            interval = self.lithology_manager.intervals[index]

            if kind == "top":
                interval.top_tvdrkb = new_depth
            else:
                interval.base_tvdrkb = new_depth

        self.redraw()

    # ==================================================
    # WHEEL / ZOOM / PAN
    # ==================================================

    def on_scroll(self, event):
        """
        Mouse wheel scrolls through depth.
        Wheel up moves shallower.
        Wheel down moves deeper.
        """
        if event.inaxes != self.ax_lith:
            return

        span = self.depth_base - self.depth_top
        delta = span * self._wheel_scroll_fraction

        if event.button == "up":
            self.pan(-delta)
        elif event.button == "down":
            self.pan(delta)

    # ==================================================
    # MOUSE HANDLING
    # ==================================================

    def on_mouse_press(self, event):
        if event.inaxes != self.ax_lith:
            return

        if event.button == 2:
            if event.ydata is not None:
                self._panning = True
                self._pan_start_y = event.ydata
            return

        if event.button == 3:
            if event.ydata is None:
                return

            interval = self.lithology_manager.find_interval_at_depth(event.ydata)
            if interval is None:
                return

            self._snapshot()
            deleted = self.lithology_manager.delete_interval_at_depth(event.ydata)
            if deleted:
                self.redraw()
                self._emit_content_changed()
            return

        if event.button != 1 or event.ydata is None:
            return

        boundary_hit = self._find_boundary_hit(event.ydata)
        if boundary_hit is not None:
            self._dragging_boundary = boundary_hit
            self._editing_snapshot_taken = False
            return

        self._is_drawing = True
        self._start_depth = self._snap_depth(event.ydata)

    def on_mouse_move(self, event):
        if event.inaxes == self.ax_lith and event.ydata is not None:
            self._cursor_depth = event.ydata
            self._update_cursor_status(event.ydata)
        else:
            self._cursor_depth = None
            self._restore_default_status()

        if self._panning:
            if event.inaxes == self.ax_lith and event.ydata is not None:
                dy = event.ydata - self._pan_start_y
                self._pan_start_y = event.ydata
                self.pan(-dy)
            return

        if self._dragging_boundary is not None:
            if event.inaxes == self.ax_lith and event.ydata is not None:
                if not self._editing_snapshot_taken:
                    self._snapshot()
                    self._editing_snapshot_taken = True
                self._apply_boundary_drag(event.ydata)
            return

        if event.inaxes == self.ax_lith and event.ydata is not None:
            new_boundary = self._find_boundary_hit(event.ydata)
            new_interval = self._find_interval_hover(event.ydata)

            changed = (
                new_boundary != self._hover_boundary or
                new_interval != self._hover_interval
            )

            self._hover_boundary = new_boundary
            self._hover_interval = new_interval

            if changed:
                self.redraw()
        else:
            if (
                self._hover_boundary is not None or
                self._hover_interval is not None or
                self._cursor_depth is None
            ):
                self._hover_boundary = None
                self._hover_interval = None
                self.redraw()

        if not self._is_drawing:
            if event.inaxes == self.ax_lith:
                self.redraw()
            return

        if event.inaxes != self.ax_lith or event.ydata is None:
            return

        snapped_y = self._snap_depth(event.ydata)

        top = min(self._start_depth, snapped_y)
        base = max(self._start_depth, snapped_y)

        lith = self.lithology_getter()
        style = LITHOLOGY_STYLES.get(lith, LITHOLOGY_STYLES["default"])

        self._preview_rect = Rectangle(
            (0.1, top),
            0.8,
            base - top,
            facecolor=style["facecolor"],
            edgecolor=style["edgecolor"],
            hatch=style["hatch"],
            alpha=0.4,
        )

        self.redraw(draw_preview=True)

    def on_mouse_release(self, event):
        if event.button == 2:
            self._panning = False
            self._pan_start_y = None
            self._restore_default_status()
            return

        if event.button == 1 and self._dragging_boundary is not None:
            modified = self._editing_snapshot_taken
            self._dragging_boundary = None
            self._editing_snapshot_taken = False
            self.redraw()
            self._restore_default_status()

            if modified:
                self._merge_adjacent_identical_intervals()
                self.redraw()
                self._emit_content_changed()
            return

        if not self._is_drawing:
            self._restore_default_status()
            return

        if event.inaxes != self.ax_lith or event.ydata is None:
            self._is_drawing = False
            self._start_depth = None
            self._preview_rect = None
            self.redraw()
            self._restore_default_status()
            return

        end_depth = self._snap_depth(event.ydata)
        top = min(self._start_depth, end_depth)
        base = max(self._start_depth, end_depth)

        if (base - top) < self._min_interval_thickness:
            self._is_drawing = False
            self._start_depth = None
            self._preview_rect = None
            self.redraw()
            self._set_status_message(
                "Draw cancelled: interval is thinner than minimum thickness."
            )
            return

        self._snapshot()
        self.lithology_manager.add_interval(
            LithInterval(
                self._start_depth,
                end_depth,
                self.lithology_getter(),
            )
        )

        self._is_drawing = False
        self._start_depth = None
        self._preview_rect = None
        self.redraw()
        self._restore_default_status()
        self._emit_content_changed()

    # ==================================================
    # UNDO / REDO
    # ==================================================

    def _snapshot(self):
        self._undo_stack.append(
            copy.deepcopy(self.lithology_manager.intervals)
        )
        self._redo_stack.clear()

    def undo(self):
        if not self._undo_stack:
            return

        self._redo_stack.append(
            copy.deepcopy(self.lithology_manager.intervals)
        )
        self.lithology_manager.intervals = self._undo_stack.pop()

        self._cancel_interaction_state()
        self.redraw()
        self._restore_default_status()
        self._emit_content_changed()

    def redo(self):
        if not self._redo_stack:
            return

        self._undo_stack.append(
            copy.deepcopy(self.lithology_manager.intervals)
        )
        self.lithology_manager.intervals = self._redo_stack.pop()

        self._cancel_interaction_state()
        self.redraw()
        self._restore_default_status()
        self._emit_content_changed()

    def _cancel_interaction_state(self):
        self._is_drawing = False
        self._start_depth = None
        self._preview_rect = None
        self._panning = False
        self._pan_start_y = None
        self._hover_boundary = None
        self._dragging_boundary = None
        self._hover_interval = None
        self._editing_snapshot_taken = False
        self._cursor_depth = None

    # ==================================================
    # DRAWING
    # ==================================================

    def redraw(self, draw_preview=False):
        self.renderer.redraw(draw_preview=draw_preview)

    def clear(self):
        had_intervals = bool(self.lithology_manager.get_intervals())

        self.lithology_manager.clear()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._cancel_interaction_state()
        self.redraw()
        self._restore_default_status()

        if had_intervals:
            self._emit_content_changed()