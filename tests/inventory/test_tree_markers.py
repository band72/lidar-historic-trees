"""Trees on the maps: solid circles, grey (low confidence), black (moderate), green (passed)."""

import numpy as np
import pandas as pd
import pytest

from forest_inventory_pipeline.app import geo_panels, results_view, styles
from forest_inventory_pipeline.app.styles import (
    CATEGORY_STYLE, CHECK, STATUS_OK, TREE_LOW, TREE_MODERATE,
    DisplayUnits, map_category, trunk_evidence,
)


def frame(rows):
    base = dict(status="warning", x=0.0, y=0.0, dbh=0.4, ci_low=0.35, ci_high=0.45, dbh_se=0.02,
                ground_z=0.0, bh_elevation=1.3, message="low arc coverage", dbh_method="",
                arc_coverage=1.0, inlier_ratio=0.5, lat=30.0, lon=-81.0, position_sd_m="0.50")
    d = pd.DataFrame([{**base, **r, "tree_id": i} for i, r in enumerate(rows)])
    return d.assign(dbh_d=d.dbh * 100, ci_low_d=d.ci_low * 100, ci_high_d=d.ci_high * 100)


@pytest.fixture
def d():
    return frame([
        dict(status="ok"),
        dict(arc_coverage=0.9, inlier_ratio=0.02),  # airborne crown: points not on the circle
        dict(arc_coverage=0.40, inlier_ratio=0.5),  # one side of a real trunk
        dict(arc_coverage=0.9, inlier_ratio=0.45),
        dict(arc_coverage=0.3, dbh_method="visible width (lower bound)"),
        dict(message="bare column to 6 m"),
    ])


def grey(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    assert r == g == b
    return r


def test_shade_follows_the_weaker_evidence(d):
    assert map_category(d).tolist() == [
        STATUS_OK, TREE_LOW, TREE_MODERATE, TREE_MODERATE, TREE_MODERATE, CHECK]


def test_missing_evidence_is_weak_not_strong():
    d = frame([dict(inlier_ratio=np.nan)])
    assert trunk_evidence(d).tolist() == [0.0]
    assert trunk_evidence(d.drop(columns="arc_coverage")).tolist() == [0.0]


def test_text_columns_as_in_a_merged_drive_still_work():
    d = frame([dict(arc_coverage="0.9", inlier_ratio="0.45"), dict(arc_coverage="", inlier_ratio="")])
    assert map_category(d).tolist() == [TREE_MODERATE, TREE_LOW]


def test_low_is_grey_moderate_is_black_and_nothing_is_yellow_on_the_map():
    assert grey(CATEGORY_STYLE[TREE_LOW]["color"]) > 128
    assert grey(CATEGORY_STYLE[TREE_MODERATE]["color"]) == 0
    assert CATEGORY_STYLE[STATUS_OK]["color"] == "#0ca30c"
    assert all(s.get("color") != "#fab219" and "⚠" not in s["label"] for s in CATEGORY_STYLE.values())
    assert "⚠" not in styles.STATUS_STYLE["warning"]["label"]


def test_trees_are_solid_opaque_circles(d):
    fig = results_view.plot_map(d, None, DisplayUnits("m"))
    for key in (STATUS_OK, TREE_LOW, TREE_MODERATE):
        (t,) = [t for t in fig.data if t.name == CATEGORY_STYLE[key]["label"]]
        assert (t.marker.symbol, t.marker.color) == ("circle", CATEGORY_STYLE[key]["color"])
        # with sizes given as a list Plotly draws at 70 % opacity unless told otherwise
        assert t.marker.opacity == 1 and t.customdata is not None


def test_a_lower_bound_dbh_is_said_on_hover(d):
    fig = results_view.plot_map(d, None, DisplayUnits("m"))
    text = " ".join(h for t in fig.data for h in t.text)
    assert text.count("DBH at least") == 1


def test_equal_dbh_is_drawn_equally_large_whatever_the_status(d):
    fig = results_view.plot_map(d, None, DisplayUnits("m"))
    crowns = [t for t in fig.data if t.name != CATEGORY_STYLE[CHECK]["label"]]
    assert len({float(x) for t in crowns for x in t.marker.size}) == 1  # all are 40 cm


def test_hover_says_how_strong_the_evidence_is(d):
    fig = results_view.plot_map(d, None, DisplayUnits("m"))
    text = next(t for t in fig.data if t.name == CATEGORY_STYLE[TREE_LOW]["label"]).text[0]
    assert "90 % of the trunk's outline seen" in text and "2 % of points on the trunk" in text


def test_satellite_map_uses_the_same_shades_with_a_white_rim(d):
    fig = geo_panels.plot_satellite(d.to_dict("records"), True, DisplayUnits("m"))
    names = [t.name for t in fig.data]
    i = names.index(CATEGORY_STYLE[TREE_MODERATE]["label"])
    assert fig.data[i].marker.color == CATEGORY_STYLE[TREE_MODERATE]["color"]
    rim = fig.data[i - 1]
    assert rim.marker.color == CATEGORY_STYLE[TREE_MODERATE]["rim"] and rim.showlegend is False and rim.hoverinfo == "skip"
    assert np.all(np.asarray(rim.marker.size) > np.asarray(fig.data[i].marker.size))


def test_dbh_chart_uses_the_same_shades(d):
    fig = results_view.plot_dbh_ci(d, None, DisplayUnits("m"))
    colors = {t.name: t.marker.color for t in fig.data}
    assert colors[CATEGORY_STYLE[TREE_LOW]["label"]] == CATEGORY_STYLE[TREE_LOW]["color"]
    assert "#fab219" not in colors.values()


def test_satellite_circles_are_small_enough_not_to_overlap():
    d = frame([dict(dbh=0.1), dict(dbh=4.0)])
    fig = geo_panels.plot_satellite(d.to_dict("records"), True, DisplayUnits("m"))
    size = np.asarray(fig.data[1].marker.size)
    assert size.min() >= 4.5 and size.max() <= 15
