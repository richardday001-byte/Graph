import numpy as np
from matplotlib.patches import Rectangle

from core.lithology_styles import LITHOLOGY_STYLES


class TrackCanvasRenderer:
    """
    Rendering helper for TrackCanvas.

    Keeps drawing responsibilities out of the main canvas interaction class.
    """

    def __init__(self, track_canvas):
        self.track_canvas = track_canvas

    def redraw(self, draw_preview=False):
        tc = self.track_canvas

        self._build_axes()
        self._apply_depth_limits()

        self._draw_formations()
        self._draw_lithology()
        self._draw_log_curves()
        self._draw_curve_scale_labels()
        self._draw_hover_interval()
        self._draw_cursor_line()
        self._draw_hover_boundary()
        self._draw_formation_labels()

        if draw_preview and tc._preview_rect:
            tc.ax_lith.add_patch(tc._preview_rect)

        tc.canvas.draw_idle()

    def _build_axes(self):
        tc = self.track_canvas

        tc.figure.clear()
        tc.ax_lith = tc.figure.add_subplot(111)

        # Dynamic x-range so empty log tracks do not appear
        x_max = self._get_dynamic_xmax()
        tc.ax_lith.set_xlabel("Lithology / Reference Curves")
        tc.ax_lith.set_xlim(0, x_max)
        tc.ax_lith.set_xticks([])

        tc.ax_lith.set_ylabel("Depth TVDRKB (m)")
        tc.ax_lith.invert_yaxis()
        tc.ax_lith.grid(True, axis="y", linestyle="--", alpha=0.4)

    def _apply_depth_limits(self):
        tc = self.track_canvas
        tc.ax_lith.set_ylim(tc.depth_base, tc.depth_top)

    def _get_dynamic_xmax(self):
        lanes = self._get_active_lanes()

        if lanes["neu_den"]:
            return 2.55
        if lanes["gr"]:
            return 1.60
        return 1.28

    def _get_active_lanes(self):
        tc = self.track_canvas

        has_gr_data = False
        has_neu_data = False
        has_den_data = False

        for curve in tc.log_curves:
            curve_type = str(getattr(curve, "curve_type", "")).strip().upper()
            values = np.asarray(getattr(curve, "values", []), dtype=float)
            if values.size == 0 or not np.any(np.isfinite(values)):
                continue

            if curve_type == "GR" and tc.is_curve_visible("GR"):
                has_gr_data = True
            elif curve_type == "NEU" and tc.is_curve_visible("NEU"):
                has_neu_data = True
            elif curve_type == "DEN" and tc.is_curve_visible("DEN"):
                has_den_data = True

        return {
            "gr": has_gr_data,
            "neu": has_neu_data,
            "den": has_den_data,
            "neu_den": has_neu_data or has_den_data,
        }

    def _draw_lithology(self):
        tc = self.track_canvas

        for interval in tc.lithology_manager.get_intervals():
            style = LITHOLOGY_STYLES.get(
                interval.lithology,
                LITHOLOGY_STYLES["default"],
            )

            tc.ax_lith.add_patch(
                Rectangle(
                    (0.1, interval.top_tvdrkb),
                    0.8,
                    interval.base_tvdrkb - interval.top_tvdrkb,
                    facecolor=style["facecolor"],
                    edgecolor=style["edgecolor"],
                    hatch=style["hatch"],
                )
            )

    def _draw_log_curves(self):
        tc = self.track_canvas
        lanes = self._get_active_lanes()

        if not lanes["gr"] and not lanes["neu_den"]:
            return

        gr_lane = (1.05, 1.45)
        neu_den_lane = (1.60, 2.20)

        visible_top = tc.depth_top
        visible_base = tc.depth_base
        label_y = visible_top + (visible_base - visible_top) * 0.02

        if lanes["gr"]:
            tc.ax_lith.add_patch(
                Rectangle(
                    (gr_lane[0], visible_top),
                    gr_lane[1] - gr_lane[0],
                    visible_base - visible_top,
                    fill=False,
                    edgecolor="lightgray",
                    linewidth=0.8,
                )
            )

            tc.ax_lith.text(
                (gr_lane[0] + gr_lane[1]) / 2.0,
                label_y,
                "GR",
                ha="center",
                va="top",
                fontsize=8,
                fontweight="bold",
            )

        if lanes["neu_den"]:
            tc.ax_lith.add_patch(
                Rectangle(
                    (neu_den_lane[0], visible_top),
                    neu_den_lane[1] - neu_den_lane[0],
                    visible_base - visible_top,
                    fill=False,
                    edgecolor="lightgray",
                    linewidth=0.8,
                )
            )

            tc.ax_lith.text(
                (neu_den_lane[0] + neu_den_lane[1]) / 2.0,
                label_y,
                "NEU / DEN",
                ha="center",
                va="top",
                fontsize=8,
                fontweight="bold",
            )

        project = None
        window = tc.window()
        if window is not None and hasattr(window, "project"):
            project = window.project

        gr_curve = None
        neu_curve = None
        den_curve = None

        for curve in tc.log_curves:
            curve_type = str(getattr(curve, "curve_type", "")).strip().upper()
            if curve_type == "GR" and gr_curve is None:
                gr_curve = curve
            elif curve_type == "NEU" and neu_curve is None:
                neu_curve = curve
            elif curve_type == "DEN" and den_curve is None:
                den_curve = curve

        if lanes["gr"]:
            gr_depths, gr_x, gr_values = self._prepare_curve_xy(
                gr_curve,
                gr_lane,
                "GR",
                project,
                return_values=True,
            )

            self._draw_gr_shading(
                gr_depths,
                gr_x,
                gr_values,
                gr_lane,
            )

            if gr_depths is not None and gr_x is not None:
                tc.ax_lith.plot(
                    gr_x,
                    gr_depths,
                    linewidth=1.0,
                )

        neu_depths = None
        neu_x = None
        den_depths = None
        den_x = None

        if lanes["neu"]:
            neu_depths, neu_x = self._prepare_curve_xy(
                neu_curve,
                neu_den_lane,
                "NEU",
                project,
            )

        if lanes["den"]:
            den_depths, den_x = self._prepare_curve_xy(
                den_curve,
                neu_den_lane,
                "DEN",
                project,
            )

        if lanes["neu"] and lanes["den"]:
            self._draw_true_crossover_shading(
                neu_depths,
                neu_x,
                den_depths,
                den_x,
            )

        if neu_depths is not None and neu_x is not None:
            tc.ax_lith.plot(
                neu_x,
                neu_depths,
                linewidth=1.0,
            )

        if den_depths is not None and den_x is not None:
            tc.ax_lith.plot(
                den_x,
                den_depths,
                linewidth=1.0,
                linestyle="--",
            )

    def _draw_curve_scale_labels(self):
        tc = self.track_canvas
        lanes = self._get_active_lanes()

        visible_top = tc.depth_top
        visible_base = tc.depth_base
        span = visible_base - visible_top

        if span <= 0:
            return

        y_row_1 = visible_top + span * 0.06
        y_row_2 = visible_top + span * 0.085

        if lanes["gr"]:
            gr_lane = (1.05, 1.45)
            gr_min, gr_max = self._get_display_range_for_curve("GR")

            if gr_min is not None and gr_max is not None:
                tc.ax_lith.text(
                    gr_lane[0],
                    y_row_1,
                    self._format_scale_value(gr_min),
                    ha="left",
                    va="top",
                    fontsize=7,
                )
                tc.ax_lith.text(
                    gr_lane[1],
                    y_row_1,
                    self._format_scale_value(gr_max),
                    ha="right",
                    va="top",
                    fontsize=7,
                )

        if lanes["neu_den"]:
            shared_lane = (1.60, 2.20)

            neu_min, neu_max = self._get_display_range_for_curve("NEU")
            den_min, den_max = self._get_display_range_for_curve("DEN")

            if lanes["neu"] and neu_min is not None and neu_max is not None:
                tc.ax_lith.text(
                    shared_lane[0],
                    y_row_1,
                    f"NEU {self._format_scale_value(neu_min)}",
                    ha="left",
                    va="top",
                    fontsize=7,
                )
                tc.ax_lith.text(
                    shared_lane[1],
                    y_row_1,
                    f"NEU {self._format_scale_value(neu_max)}",
                    ha="right",
                    va="top",
                    fontsize=7,
                )

            if lanes["den"] and den_min is not None and den_max is not None:
                tc.ax_lith.text(
                    shared_lane[0],
                    y_row_2,
                    f"DEN {self._format_scale_value(den_min)}",
                    ha="left",
                    va="top",
                    fontsize=7,
                )
                tc.ax_lith.text(
                    shared_lane[1],
                    y_row_2,
                    f"DEN {self._format_scale_value(den_max)}",
                    ha="right",
                    va="top",
                    fontsize=7,
                )

    def _get_display_range_for_curve(self, curve_type):
        tc = self.track_canvas

        values = []
        for curve in tc.log_curves:
            ctype = str(getattr(curve, "curve_type", "")).strip().upper()
            if ctype != curve_type:
                continue
            arr = np.asarray(getattr(curve, "values", []), dtype=float)
            arr = arr[np.isfinite(arr)]
            if arr.size > 0:
                values.append(arr)

        if not values:
            return None, None

        range_info = tc.get_curve_range(curve_type)
        user_min = range_info.get("min")
        user_max = range_info.get("max")

        if user_min is not None and user_max is not None:
            return float(user_min), float(user_max)

        merged = np.concatenate(values)
        if merged.size == 0:
            return None, None

        return float(np.min(merged)), float(np.max(merged))

    @staticmethod
    def _format_scale_value(value):
        if value is None:
            return ""
        value = float(value)
        if abs(value) >= 100 or value.is_integer():
            return f"{value:.0f}"
        if abs(value) >= 10:
            return f"{value:.1f}"
        return f"{value:.2f}"

    def _draw_gr_shading(self, gr_depths, gr_x, gr_values, gr_lane):
        tc = self.track_canvas

        if gr_depths is None or gr_x is None or gr_values is None:
            return

        if len(gr_depths) == 0 or len(gr_x) == 0 or len(gr_values) == 0:
            return

        if not (len(gr_depths) == len(gr_x) == len(gr_values)):
            return

        lane_x0, lane_x1 = gr_lane
        inner_pad = (lane_x1 - lane_x0) * 0.08
        fill_left = lane_x0 + inner_pad

        valid = (
            np.isfinite(gr_depths)
            & np.isfinite(gr_x)
            & np.isfinite(gr_values)
        )
        if not np.any(valid):
            return

        cutoff = float(tc.get_gr_cutoff())
        low_gr_mask = valid & (gr_values <= cutoff)

        if not np.any(low_gr_mask):
            return

        tc.ax_lith.fill_betweenx(
            gr_depths,
            fill_left,
            gr_x,
            where=low_gr_mask,
            alpha=0.20,
            color="gold",
            interpolate=True,
        )

    def _draw_true_crossover_shading(
        self,
        neu_depths,
        neu_x,
        den_depths,
        den_x,
    ):
        tc = self.track_canvas

        if neu_depths is None or neu_x is None:
            return

        if den_depths is None or den_x is None:
            return

        if len(neu_depths) != len(den_depths):
            return

        if not np.allclose(neu_depths, den_depths):
            return

        valid = (
            np.isfinite(neu_depths)
            & np.isfinite(neu_x)
            & np.isfinite(den_x)
        )

        if not np.any(valid):
            return

        mode = tc.get_crossover_mode()
        if mode == "DEN_OVER_NEU":
            crossover_mask = valid & (den_x > neu_x)
        else:
            crossover_mask = valid & (neu_x > den_x)

        if not np.any(crossover_mask):
            return

        tc.ax_lith.fill_betweenx(
            neu_depths,
            neu_x,
            den_x,
            where=crossover_mask,
            alpha=0.20,
            color="gold",
            interpolate=True,
        )

    def _prepare_curve_xy(
        self,
        curve,
        lane,
        curve_type,
        project,
        return_values=False,
    ):
        tc = self.track_canvas

        if curve is None:
            if return_values:
                return None, None, None
            return None, None

        try:
            if project is not None and hasattr(project, "get_shifted_depth_array"):
                depths = project.get_shifted_depth_array(
                    curve.depth_tvdrkb,
                    imported_reference=project.offset_well_reference,
                )
            else:
                depths = curve.shifted_for_display(tc.depth_model)
        except Exception:
            if return_values:
                return None, None, None
            return None, None

        values = np.asarray(curve.values, dtype=float)
        depths = np.asarray(depths, dtype=float)

        if len(depths) == 0 or len(values) == 0:
            if return_values:
                return None, None, None
            return None, None

        if len(depths) != len(values):
            if return_values:
                return None, None, None
            return None, None

        finite_mask = np.isfinite(depths) & np.isfinite(values)
        if not np.any(finite_mask):
            if return_values:
                return None, None, None
            return None, None

        depths = depths[finite_mask]
        values = values[finite_mask]

        depth_buffer = max(1.0, (tc.depth_base - tc.depth_top) * 0.02)
        visible_mask = (
            (depths >= tc.depth_top - depth_buffer)
            & (depths <= tc.depth_base + depth_buffer)
        )

        if not np.any(visible_mask):
            if return_values:
                return None, None, None
            return None, None

        depths = depths[visible_mask]
        values = values[visible_mask]

        x_values = self._normalize_curve_to_lane(
            values,
            lane[0],
            lane[1],
            curve_type,
        )

        if x_values is None:
            if return_values:
                return None, None, None
            return None, None

        if return_values:
            return depths, x_values, values

        return depths, x_values

    def _normalize_curve_to_lane(self, values, x0, x1, curve_type):
        tc = self.track_canvas
        values = np.asarray(values, dtype=float)

        if values.size == 0:
            return None

        finite_mask = np.isfinite(values)
        if not np.any(finite_mask):
            return None

        range_info = tc.get_curve_range(curve_type)
        user_min = range_info.get("min")
        user_max = range_info.get("max")

        finite_values = values[finite_mask]

        if user_min is None:
            vmin = float(np.min(finite_values))
        else:
            vmin = float(user_min)

        if user_max is None:
            vmax = float(np.max(finite_values))
        else:
            vmax = float(user_max)

        inner_pad = (x1 - x0) * 0.08
        lane_min = x0 + inner_pad
        lane_max = x1 - inner_pad

        if abs(vmax - vmin) < 1e-12:
            x_center = (lane_min + lane_max) / 2.0
            result = np.full(values.shape, x_center, dtype=float)
            result[~finite_mask] = np.nan
            return result

        normalized = (values - vmin) / (vmax - vmin)
        x_values = lane_min + normalized * (lane_max - lane_min)
        x_values[~finite_mask] = np.nan
        return x_values

    def _draw_hover_interval(self):
        tc = self.track_canvas

        if tc._hover_interval is None:
            return

        intervals = tc.lithology_manager.get_intervals()

        if not (0 <= tc._hover_interval < len(intervals)):
            return

        interval = intervals[tc._hover_interval]

        tc.ax_lith.add_patch(
            Rectangle(
                (0.08, interval.top_tvdrkb),
                0.84,
                interval.base_tvdrkb - interval.top_tvdrkb,
                fill=False,
                edgecolor="yellow",
                linewidth=1.8,
            )
        )

    def _draw_cursor_line(self):
        tc = self.track_canvas

        if tc._cursor_depth is None:
            return

        cursor_xmax = self._get_dynamic_xmax() - 0.05

        tc.ax_lith.hlines(
            tc._cursor_depth,
            0.02,
            cursor_xmax,
            colors="gray",
            linewidth=1.0,
            linestyles=":",
        )

    def _draw_hover_boundary(self):
        tc = self.track_canvas

        boundary = tc._dragging_boundary or tc._hover_boundary
        if boundary is None:
            return

        if boundary["kind"] == "shared":
            upper_index = boundary["upper_index"]
            if 0 <= upper_index < len(tc.lithology_manager.intervals):
                depth = tc.lithology_manager.intervals[upper_index].base_tvdrkb
            else:
                depth = boundary["depth"]
        else:
            depth = boundary["depth"]
            index = boundary["index"]
            kind = boundary["kind"]

            if 0 <= index < len(tc.lithology_manager.intervals):
                interval = tc.lithology_manager.intervals[index]
                depth = interval.top_tvdrkb if kind == "top" else interval.base_tvdrkb

        tc.ax_lith.hlines(
            depth,
            0.05,
            0.95,
            colors="red",
            linewidth=2.5,
        )

    def _draw_formations(self):
        tc = self.track_canvas

        if not tc.formation_manager:
            return

        for unit in getattr(tc.formation_manager, "units", []):
            tc.ax_lith.hlines(
                unit.top_tvdrkb,
                0,
                1,
                colors="blue",
                linestyles="--",
            )

        for group in getattr(tc.formation_manager, "groups", []):
            tc.ax_lith.hlines(
                group.top_tvdrkb,
                0,
                1,
                colors="black",
                linewidth=2,
            )

    def _draw_formation_labels(self):
        tc = self.track_canvas

        if not tc._show_formation_labels or not tc.formation_manager:
            return

        span = tc.depth_base - tc.depth_top
        min_vertical_gap = max(5.0, span * 0.02)
        last_label_depth = None

        label_items = []

        for group in getattr(tc.formation_manager, "groups", []):
            label = (
                getattr(group, "name", None)
                or getattr(group, "group_name", None)
                or "Group"
            )
            label_items.append(("group", label, group.top_tvdrkb))

        for unit in getattr(tc.formation_manager, "units", []):
            label = (
                getattr(unit, "name", None)
                or getattr(unit, "unit_name", None)
                or "Unit"
            )
            label_items.append(("unit", label, unit.top_tvdrkb))

        label_items.sort(key=lambda item: item[2])

        x_position = self._get_dynamic_xmax() - 0.23
        x_position_unit = self._get_dynamic_xmax() - 0.15

        for kind, label, depth in label_items:
            if (
                last_label_depth is not None
                and abs(depth - last_label_depth) < min_vertical_gap
            ):
                continue

            tc.ax_lith.text(
                x_position if kind == "group" else x_position_unit,
                depth,
                label,
                va="center",
                ha="left",
                fontsize=8,
                fontweight="bold" if kind == "group" else "normal",
                clip_on=False,
            )
            last_label_depth = depth