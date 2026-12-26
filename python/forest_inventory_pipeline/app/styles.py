"""Display units and the status styles shared by the app's maps and panels."""

from __future__ import annotations

import numpy as np
import pandas as pd

from forest_inventory_pipeline.records import (
    STATUS_ADDED,
    STATUS_CANOPY,
    STATUS_EXCLUDED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_WARNING,
)
from forest_inventory_pipeline.units import from_metres, is_feet, normalize_unit

# status palette (fixed) + marker shape + label: status is never carried by colour alone
STATUS_STYLE = {
    STATUS_OK: dict(color="#0ca30c", symbol="circle", label="✔ ok"),
    # the colour of a warning tree's fitted circle in Tree detail; the maps shade warnings by
    # evidence instead (see CATEGORY_STYLE)
    STATUS_WARNING: dict(color="#fab219", symbol="circle", label="● warning"),
    STATUS_FAILED: dict(color="#d03b3b", symbol="x", label="✖ failed"),
    STATUS_EXCLUDED: dict(color="#8a8a8a", symbol="circle-x-open", label="⊘ excluded"),
    STATUS_ADDED: dict(color="#2a78d6", symbol="cross", label="✚ added by reviewer"),
    STATUS_CANOPY: dict(
        color="#ffffff", rim="#808080", symbol="circle", label="canopy only (low probability)",
        size_scale=0.325,
    ),
}
NOT_MEASURED = (STATUS_FAILED, STATUS_EXCLUDED, STATUS_ADDED, STATUS_CANOPY)
#: map categories: statuses, with the warnings split by confidence
CHECK = "check"  # flagged: possibly a pole/snag, or a shrub (see inventory.column_flag)
#: warnings by how strongly the points look like a trunk (see trunk_evidence)
TREE_LOW, TREE_MODERATE = "tree_low", "tree_moderate"


def _tree(color: str, label: str, rim: str = "#fcfcfb") -> dict:
    """A solid circle. size_scale keeps a run of large DBHs (4 m "trees" on airborne data) from
    filling the map; it is the same for all trees, so equal sizes mean equal DBH."""
    return dict(color=color, rim=rim, symbol="circle", label=label, size_scale=0.325)


CATEGORY_STYLE = {
    STATUS_OK: _tree(STATUS_STYLE[STATUS_OK]["color"], "passed"),
    TREE_MODERATE: _tree("#000000", "warning: moderate"),
    TREE_LOW: _tree("#b4b4b4", "warning: low"),
    STATUS_CANOPY: STATUS_STYLE[STATUS_CANOPY],
    CHECK: dict(color="#9a4fd0", symbol="diamond-open", label="◇ check: pole or shrub?"),
    **{k: v for k, v in STATUS_STYLE.items() if k not in (STATUS_OK, STATUS_WARNING, STATUS_CANOPY)},
}


def _number(df: pd.DataFrame, column: str) -> pd.Series:
    if column not in df:
        return pd.Series(np.nan, index=df.index)
    return pd.to_numeric(df[column], errors="coerce")


def trunk_evidence(df: pd.DataFrame) -> pd.Series:
    """
    0 (weak) to 1 (strong): how much the points look like a trunk. The weaker of two signs
    counts: the share of the circumference seen (0.15 to 0.4) and the share of breast-height
    points on the fitted surface (0.1 to 0.4). Airborne crowns fitted as stems have about 0.02
    of the latter, trunks scanned from the ground 0.35 to 0.45. A rule of thumb for review,
    not a measured probability: no field data exist to calibrate one.
    """
    arc = (_number(df, "arc_coverage") - 0.15) / 0.25
    on_trunk = (_number(df, "inlier_ratio") - 0.1) / 0.3
    return pd.Series(np.minimum(arc, on_trunk), index=df.index).clip(0, 1).fillna(0.0)


def map_category(df: pd.DataFrame) -> pd.Series:
    warn = df.status == STATUS_WARNING
    msg = df["message"].fillna("") if "message" in df else pd.Series("", index=df.index)
    check = warn & msg.str.contains("bare column|tall for a", regex=True)
    score = trunk_evidence(df)
    out = df.status.where(~warn, TREE_MODERATE).where(~(warn & (score < 0.5)), TREE_LOW)
    return out.where(~check, CHECK)


class DisplayUnits:
    """Converts internal metres to the unit chosen for display and export."""

    def __init__(self, unit: str = "m"):
        self.unit = normalize_unit(unit)
        self.feet = is_feet(self.unit)
        self.ul = "ft" if self.feet else "m"  # length label
        self.dl = "in" if self.feet else "cm"  # diameter label
        self.al = "ft²/ac" if self.feet else "m²/ha"  # basal area per area label

    def L(self, v):
        return from_metres(v, self.unit)

    def D(self, v_m):
        return v_m / 0.0254 if self.feet else v_m * 100.0

    def BA(self, m2_per_ha: float) -> float:
        return m2_per_ha * 4.356 if self.feet else m2_per_ha  # 1 m²/ha = 4.356 ft²/acre

SERIES_ESTIMATE = "#2a78d6"  # categorical slot 1
SERIES_TRUTH = "#eb6834"  # categorical slot 2
