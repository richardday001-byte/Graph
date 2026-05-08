from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec
from matplotlib.patches import Rectangle, Patch
import numpy as np
import pandas as pd

from .database import load_curve_points_for_plot, load_datum, load_latest_survey, load_project_metadata, load_table
from .units import DatumSettings, clean_depth_type, convert_depth_value, convert_interval_depths

LITHOLOGY_STYLE = {
    "Sandstone": ("#F4D03F", "...."),
    "Sand": ("#F4D03F", "...."),
    "Siltstone": ("#D5DBDB", "---"),
    "Claystone": ("#6FA8DC", ""),
    "Shale": ("#5DADE2", ""),
    "Marl": ("#BFC9CA", "xx"),
    "Limestone": ("#D7DBDD", "++"),
    "Chalk": ("#FDFEFE", "oo"),
    "Dolomite": ("#D2B4DE", "//"),
    "Coal": ("#111111", ""),
    "Basement": ("#AAB7B8", "//"),
}

FORMATION_COLORS = [
    "#EEF3F8",
    "#F7F2E8",
    "#EDF7ED",
    "#F7EDED",
    "#F1EEF7",
    "#F7F7ED",
]


@dataclass
class PlotConfig:
    depth_basis: str = "TVDRKB"
    display_unit: str = "sg"
    top_depth: float | None = None
    base_depth: float | None = None
    x_min: float | None = None
    x_max: float | None = None
    show_formations: bool = True
    show_lithology: bool = True
    show_lithology_labels: bool = False
    show_lithology_legend: bool = True
    show_casing: bool = True
    show_inclination: bool = True
    show_legend: bool = True
    show_minor_grid: bool = False
    style_preset: str = "Publication"
    plot_template: str = "Research pressure window"
    title: str = ""
    subtitle: str = ""
    logo_path: str | None = None
    figsize: tuple[float, float] = (11.7, 8.3)
    legend_position: str = "Outside right"
    legend_columns: int = 1
    legend_font_size: float = 7.0
    legend_frame: bool = True
    legend_alpha: float = 0.92
    legend_x: float = 0.98
    legend_y: float = 0.98


def _is_blank(value: Any) -> bool:
    """True for None/NaN/blank values coming from Excel, Streamlit tables or SQLite."""
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except Exception:
        pass
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "null", "na", "n/a"}


def _safe_color(color: Any, fallback: str) -> str:
    """Return a Matplotlib-safe colour. Invalid imported values fall back cleanly."""
    if _is_blank(color):
        return fallback if mcolors.is_color_like(fallback) else "#DDDDDD"
    text = str(color).strip()
    if mcolors.is_color_like(text):
        return text
    return fallback if mcolors.is_color_like(fallback) else "#DDDDDD"


def _safe_hatch(hatch: Any, fallback: str = "") -> str:
    """Return a valid Matplotlib hatch string.

    Excel blanks often arrive as NaN floats. User-edited tables can also leave
    numbers such as 0/1 in the hatch field. Matplotlib expects a string made
    only from hatch characters; passing floats causes "'float' object is not
    iterable" and invalid strings can stop rendering in some Matplotlib builds.
    """
    candidate = fallback if _is_blank(hatch) else hatch
    if _is_blank(candidate):
        return ""
    text = str(candidate).strip()
    allowed = set(r"/\|-+xXoO.*")
    if not text or any(ch not in allowed for ch in text):
        return ""
    return text


def _add_rect_safe(ax, xy, width: float, height: float, *, facecolor: Any, edgecolor: str = "#555555",
                   linewidth: float = 0.35, hatch: Any = "") -> None:
    """Add a rectangle defensively so one bad style value cannot kill the whole plot."""
    color = _safe_color(facecolor, "#DDDDDD")
    safe_hatch = _safe_hatch(hatch)
    try:
        ax.add_patch(Rectangle(xy, width, height, facecolor=color, hatch=safe_hatch, edgecolor=edgecolor, linewidth=linewidth))
    except TypeError:
        # Last-resort guard for the original "float object is not iterable" failure.
        ax.add_patch(Rectangle(xy, width, height, facecolor=color, edgecolor=edgecolor, linewidth=linewidth))
    except Exception:
        ax.add_patch(Rectangle(xy, width, height, facecolor="#DDDDDD", edgecolor=edgecolor, linewidth=linewidth))


