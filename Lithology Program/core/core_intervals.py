# core/core_intervals.py

from typing import List, Optional

from core.core_data_models import LithInterval


class LithologyIntervalManager:
    """
    Manages lithology intervals in TVDRKB.

    Guarantees:
    - Intervals are stored in sorted top-to-base order
    - New intervals overwrite overlapping existing intervals
    - No overlapping intervals remain after insertion
    - Adjacent intervals with the same lithology are auto-merged
    """

    def __init__(self):
        self.intervals: List[LithInterval] = []

    # --------------------------------------------------
    # Interval management
    # --------------------------------------------------

    def add_interval(self, interval: LithInterval, min_thickness: float = 1e-6):
        """
        Add a new lithology interval.

        Any existing intervals overlapping the new interval are removed
        or trimmed so that the new interval becomes the visible interval
        over its depth range.
        """
        interval = interval.normalized()

        if interval.thickness <= float(min_thickness):
            return

        new_intervals: List[LithInterval] = []

        for existing in self.intervals:
            # No overlap: existing fully above or fully below new interval
            if (
                existing.base_tvdrkb <= interval.top_tvdrkb or
                existing.top_tvdrkb >= interval.base_tvdrkb
            ):
                new_intervals.append(existing)
                continue

            # Overlap: preserve any left-side remainder
            if existing.top_tvdrkb < interval.top_tvdrkb:
                left_piece = LithInterval(
                    existing.top_tvdrkb,
                    interval.top_tvdrkb,
                    existing.lithology,
                )
                if left_piece.thickness > min_thickness:
                    new_intervals.append(left_piece)

            # Overlap: preserve any right-side remainder
            if existing.base_tvdrkb > interval.base_tvdrkb:
                right_piece = LithInterval(
                    interval.base_tvdrkb,
                    existing.base_tvdrkb,
                    existing.lithology,
                )
                if right_piece.thickness > min_thickness:
                    new_intervals.append(right_piece)

        new_intervals.append(interval)
        self.intervals = self._merge_adjacent_intervals(
            self._sort_intervals(new_intervals),
            tol=min_thickness,
        )

    def delete_interval_at_depth(self, depth: float) -> bool:
        """
        Delete the interval that contains the given depth.

        Uses half-open interval logic:
            [top, base)

        This avoids ambiguity at shared boundaries.

        Returns
        -------
        bool
            True if an interval was deleted, False otherwise.
        """
        index = self.find_interval_index_at_depth(depth)
        if index is None:
            return False

        del self.intervals[index]
        return True

    def clear(self):
        """Remove all lithology intervals."""
        self.intervals.clear()

    # --------------------------------------------------
    # Query helpers
    # --------------------------------------------------

    def _sort_intervals(self, intervals: List[LithInterval]) -> List[LithInterval]:
        return sorted(intervals, key=lambda i: i.top_tvdrkb)

    def _merge_adjacent_intervals(
        self,
        intervals: List[LithInterval],
        tol: float = 1e-6,
    ) -> List[LithInterval]:
        """
        Merge touching adjacent intervals that have the same lithology.
        """
        if not intervals:
            return []

        merged: List[LithInterval] = [intervals[0]]

        for current in intervals[1:]:
            previous = merged[-1]

            same_lithology = previous.lithology == current.lithology
            touching = abs(previous.base_tvdrkb - current.top_tvdrkb) <= tol

            if same_lithology and touching:
                merged[-1] = LithInterval(
                    previous.top_tvdrkb,
                    max(previous.base_tvdrkb, current.base_tvdrkb),
                    previous.lithology,
                )
            else:
                merged.append(current)

        return merged

    def get_intervals(self) -> List[LithInterval]:
        """Return intervals sorted top-to-base."""
        return self._sort_intervals(self.intervals)

    def find_interval_index_at_depth(self, depth: float) -> Optional[int]:
        """
        Return the index of the interval containing the given depth,
        or None if no interval contains it.

        Uses half-open interval logic:
            [top, base)
        """
        depth = float(depth)

        for index, interval in enumerate(self.intervals):
            if interval.top_tvdrkb <= depth < interval.base_tvdrkb:
                return index

        return None

    def find_interval_at_depth(self, depth: float) -> Optional[LithInterval]:
        """
        Return the interval containing the given depth,
        or None if no interval contains it.
        """
        index = self.find_interval_index_at_depth(depth)
        if index is None:
            return None
        return self.intervals[index]

    def get_neighbors(self, index: int):
        """
        Return (previous_interval, next_interval) for a given interval index.
        Missing neighbors are returned as None.
        """
        previous_interval = self.intervals[index - 1] if index > 0 else None
        next_interval = (
            self.intervals[index + 1]
            if index < len(self.intervals) - 1
            else None
        )
        return previous_interval, next_interval

    # --------------------------------------------------
    # Predict export logic
    # --------------------------------------------------

    def get_predict_rows(self):
        """
        Convert intervals to Predict Tab-3 rows.

        Returns
        -------
        List[dict]
            Each row contains:
            Lithology, Top, UMV, PP, Q
        """
        return [
            {
                "Lithology": interval.lithology,
                "Top": interval.top_tvdrkb,
                "UMV": "N",
                "PP": "0.00 psi/ft",
                "Q": 1,
            }
            for interval in self.get_intervals()
        ]

    # --------------------------------------------------
    # Validation / debugging
    # --------------------------------------------------

    def validate_no_overlaps(self) -> bool:
        """
        Return True if no intervals overlap.
        """
        intervals = self.get_intervals()
        for i in range(len(intervals) - 1):
            if intervals[i].base_tvdrkb > intervals[i + 1].top_tvdrkb:
                return False
        return True

    def validate_sorted(self) -> bool:
        """
        Return True if intervals are sorted by ascending top depth.
        """
        for i in range(len(self.intervals) - 1):
            if self.intervals[i].top_tvdrkb > self.intervals[i + 1].top_tvdrkb:
                return False
        return True

    def __repr__(self):
        return f"<LithologyIntervalManager intervals={len(self.intervals)}>"