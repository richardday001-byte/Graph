from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import pandas as pd

from .units import clean_depth_type

MIN_THICKNESS = 1e-6

NPD_LITHOLOGY_STYLES: dict[str, dict[str, str]] = {
    "NPD Claystone": {"color": "#7f8c8d", "hatch": "---"},
    "NPD Marl": {"color": "#aab7b8", "hatch": "..."},
    "NPD Limestone": {"color": "#aed6f1", "hatch": "xx"},
    "NPD Sandstone": {"color": "#f4d03f", "hatch": ".."},
    "NPD Siltstone": {"color": "#d2b48c", "hatch": "///"},
    "NPD Tuff": {"color": "#f5b7b1", "hatch": "++"},
    "NPD Tuffaceous Claystone": {"color": "#d98880", "hatch": "--++"},
    "Sandstone": {"color": "#f4d03f", "hatch": ".."},
    "Siltstone": {"color": "#d2b48c", "hatch": "///"},
    "Claystone": {"color": "#7f8c8d", "hatch": "---"},
    "Shale": {"color": "#6f7f80", "hatch": "---"},
    "Marl": {"color": "#aab7b8", "hatch": "..."},
    "Limestone": {"color": "#aed6f1", "hatch": "xx"},
    "Chalk": {"color": "#f7fbff", "hatch": "oo"},
    "Dolomite": {"color": "#c7dff3", "hatch": "++"},
    "Coal": {"color": "#111111", "hatch": ""},
    "Basement": {"color": "#c9c9c9", "hatch": "xx"},
}


@dataclass(slots=True)
class LithInterval:
    lithology: str
    top_depth: float
    base_depth: float
    depth_type: str = "TVDRKB"
    color: str | None = None
    hatch: str | None = None
    source: str | None = None
    sort_order: int = 0

    def normalised(self) -> "LithInterval":
        top = float(self.top_depth)
        base = float(self.base_depth)
        if base < top:
            top, base = base, top
        return LithInterval(
            lithology=str(self.lithology).strip(),
            top_depth=top,
            base_depth=base,
            depth_type=clean_depth_type(self.depth_type),
            color=self.color or default_lithology_style(self.lithology).get("color"),
            hatch=self.hatch if self.hatch is not None else default_lithology_style(self.lithology).get("hatch", ""),
            source=self.source,
            sort_order=int(self.sort_order or 0),
        )

    @property
    def thickness(self) -> float:
        return float(self.base_depth) - float(self.top_depth)

    def to_record(self) -> dict:
        r = self.normalised()
        return {
            "lithology": r.lithology,
            "top_depth": r.top_depth,
            "base_depth": r.base_depth,
            "depth_type": r.depth_type,
            "color": r.color,
            "hatch": r.hatch,
            "source": r.source,
            "sort_order": r.sort_order,
        }


def default_lithology_style(lithology: str | None) -> dict[str, str]:
    name = str(lithology or "").strip()
    if name in NPD_LITHOLOGY_STYLES:
        return NPD_LITHOLOGY_STYLES[name]
    # Try a simple case-insensitive match so "sandstone" receives the same style.
    for key, value in NPD_LITHOLOGY_STYLES.items():
        if key.lower() == name.lower():
            return value
    return {"color": "#dddddd", "hatch": ""}


def _same_style(a: LithInterval, b: LithInterval) -> bool:
    return (
        a.lithology == b.lithology
        and clean_depth_type(a.depth_type) == clean_depth_type(b.depth_type)
        and (a.color or "") == (b.color or "")
        and (a.hatch or "") == (b.hatch or "")
    )


def normalise_lithology_records(records: Iterable[dict], min_thickness: float = MIN_THICKNESS) -> list[dict]:
    intervals: list[LithInterval] = []
    for record in records:
        try:
            interval = LithInterval(
                lithology=record.get("lithology") or record.get("Lithology") or "Lithology",
                top_depth=float(record.get("top_depth") if record.get("top_depth") is not None else record.get("Top_Depth")),
                base_depth=float(record.get("base_depth") if record.get("base_depth") is not None else record.get("Base_Depth")),
                depth_type=record.get("depth_type") or record.get("Depth_Type") or "TVDRKB",
                color=record.get("color") or record.get("Colour") or record.get("Color"),
                hatch=record.get("hatch") or record.get("Hatch"),
                source=record.get("source") or record.get("Source"),
                sort_order=record.get("sort_order") or 0,
            ).normalised()
        except Exception:
            continue
        if interval.thickness > min_thickness:
            intervals.append(interval)
    intervals.sort(key=lambda x: (clean_depth_type(x.depth_type), x.top_depth, x.base_depth))
    return merge_adjacent(intervals, min_thickness=min_thickness)