def _depth_col(depth_basis: str) -> str:
    basis = clean_depth_type(depth_basis)
    if basis == "MD":
        return "md_m"
    if basis == "TVDSS" or basis == "TVDMSL":
        return "tvdss_m"
    return "tvdrkb_m"


def _line_style(style: str) -> str:
    mapping = {
        "solid": "-",
        "dashed": "--",
        "dotted": ":",
        "dashdot": "-.",
        "--": "--",
        ":": ":",
        "-.": "-.",
        "-": "-",
    }
    return mapping.get(str(style).lower(), "-")



INTERNAL_TEMPLATE_NAMES = [
    "Template A - PPFG Well Plan",
    "Template A2 - Casing Seat / Well Architecture",
    "Template B - PP Prediction Review",
    "Template C - 1D MEM / WBS Full Track",
    "Template D - Safe MW Window",
    "Template G - MPD/ECD Operational Window",
    "Template H - Journal/SPE Clean Figure",
    "Internal Dense PPFG Report",
    "Management Summary",
    "Research pressure window",
    "Mud-weight window shaded",
    "Wellbore-stability window",
    "Classic dense well-planning",
    "Curve comparison only",
]


def _template_settings(template: str) -> dict[str, Any]:
    """Return plotting behaviour for common PP/WBS figure styles.

    Templates are intentionally generic. They are derived from common PPFG,
    1D MEM/WBS, journal/SPE and operational plot conventions rather than
    copied from any single published figure.
    """
    name = str(template or "Template A - PPFG Well Plan")
    settings = {
        "track_widths": {"formations": 0.9, "lithology": 0.8, "pressure": 4.4, "casing": 0.9, "inclination": 1.0},
        "pressure_title": "Pressure / Stress",
        "legend_loc": "right",
        "shade_window": False,
        "clean_grid": True,
        "dense_minor_grid": False,
        "line_hierarchy": True,
    }

    # New internal template library.
    if name == "Template A - PPFG Well Plan":
        settings.update({
            "track_widths": {"formations": 0.9, "lithology": 0.7, "pressure": 4.8, "casing": 0.85, "inclination": 0.9},
            "pressure_title": "PPFG well-plan window",
            "legend_loc": "right",
            "shade_window": True,
        })
    elif name == "Template A2 - Casing Seat / Well Architecture":
        settings.update({
            "track_widths": {"formations": 1.0, "pressure": 4.8, "casing": 1.35, "inclination": 0.85},
            "pressure_title": "Casing-seat / well-architecture window",
            "legend_loc": "right",
            "shade_window": True,
        })
    elif name == "Template B - PP Prediction Review":
        settings.update({
            "track_widths": {"formations": 0.9, "lithology": 0.75, "pressure": 5.2},
            "pressure_title": "Pore-pressure prediction review",
            "legend_loc": "inside",
            "shade_window": False,
        })
    elif name == "Template C - 1D MEM / WBS Full Track":
        settings.update({
            "track_widths": {"formations": 1.0, "lithology": 0.85, "pressure": 4.6, "casing": 0.95, "inclination": 1.05},
            "pressure_title": "1D MEM / WBS full-track review",
            "legend_loc": "right",
            "shade_window": True,
            "dense_minor_grid": True,
            "clean_grid": False,
        })
    elif name == "Template D - Safe MW Window":
        settings.update({
            "track_widths": {"formations": 0.85, "pressure": 5.4, "casing": 0.9},
            "pressure_title": "Safe mud-weight window",
            "legend_loc": "right",
            "shade_window": True,
        })
    elif name == "Template G - MPD/ECD Operational Window":
        settings.update({
            "track_widths": {"formations": 0.8, "pressure": 5.0, "casing": 0.9, "inclination": 0.9},
            "pressure_title": "MPD / ECD operational window",
            "legend_loc": "right",
            "shade_window": True,
            "dense_minor_grid": True,
        })
    elif name == "Template H - Journal/SPE Clean Figure":
        settings.update({
            "track_widths": {"formations": 0.8, "pressure": 5.6},
            "pressure_title": "PP / FG summary",
            "legend_loc": "inside",
            "shade_window": False,
            "clean_grid": True,
        })
    elif name == "Internal Dense PPFG Report":
        settings.update({
            "track_widths": {"formations": 0.9, "lithology": 0.8, "pressure": 4.4, "casing": 0.9, "inclination": 1.0},
            "pressure_title": "Internal PPFG / WBS review",
            "legend_loc": "right",
            "shade_window": True,
            "dense_minor_grid": True,
            "clean_grid": False,
        })
    elif name == "Management Summary":
        settings.update({
            "track_widths": {"formations": 0.8, "pressure": 5.2, "casing": 0.85},
            "pressure_title": "Recommended drilling window",
            "legend_loc": "inside",
            "shade_window": True,
        })

    # Legacy names retained so old projects still render.
    elif name == "Research pressure window":
        settings.update({"pressure_title": "PP / SHMIN / FG / OBG", "legend_loc": "bottom", "shade_window": False})
    elif name == "Mud-weight window shaded":
        settings.update({"pressure_title": "Mud-weight window", "legend_loc": "right", "shade_window": True})
    elif name == "Wellbore-stability window":
        settings.update({"pressure_title": "Wellbore-stability / safe mud window", "legend_loc": "right", "shade_window": True})
    elif name == "Classic dense well-planning":
        settings.update({"pressure_title": "Pressure prognosis", "legend_loc": "inside", "dense_minor_grid": True, "clean_grid": False})
    elif name == "Curve comparison only":
        settings.update({"track_widths": {"pressure": 5.0, "inclination": 1.0}, "pressure_title": "Curve comparison", "legend_loc": "bottom"})
    return settings


