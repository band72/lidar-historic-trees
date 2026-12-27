"""The airborne run package holds DXF drawings, and the symbol size slider scales every map."""

import json

import numpy as np
import pytest

from forest_inventory_pipeline.app import geo_panels, results_view
from forest_inventory_pipeline.app.airborne import Crown, bundle_drawings, crown_csv, crown_table, measure
from forest_inventory_pipeline.app.styles import DisplayUnits
from forest_inventory_pipeline.records import TreeRecord
from forest_inventory_pipeline import inventory as inv

ezdxf = pytest.importorskip("ezdxf")


def stem(tid, x, status="warning", dbh=0.4):
    return TreeRecord(tree_id=tid, status=status, x=x, y=5.0, ground_z=20.0, breast_height=1.3,
                      bh_elevation=21.3, n_points=50, dbh=dbh, ci_low=dbh - 0.05,
                      ci_high=dbh + 0.05, confidence=0.95, axis=(0.0, 0.0, 1.0), message="m")


def read(tmp_path, data):
    p = tmp_path / "x.dxf"
    p.write_bytes(data)
    return ezdxf.readfile(p).modelspace()


@pytest.mark.parametrize("unit, k", [("m", 1.0), ("ft", 1 / 0.3048)])
def test_the_package_has_a_drawing_of_stems_and_one_of_crowns(tmp_path, unit, k):
    out = bundle_drawings([stem(1, 10.0), stem(2, 30.0, "failed", float("nan"))],
                          [Crown(7, 12.0, 6.0, 19.0, 90, height=20.0, diameter=8.0)], inv.context_for("t", inv.FitParams(), units=unit))
    assert sorted(out) == ["canopy_candidates.dxf", "stems.dxf"]
    circles = [e for e in read(tmp_path, out["stems.dxf"]) if e.dxf.layer == "FIP_DBH_WARN"]
    assert len(circles) == 1  # rejected stems are not drawn
    assert circles[0].dxf.radius == pytest.approx(0.2 * k)
    assert circles[0].dxf.center.z == pytest.approx(21.3 * k)
    points = [e for e in read(tmp_path, out["canopy_candidates.dxf"])
              if e.dxf.layer == "FIP_CANOPY" and e.dxftype() == "POINT"]
    labels = [e.dxf.text for e in read(tmp_path, out["canopy_candidates.dxf"]) if e.dxftype() == "TEXT"]
    assert labels == ["T7 canopy ~" + ("34cm [14-82]" if unit == "m" else "13in [6-32]")
                      + " from crown, not measured"]
    assert [tuple(np.round(e.dxf.location, 6)) for e in points] == [
        tuple(np.round((12.0 * k, 6.0 * k, 0.0), 6))]


def test_a_run_without_measured_stems_still_draws_the_crowns():
    out = bundle_drawings([], [Crown(1, 0.0, 0.0, 9.0, 50)], inv.context_for("t", inv.FitParams()))
    assert list(out) == ["canopy_candidates.dxf"]


def test_a_failing_drawing_does_not_lose_the_rest(monkeypatch):
    from forest_inventory_pipeline.plugins import load_plugins, registry

    load_plugins()

    def broken(*a, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(registry.exporters["dxf"], "export", broken)
    out = bundle_drawings([stem(1, 0.0)], [Crown(1, 0.0, 0.0, 9.0, 50)],
                          inv.context_for("t", inv.FitParams()))
    assert list(out) == ["DXF_NOT_WRITTEN.txt"] and b"disk full" in out["DXF_NOT_WRITTEN.txt"]


def sizes(fig):
    return [np.asarray(t.marker.size, dtype=float) for t in fig.data]


def test_the_slider_scales_every_symbol_of_both_maps():
    units = DisplayUnits("m")
    df = results_view.records_frame([stem(1, 0.0), stem(2, 9.0, "failed", float("nan"))], units)
    truth = [dict(x=0.0, y=5.0, dbh=0.4, ground_z=20.0)]
    one, two = (sizes(results_view.plot_map(df, truth, units, scale=s)) for s in (1.0, 2.0))
    assert len(one) == 3  # a tree, a rejected cross, the demo truth
    rows = [{**stem(1, 0.0).to_row(), "lat": "30", "lon": "-81", "position_sd_m": "1"}]
    a, b = (sizes(geo_panels.plot_satellite(rows, True, units, scale=s)) for s in (1.0, 2.0))
    for before, after in zip(one + a, two + b):
        np.testing.assert_allclose(after, 2 * before)
    assert json.dumps([list(np.atleast_1d(s)) for s in sizes(results_view.plot_map(df, None, units))])


def test_crowns_are_measured_and_the_table_names_its_units():
    rng = np.random.default_rng(0)
    a, r = rng.uniform(0, 2 * np.pi, 5000), 4 * np.sqrt(rng.uniform(0, 1, 5000))
    crown = np.c_[100 + r * np.cos(a), 50 + r * np.sin(a), rng.uniform(5, 20, 5000)]
    c, = measure({3: crown}, max_z=20.0)
    assert (c.candidate, c.cut_off) == (3, True) and c.diameter == pytest.approx(8.0, abs=0.2)
    assert not measure({3: crown}, max_z=30.0)[0].cut_off
    units = DisplayUnits("us_ft")
    row = crown_csv(crown_table([c], units), units).iloc[0]
    assert row["dbh_estimate_in"] == pytest.approx(13.3, abs=0.4) and "x_us_ft" in row
    assert row["dbh_method"] == "canopy allometry (estimate)"
    assert list(crown_table([], units).columns)  # no crowns: an empty table, not an error