def merge_adjacent(intervals: list[LithInterval], min_thickness: float = MIN_THICKNESS) -> list[dict]:
    if not intervals:
        return []
    intervals = [i.normalised() for i in intervals if i.normalised().thickness > min_thickness]
    intervals.sort(key=lambda x: (clean_depth_type(x.depth_type), x.top_depth, x.base_depth))
    merged: list[LithInterval] = []
    for cur in intervals:
        if not merged:
            merged.append(cur)
            continue
        prev = merged[-1]
        if _same_style(prev, cur) and abs(prev.base_depth - cur.top_depth) <= min_thickness:
            merged[-1] = LithInterval(
                lithology=prev.lithology,
                top_depth=prev.top_depth,
                base_depth=max(prev.base_depth, cur.base_depth),
                depth_type=prev.depth_type,
                color=prev.color,
                hatch=prev.hatch,
                source=prev.source or cur.source,
                sort_order=prev.sort_order,
            )
        else:
            merged.append(cur)
    return [i.to_record() for i in merged]


def insert_overwrite_interval(records: Iterable[dict], new_interval: LithInterval, min_thickness: float = MIN_THICKNESS) -> list[dict]:
    """Insert a lithology interval using Predict-style overwrite/trim behaviour.

    Existing intervals that overlap the new interval are either trimmed above/below
    it or removed entirely. Adjacent same-lithology intervals are merged at the end.
    """
    new = new_interval.normalised()
    if not new.lithology:
        raise ValueError("Lithology name cannot be blank.")
    if new.thickness <= min_thickness:
        raise ValueError("Base depth must be deeper than top depth.")
    out: list[LithInterval] = []
    for record in normalise_lithology_records(records, min_thickness=min_thickness):
        existing = LithInterval(**record).normalised()
        # Only trim intervals in the same depth basis. Other depth bases are left alone.
        if clean_depth_type(existing.depth_type) != clean_depth_type(new.depth_type):
            out.append(existing)
            continue
        # No overlap.
        if existing.base_depth <= new.top_depth or existing.top_depth >= new.base_depth:
            out.append(existing)
            continue
        # Preserve upper remainder.
        if existing.top_depth < new.top_depth:
            left = LithInterval(
                existing.lithology, existing.top_depth, new.top_depth,
                existing.depth_type, existing.color, existing.hatch, existing.source, existing.sort_order,
            )
            if left.thickness > min_thickness:
                out.append(left)
        # Preserve lower remainder.
        if existing.base_depth > new.base_depth:
            right = LithInterval(
                existing.lithology, new.base_depth, existing.base_depth,
                existing.depth_type, existing.color, existing.hatch, existing.source, existing.sort_order,
            )
            if right.thickness > min_thickness:
                out.append(right)
    out.append(new)
    return merge_adjacent(out, min_thickness=min_thickness)


def delete_interval_at_depth(records: Iterable[dict], depth: float, depth_type: str = "TVDRKB") -> list[dict]:
    depth = float(depth)
    dt = clean_depth_type(depth_type)
    out = []
    removed = False
    for record in normalise_lithology_records(records):
        interval = LithInterval(**record).normalised()
        if not removed and clean_depth_type(interval.depth_type) == dt and interval.top_depth <= depth < interval.base_depth:
            removed = True
            continue
        out.append(interval)
    return merge_adjacent(out)


def split_interval_at_depth(records: Iterable[dict], depth: float, depth_type: str = "TVDRKB") -> list[dict]:
    depth = float(depth)
    dt = clean_depth_type(depth_type)
    out: list[LithInterval] = []
    for record in normalise_lithology_records(records):
        interval = LithInterval(**record).normalised()
        if clean_depth_type(interval.depth_type) == dt and interval.top_depth < depth < interval.base_depth:
            out.append(LithInterval(interval.lithology, interval.top_depth, depth, interval.depth_type, interval.color, interval.hatch, interval.source, interval.sort_order))
            out.append(LithInterval(interval.lithology, depth, interval.base_depth, interval.depth_type, interval.color, interval.hatch, interval.source, interval.sort_order))
        else:
            out.append(interval)
    return merge_adjacent(out)


def dataframe_to_predict_lithology(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["Lithology", "Top", "UMV", "PP", "Q"])
    records = normalise_lithology_records(df.to_dict("records"))
    rows = []
    for record in records:
        rows.append({
            "Lithology": record["lithology"],
            "Top": float(record["top_depth"]),
            "UMV": "N",
            "PP": "0.00 psi/ft",
            "Q": 1,
        })
    return pd.DataFrame(rows, columns=["Lithology", "Top", "UMV", "PP", "Q"])