def _draw_logo(fig: Figure, logo_path: str | None) -> None:
    if not logo_path:
        return
    path = Path(str(logo_path))
    if not path.exists():
        return
    try:
        import matplotlib.image as mpimg
        img = mpimg.imread(str(path))
        ax_logo = fig.add_axes([0.82, 0.943, 0.14, 0.045], anchor="NE", zorder=20)
        ax_logo.imshow(img)
        ax_logo.axis("off")
    except Exception:
        # Logo failures should never prevent the technical plot exporting.
        return


def _shade_pressure_window(ax, plot_curves: pd.DataFrame, ycol: str, value_col: str, top: float, base: float) -> None:
    """Shade the approximate PP-to-FG window using representative expected curves if available."""
    if plot_curves.empty or "curve_type" not in plot_curves.columns:
        return

    def pick_curve(curve_type: str) -> pd.DataFrame | None:
        candidates = plot_curves[plot_curves["curve_type"].astype(str).str.upper().eq(curve_type.upper())]
        if candidates.empty:
            return None
        expected = candidates[candidates["scenario"].astype(str).str.contains("Expected|Base|User", case=False, na=False)]
        source = expected if not expected.empty else candidates
        first_name = source["curve_name"].dropna().iloc[0]
        out = source[source["curve_name"].eq(first_name)].dropna(subset=[ycol, value_col]).sort_values(ycol)
        return out if len(out) >= 2 else None

    pp = pick_curve("PP")
    fg = pick_curve("FG")
    if pp is None or fg is None:
        return
    y_min = max(float(pp[ycol].min()), float(fg[ycol].min()), top)
    y_max = min(float(pp[ycol].max()), float(fg[ycol].max()), base)
    if y_max <= y_min:
        return
    ygrid = np.linspace(y_min, y_max, 400)
    pp_x = np.interp(ygrid, pp[ycol].to_numpy(dtype=float), pp[value_col].to_numpy(dtype=float))
    fg_x = np.interp(ygrid, fg[ycol].to_numpy(dtype=float), fg[value_col].to_numpy(dtype=float))
    ax.fill_betweenx(ygrid, pp_x, fg_x, alpha=0.10, linewidth=0, label="Approx. mud window")

def _configure_depth_axis(ax, top: float, base: float, ylabel: str | None = None, show_ylabel: bool = True) -> None:
    ax.set_ylim(base, top)
    if show_ylabel:
        ax.set_ylabel(ylabel or "Depth (m)")
    else:
        ax.set_ylabel("")
    ax.tick_params(axis="y", labelsize=8)


