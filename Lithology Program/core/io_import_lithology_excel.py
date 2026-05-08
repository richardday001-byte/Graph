from openpyxl import load_workbook

from core.core_data_models import LithInterval


IMPORT_SIMPLIFY_EPSILON = 1e-9


def read_intervals_from_excel(filename):
    workbook = load_workbook(filename=filename, data_only=True)
    worksheet = workbook.active

    rows = list(worksheet.iter_rows(values_only=True))
    if not rows:
        return []

    headers = rows[0]
    if headers is None:
        raise ValueError("The first row must contain column headers.")

    normalized_headers = [
        normalize_header_value(value)
        for value in headers
    ]

    top_idx = find_header_index(
        normalized_headers,
        [
            "top",
            "top tvd",
            "top tvdrkb",
            "top depth",
            "top md",
            "from",
            "start",
        ],
    )
    base_idx = find_header_index(
        normalized_headers,
        [
            "base",
            "bottom",
            "bottom tvd",
            "bottom tvdrkb",
            "base tvdrkb",
            "base depth",
            "bottom depth",
            "to",
            "end",
        ],
    )
    lith_idx = find_header_index(
        normalized_headers,
        [
            "lithology",
            "lithotype",
            "lith",
            "facies",
            "rock",
            "rock type",
        ],
    )

    missing = []
    if top_idx is None:
        missing.append("top")
    if base_idx is None:
        missing.append("base")
    if lith_idx is None:
        missing.append("lithology")

    if missing:
        raise ValueError(
            "Missing required column(s): " + ", ".join(missing)
        )

    intervals = []
    for row_number, row in enumerate(rows[1:], start=2):
        if row is None:
            continue

        top_value = row[top_idx] if top_idx < len(row) else None
        base_value = row[base_idx] if base_idx < len(row) else None
        lith_value = row[lith_idx] if lith_idx < len(row) else None

        if top_value is None and base_value is None and lith_value is None:
            continue

        try:
            top = float(top_value)
            base = float(base_value)
        except Exception:
            raise ValueError(
                f"Invalid numeric depth values on row {row_number}."
            )

        lithology = map_imported_lithology(lith_value)
        if not lithology:
            raise ValueError(f"Missing lithology on row {row_number}.")

        if base <= top:
            raise ValueError(
                f"Base depth must be greater than top depth on row {row_number}."
            )

        intervals.append(LithInterval(top, base, lithology))

    intervals.sort(key=lambda interval: interval.top_tvdrkb)
    return intervals


def normalize_header_value(value):
    if value is None:
        return ""

    normalized = str(value).strip().lower()
    normalized = normalized.replace("_", " ")
    normalized = normalized.replace("-", " ")
    normalized = " ".join(normalized.split())
    return normalized


def find_header_index(normalized_headers, candidates):
    candidate_set = {
        normalize_header_value(candidate)
        for candidate in candidates
    }

    for index, header in enumerate(normalized_headers):
        if header in candidate_set:
            return index

    return None


def map_imported_lithology(value):
    if value is None:
        return ""

    raw_value = str(value).strip()
    if not raw_value:
        return ""

    normalized = raw_value.upper().strip()

    lithology_map = {
        "SD/SST": "NPD Sandstone",
        "SANDSTONE": "NPD Sandstone",
        "SAND": "NPD Sandstone",
        "SLT/SLTST": "NPD Siltstone",
        "SILTSTONE": "NPD Siltstone",
        "SILT": "NPD Siltstone",
        "CLAY/CLST": "NPD Claystone",
        "CLAYSTONE": "NPD Claystone",
        "CLAY": "NPD Claystone",
        "LST": "NPD Limestone",
        "LS/LMST": "NPD Limestone",
        "LIMESTONE": "NPD Limestone",
        "MARL": "NPD Marl",
        "TUFF": "NPD Tuff",
        "TUFFACEOUS CLAYSTONE": "NPD Tuffaceous Claystone",
    }

    return lithology_map.get(normalized, raw_value)


def interval_thickness(interval):
    return interval.base_tvdrkb - interval.top_tvdrkb


def merge_adjacent_identical_in_list(intervals, epsilon=IMPORT_SIMPLIFY_EPSILON):
    if not intervals:
        return

    intervals.sort(key=lambda iv: iv.top_tvdrkb)

    merged = [intervals[0]]

    for interval in intervals[1:]:
        previous = merged[-1]
        touching = abs(previous.base_tvdrkb - interval.top_tvdrkb) <= epsilon
        same_lithology = previous.lithology == interval.lithology

        if touching and same_lithology:
            previous.base_tvdrkb = interval.base_tvdrkb
        else:
            merged.append(interval)

    intervals[:] = merged


def find_first_thin_interval_index(intervals, minimum_thickness, epsilon=IMPORT_SIMPLIFY_EPSILON):
    for index, interval in enumerate(intervals):
        if interval_thickness(interval) + epsilon < minimum_thickness:
            return index
    return None


def choose_best_merge_side(thin, left, right, epsilon=IMPORT_SIMPLIFY_EPSILON):
    left_same = left.lithology == thin.lithology
    right_same = right.lithology == thin.lithology

    if left_same and not right_same:
        return "left"
    if right_same and not left_same:
        return "right"

    left_thickness = interval_thickness(left)
    right_thickness = interval_thickness(right)

    if left_thickness > right_thickness + epsilon:
        return "left"
    if right_thickness > left_thickness + epsilon:
        return "right"

    return "left"


def merge_thin_interval_at_index(intervals, index, epsilon=IMPORT_SIMPLIFY_EPSILON):
    if not intervals:
        return False
    if index < 0 or index >= len(intervals):
        return False

    thin = intervals[index]
    left = intervals[index - 1] if index > 0 else None
    right = intervals[index + 1] if index < len(intervals) - 1 else None

    if left is None and right is None:
        return False

    if left is None:
        right.top_tvdrkb = thin.top_tvdrkb
        intervals.pop(index)
        return True

    if right is None:
        left.base_tvdrkb = thin.base_tvdrkb
        intervals.pop(index)
        return True

    chosen_side = choose_best_merge_side(thin, left, right, epsilon=epsilon)

    if chosen_side == "left":
        left.base_tvdrkb = thin.base_tvdrkb
        intervals.pop(index)
        return True

    right.top_tvdrkb = thin.top_tvdrkb
    intervals.pop(index)
    return True


def simplify_imported_intervals(intervals, minimum_thickness, epsilon=IMPORT_SIMPLIFY_EPSILON):
    """
    Simplify imported intervals only.

    Repeatedly removes intervals thinner than the threshold by merging
    them into the best touching neighbor, then re-merges adjacent
    identical intervals after each change.
    """
    if not intervals or minimum_thickness <= 0.0:
        return intervals, 0

    working = [
        LithInterval(iv.top_tvdrkb, iv.base_tvdrkb, iv.lithology)
        for iv in intervals
    ]
    working.sort(key=lambda iv: iv.top_tvdrkb)

    removed_count = 0

    while True:
        thin_index = find_first_thin_interval_index(
            working,
            minimum_thickness,
            epsilon=epsilon,
        )
        if thin_index is None:
            break

        changed = merge_thin_interval_at_index(
            working,
            thin_index,
            epsilon=epsilon,
        )
        if not changed:
            break

        removed_count += 1
        merge_adjacent_identical_in_list(working, epsilon=epsilon)

    working.sort(key=lambda iv: iv.top_tvdrkb)
    return working, removed_count