def _draw_formations(ax, formations: pd.DataFrame, datum: DatumSettings, cfg: PlotConfig, top: float, base: float) -> None:
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    ax.set_title("Formation", fontsize=9, pad=6)
    ax.grid(False)
    if formations.empty:
        ax.text(0.5, 0.5, "No\nformations", ha="center", va="center", transform=ax.transAxes, fontsize=8)
        return
    formations = formations.sort_values(["top_depth", "base_depth"]).reset_index(drop=True)
    for i, row in formations.iterrows():
        y0, y1 = convert_interval_depths(row["top_depth"], row["base_depth"], row.get("depth_type", "TVDRKB"), cfg.depth_basis, datum)
        if np.isnan(y0) or np.isnan(y1) or y1 < top or y0 > base:
            continue
        color = _safe_color(row.get("color"), FORMATION_COLORS[i % len(FORMATION_COLORS)])
        _add_rect_safe(ax, (0, y0), 1, y1 - y0, facecolor=color, edgecolor="#555555", linewidth=0.4)
        label = row.get("display_label") or row.get("name", "")
        if abs(y1 - y0) > (base - top) * 0.015:
            ax.text(0.5, (y0 + y1) / 2, str(label), ha="center", va="center", fontsize=7, clip_on=True)


def _draw_lithology(ax, lithology: pd.DataFrame, datum: DatumSettings, cfg: PlotConfig, top: float, base: float) -> tuple[list[Patch], list[str]]:
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    ax.set_title("Lithology", fontsize=9, pad=6)
    ax.grid(False)
    if lithology.empty:
        ax.text(0.5, 0.5, "No\nlithology", ha="center", va="center", transform=ax.transAxes, fontsize=8)
        return [], []
    lithology = lithology.sort_values(["top_depth", "base_depth"]).reset_index(drop=True)
    legend_styles: dict[str, tuple[str, str]] = {}
    for _, row in lithology.iterrows():
        y0, y1 = convert_interval_depths(row["top_depth"], row["base_depth"], row.get("depth_type", "TVDRKB"), cfg.depth_basis, datum)
        if np.isnan(y0) or np.isnan(y1) or y1 < top or y0 > base:
            continue
        lith_name = str(row.get("lithology", ""))
        fallback_color, fallback_hatch = LITHOLOGY_STYLE.get(lith_name, ("#EAECEE", ""))
        color = _safe_color(row.get("color"), fallback_color)
        hatch = _safe_hatch(row.get("hatch"), fallback_hatch)
        _add_rect_safe(ax, (0, y0), 1, y1 - y0, facecolor=color, hatch=hatch, edgecolor="#555555", linewidth=0.35)
        legend_styles.setdefault(lith_name or "Lithology", (color, hatch))
        # Text labels inside the lithology column are off by default because narrow tracks become unreadable.
        if getattr(cfg, "show_lithology_labels", False) and abs(y1 - y0) > (base - top) * 0.025:
            text_color = "white" if str(color).lower() in {"#111111", "black"} else "black"
            ax.text(0.5, (y0 + y1) / 2, lith_name, ha="center", va="center", fontsize=6.5, clip_on=True, color=text_color)
    handles = [Patch(facecolor=_safe_color(color, "#DDDDDD"), hatch=_safe_hatch(hatch), edgecolor="#555555", label=name) for name, (color, hatch) in legend_styles.items()]
    labels = list(legend_styles.keys())
    return handles, labels

def _draw_casing(ax, casing: pd.DataFrame, datum: DatumSettings, cfg: PlotConfig, top: float, base: float) -> None:
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    ax.set_title("Casing", fontsize=9, pad=6)
    ax.grid(False)
    if casing.empty:
        ax.text(0.5, 0.5, "No\ncasing", ha="center", va="center", transform=ax.transAxes, fontsize=8)
        return
    casing = casing.sort_values("shoe_depth").reset_index(drop=True)
    xs = np.linspace(0.2, 0.8, max(1, len(casing)))
    for idx, row in casing.iterrows():
        y0, y1 = convert_interval_depths(row["top_depth"], row["shoe_depth"], row.get("depth_type", "TVDRKB"), cfg.depth_basis, datum)
        x = xs[min(idx, len(xs) - 1)]
        ax.plot([x, x], [max(y0, top), min(y1, base)], color="#222222", linewidth=1.5)
        ax.plot([x - 0.08, x + 0.08], [y1, y1], color="#222222", linewidth=1.3)
        label = row.get("label") or row.get("casing_size") or row.get("item")
        if top <= y1 <= base:
            ax.text(x + 0.06, y1, str(label), fontsize=6.5, va="center", ha="left", rotation=0, clip_on=True)


def _draw_inclination(ax, survey: pd.DataFrame, cfg: PlotConfig, top: float, base: float) -> None:
    ax.set_title("Inc. (°)", fontsize=9, pad=6)
    ax.set_xlim(0, 90)
    ax.set_xticks([0, 30, 60, 90])
    ax.tick_params(axis="x", labelsize=7)
    ax.grid(True, axis="x", color="#dddddd", linewidth=0.5)
    if survey.empty or "inc_deg" not in survey.columns:
        ax.text(0.5, 0.5, "No\nsurvey", ha="center", va="center", transform=ax.transAxes, fontsize=8)
        return
    ycol = _depth_col(cfg.depth_basis)
    if ycol not in survey.columns:
        ycol = "tvdrkb_m"
    plot_df = survey.dropna(subset=["inc_deg", ycol]).sort_values(ycol)
    plot_df = plot_df[(plot_df[ycol] >= top) & (plot_df[ycol] <= base)]
    if plot_df.empty:
        return
    ax.plot(plot_df["inc_deg"], plot_df[ycol], color="#222222", linewidth=1.1)


def build_well_plot(conn, cfg: PlotConfig) -> Figure:
    datum = load_datum(conn)
    metadata = load_project_metadata(conn)
    curves = load_curve_points_for_plot(conn)
    formations = load_table(conn, "formations")
    lithology = load_table(conn, "lithology_intervals")
    casing = load_table(conn, "casing_design")
    survey = load_latest_survey(conn)

    ycol = _depth_col(cfg.depth_basis)
    available_depths = []
    for df, col in [(curves, ycol), (survey, ycol)]:
        if df is not None and not df.empty and col in df.columns:
            vals = pd.to_numeric(df[col], errors="coerce").dropna()
            if not vals.empty:
                available_depths.extend([float(vals.min()), float(vals.max())])
    for df in [formations, lithology]:
        if df is not None and not df.empty:
            for _, r in df.iterrows():
                t, b = convert_interval_depths(r["top_depth"], r["base_depth"], r.get("depth_type", "TVDRKB"), cfg.depth_basis, datum)
                if not np.isnan(t) and not np.isnan(b):
                    available_depths.extend([t, b])
    for df in [casing]:
        if df is not None and not df.empty:
            for _, r in df.iterrows():
                t = convert_depth_value(r["top_depth"], r.get("depth_type", "TVDRKB"), cfg.depth_basis, datum)
                b = convert_depth_value(r["shoe_depth"], r.get("depth_type", "TVDRKB"), cfg.depth_basis, datum)
                if not np.isnan(t) and not np.isnan(b):
                    available_depths.extend([t, b])

    if not available_depths:
        top, base = 0.0, 4200.0
    else:
        top = float(cfg.top_depth) if cfg.top_depth is not None else float(np.nanmin(available_depths))
        base = float(cfg.base_depth) if cfg.base_depth is not None else float(np.nanmax(available_depths))
        if base <= top:
            base = top + 100.0

    template = _template_settings(cfg.plot_template)
    template_widths = template["track_widths"]
    tracks = []
    widths = []
    if cfg.show_formations and "formations" in template_widths:
        tracks.append("formations")
        widths.append(template_widths.get("formations", 0.9))
    if cfg.show_lithology and "lithology" in template_widths:
        tracks.append("lithology")
        widths.append(template_widths.get("lithology", 0.8))
    tracks.append("pressure")
    widths.append(template_widths.get("pressure", 4.4))
    if cfg.show_casing and "casing" in template_widths:
        tracks.append("casing")
        widths.append(template_widths.get("casing", 0.9))
    if cfg.show_inclination and "inclination" in template_widths:
        tracks.append("inclination")
        widths.append(template_widths.get("inclination", 1.0))

    if cfg.style_preset == "PowerPoint":
        figsize = (12.5, 7.2)
    elif cfg.style_preset == "Tall report":
        figsize = (9.5, 12.0)
    elif cfg.style_preset == "A4 portrait":
        figsize = (8.27, 11.69)
    elif cfg.style_preset == "A3 landscape":
        figsize = (16.5, 11.7)
    else:
        figsize = cfg.figsize

    fig = plt.figure(figsize=figsize, constrained_layout=False)
    gs = GridSpec(1, len(tracks), width_ratios=widths, wspace=0.05, figure=fig)
    axes = {name: fig.add_subplot(gs[0, i]) for i, name in enumerate(tracks)}

    for idx, ax in enumerate(axes.values()):
        _configure_depth_axis(ax, top, base, ylabel=f"{clean_depth_type(cfg.depth_basis)} (m)", show_ylabel=(idx == 0))
        if idx > 0:
            ax.tick_params(labelleft=False)
        ax.spines["top"].set_visible(True)
        ax.spines["right"].set_visible(True)
        ax.spines["left"].set_linewidth(0.6)
        ax.spines["right"].set_linewidth(0.6)
        ax.spines["bottom"].set_linewidth(0.6)
        ax.spines["top"].set_linewidth(0.6)

    if "formations" in axes:
        _draw_formations(axes["formations"], formations, datum, cfg, top, base)
    lithology_handles, lithology_labels = [], []
    if "lithology" in axes:
        lithology_handles, lithology_labels = _draw_lithology(axes["lithology"], lithology, datum, cfg, top, base)
    if "casing" in axes:
        _draw_casing(axes["casing"], casing, datum, cfg, top, base)
    if "inclination" in axes:
        _draw_inclination(axes["inclination"], survey, cfg, top, base)

    axp = axes["pressure"]
    axp.set_title(f"{template['pressure_title']} ({cfg.display_unit})", fontsize=9, pad=6)
    major_color = "#d0d0d0" if template.get("clean_grid", True) else "#a8a8a8"
    major_width = 0.45 if template.get("clean_grid", True) else 0.60
    axp.grid(True, which="major", color=major_color, linewidth=major_width)
    if cfg.show_minor_grid or template.get("dense_minor_grid", False):
        axp.minorticks_on()
        axp.grid(True, which="minor", color="#eeeeee", linewidth=0.25)
    value_col = "value_sg" if cfg.display_unit.lower() == "sg" else "value_bar"
    if cfg.x_min is not None and cfg.x_max is not None and cfg.x_max > cfg.x_min:
        axp.set_xlim(cfg.x_min, cfg.x_max)
    else:
        if cfg.display_unit.lower() == "sg":
            axp.set_xlim(0.4, 2.4)
    axp.set_xlabel("Equivalent mud weight (SG)" if cfg.display_unit.lower() == "sg" else "Pressure (bar)", fontsize=8)

    handles = []
    labels = []
    if curves is not None and not curves.empty:
        plot_curves = curves.dropna(subset=[ycol, value_col]).copy()
        plot_curves = plot_curves[(plot_curves[ycol] >= top) & (plot_curves[ycol] <= base)]
        if template.get("shade_window", False):
            _shade_pressure_window(axp, plot_curves, ycol, value_col, top, base)
        for curve_name, group in plot_curves.groupby("curve_name", sort=False):
            group = group.sort_values(ycol)
            first = group.iloc[0]
            # For internal/report templates, keep the main engineering curves visually dominant.
            curve_type = str(first.get("curve_type", "Custom")).upper()
            base_width = float(first.get("line_width", 1.2) or 1.2)
            if template.get("line_hierarchy", True) and curve_type in {"PP", "FG", "SHMIN", "OBG", "SFG"}:
                base_width = max(base_width, 1.45)
            line, = axp.plot(
                group[value_col],
                group[ycol],
                linestyle=_line_style(first.get("line_style", "solid")),
                linewidth=base_width,
                color=_safe_color(first.get("color"), "#666666"),
                label=str(first.get("display_name") or curve_name),
            )
            handles.append(line)
            labels.append(str(first.get("display_name") or curve_name))
    else:
        axp.text(0.5, 0.5, "No pressure/stress curves imported", ha="center", va="center", transform=axp.transAxes, fontsize=9)

    # Seabed reference line when in TVDRKB/TVDSS display.
    if clean_depth_type(cfg.depth_basis) in {"TVDRKB", "TVDSS", "TVDMSL"}:
        seabed = datum.resolved_seabed_tvd_rkb()
        seabed_y = convert_depth_value(seabed, "TVDRKB", cfg.depth_basis, datum)
        if top <= seabed_y <= base:
            for ax in axes.values():
                ax.axhline(seabed_y, color="#777777", linewidth=0.5, linestyle="--")
            axp.text(axp.get_xlim()[0], seabed_y, " Seabed", va="bottom", ha="left", fontsize=6.5, color="#555555")

    title = cfg.title or metadata.get("well_name") or metadata.get("project_name") or "WellPlot Studio"
    fig.suptitle(str(title), fontsize=12, fontweight="bold", y=0.985)
    if cfg.subtitle:
        fig.text(0.5, 0.955, str(cfg.subtitle), ha="center", va="top", fontsize=8)
    _draw_logo(fig, cfg.logo_path)

    if cfg.show_legend and handles:
        # Legend placement is user-controlled because engineering plots can have many channels.
        # Use outside-right for crowded plots, inside/floating for publication figures, or hide it.
        template_default = template.get("legend_loc", "bottom")
        position = str(getattr(cfg, "legend_position", "Outside right") or "Outside right")
        if position == "Template default":
            if template_default == "right":
                position = "Outside right"
            elif template_default == "inside":
                position = "Inside upper right"
            else:
                position = "Outside bottom"

        ncol = int(getattr(cfg, "legend_columns", 1) or 1)
        if ncol <= 0:
            ncol = min(5, max(1, len(handles)))
        fontsize = float(getattr(cfg, "legend_font_size", 7.0) or 7.0)
        frameon = bool(getattr(cfg, "legend_frame", True))
        framealpha = float(getattr(cfg, "legend_alpha", 0.92) or 0.92)
        top_adjust = 0.93 if cfg.subtitle else 0.94

        if position == "Outside right":
            fig.legend(
                handles, labels, loc="center left", bbox_to_anchor=(0.986, 0.5),
                ncol=ncol, fontsize=fontsize, frameon=frameon, framealpha=framealpha
            )
            fig.subplots_adjust(left=0.055, right=0.80 if ncol == 1 else 0.76, top=top_adjust, bottom=0.07)
        elif position == "Outside bottom":
            import math
            rows = max(1, math.ceil(len(handles) / max(1, ncol)))
            bottom = min(0.24, 0.075 + rows * 0.026)
            fig.legend(
                handles, labels, loc="lower center", bbox_to_anchor=(0.5, 0.012),
                ncol=ncol, fontsize=fontsize, frameon=frameon, framealpha=framealpha
            )
            fig.subplots_adjust(left=0.055, right=0.985, top=top_adjust, bottom=bottom)
        else:
            loc_map = {
                "Inside upper right": "upper right",
                "Inside upper left": "upper left",
                "Inside lower right": "lower right",
                "Inside lower left": "lower left",
                "Inside centre right": "center right",
                "Inside centre left": "center left",
            }
            if position == "Floating custom":
                legend = axp.legend(
                    handles, labels, loc="center",
                    bbox_to_anchor=(float(getattr(cfg, "legend_x", 0.98)), float(getattr(cfg, "legend_y", 0.98))),
                    bbox_transform=axp.transAxes, ncol=ncol, fontsize=fontsize,
                    frameon=frameon, framealpha=framealpha
                )
            else:
                legend = axp.legend(
                    handles, labels, loc=loc_map.get(position, "upper right"),
                    ncol=ncol, fontsize=fontsize, frameon=frameon, framealpha=framealpha
                )
            if legend is not None:
                legend.set_zorder(50)
            fig.subplots_adjust(left=0.055, right=0.985, top=top_adjust, bottom=0.07)
    else:
        fig.subplots_adjust(left=0.055, right=0.985, top=0.93 if cfg.subtitle else 0.94, bottom=0.07)
    # Separate lithology legend. The lithology track itself stays clean; this prevents stacked interval names
    # from becoming unreadable in narrow report-style columns.
    if getattr(cfg, "show_lithology_legend", True) and lithology_handles:
        # Put the lithology legend in a small separate box. Curve legends remain controlled independently.
        try:
            n_lith = min(4, max(1, len(lithology_handles)))
            fig.legend(
                lithology_handles,
                lithology_labels,
                title="Lithology",
                loc="lower left",
                bbox_to_anchor=(0.055, 0.008),
                ncol=n_lith,
                fontsize=6.2,
                title_fontsize=6.5,
                frameon=True,
                framealpha=0.92,
            )
        except Exception:
            pass

    return fig


def figure_to_bytes(fig: Figure, file_format: str = "png", dpi: int = 300) -> bytes:
    import io

    buffer = io.BytesIO()
    if file_format.lower() in {"svg", "pdf"}:
        fig.savefig(buffer, format=file_format.lower(), bbox_inches="tight")
    else:
        fig.savefig(buffer, format=file_format.lower(), dpi=dpi, bbox_inches="tight", facecolor="white")
    return buffer.getvalue()
