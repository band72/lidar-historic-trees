"""Headless smoke test of the Streamlit app (demo plot -> segmentation -> live refit)."""

from pathlib import Path

import pytest

testing = pytest.importorskip("streamlit.testing.v1")

APP = (
    Path(__file__).parents[2] / "python" / "forest_inventory_pipeline" / "app" / "streamlit_app.py"
)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the app writes fip_output/app.log under cwd
    monkeypatch.setenv("FIP_HOME", str(tmp_path / "fip_home"))  # app preferences, not ~/.config
    at = testing.AppTest.from_file(str(APP), default_timeout=300)
    at.run()
    assert not at.exception
    return at


def metric(at, label):
    return next(m for m in at.metric if m.label == label)


def test_demo_run_and_live_slider(app):
    app.sidebar.number_input[0].set_value(10)  # trees in demo plot
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception and not app.error
    assert metric(app, "Trees fitted").value.split(" / ")[0] != "0"
    wide = metric(app, "Median CI width").value
    conf = next(s for s in app.sidebar.slider if s.label.startswith("Confidence"))
    conf.set_value(0.80).run()
    assert not app.exception
    assert metric(app, "Median CI width").value != wide  # refit happened live
    assert len(app.tabs) == 6  # Map, Tree detail, Table & export, Calibration, Settings, Log


def test_limb_removal_toggle_and_slider(app):
    def cutoff():
        return next(s for s in app.sidebar.slider if s.label.startswith("Limb cutoff angle"))

    def lean_warning():
        return any("leaning trunks" in w.value for w in app.sidebar.warning)

    toggle = next(t for t in app.sidebar.toggle if t.label == "Retry rejected clusters without their limbs")
    assert toggle.value is False and cutoff().disabled
    assert (cutoff().min, cutoff().max, cutoff().value) == (45, 80, 65)
    toggle.set_value(True).run()
    assert not cutoff().disabled and not lean_warning()
    cutoff().set_value(75).run()
    assert not app.exception and lean_warning() and cutoff().value == 75


def test_limb_removal_settings_come_from_a_profile():
    from forest_inventory_pipeline.app import profile_panel as pp

    assert pp.PROFILE_WIDGETS["f_rain"][:2] == ("fit", "rain_retry")
    assert pp.PROFILE_WIDGETS["f_rain_cut"][:2] == ("fit", "rain_cutoff_deg")
    assert pp.WIDGET_RANGES["f_rain_cut"] == (45, 80)


def test_prompt_before_first_run(app):
    assert any("Run tree extraction" in i.value for i in app.info)


def test_feet_display(app):
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    units = next(s for s in app.sidebar.button_group if s.label == "Display & export units")
    units.set_value("ft").run()
    assert not app.exception and not app.error
    assert metric(app, "Mean DBH").value.endswith(" in")
    assert metric(app, "Basal area").value.endswith("ft²/ac")
    bh = next(s for s in app.sidebar.slider if s.label.startswith("Breast height"))
    assert bh.label == "Breast height (ft)" and bh.value == 4.5


def test_complete_partial_toggle(app):
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    toggle = next(t for t in app.sidebar.toggle if t.label == "Complete partly seen stems")
    assert toggle.value is False
    toggle.set_value(True).run()
    assert not app.exception and not app.error
    assert metric(app, "Trees fitted").value.split(" / ")[0] != "0"


def _write_las(path, xyz):
    laspy = pytest.importorskip("laspy")
    import numpy as np

    header = laspy.LasHeader(point_format=6, version="1.4")
    header.scales, header.offsets = np.array([0.001] * 3), np.floor(xyz.min(axis=0))
    las = laspy.LasData(header)
    las.x, las.y, las.z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    las.write(str(path))


def test_choose_file_run_and_save(app, tmp_path, monkeypatch):
    """The installed-app workflow: choose a file on disk, run, save every result to a folder."""
    from forest_inventory_pipeline.synthetic import make_plot

    monkeypatch.setenv("FIP_HOME", str(tmp_path / "home"))  # preferences go here, not ~/.config
    data = tmp_path / "survey"
    data.mkdir()
    _write_las(data / "plot.laz", make_plot(n_trees=8, seed=2).points)
    app.sidebar.radio[0].set_value("path").run()
    app.text_input(key="input_typed").set_value(str(data / "plot.laz")).run()
    assert any("plot.laz" in s.value for s in app.sidebar.success)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception and not app.error
    assert metric(app, "Trees fitted").value.split(" / ")[0] != "0"
    # the output chooser starts next to the input file
    assert app.session_state["output_sel"] == str(data)
    next(b for b in app.button if b.label == "Save results").click().run()
    assert not app.exception and not app.error
    out = data / "plot_inventory"
    assert {"trees.csv", "trees.dxf", "trees.geojson", "trees.laz", "run.json"} <= {
        p.name for p in out.iterdir()
    }
    # the folders are remembered for next time
    from forest_inventory_pipeline.app.file_browser import load_prefs

    prefs = load_prefs()
    assert prefs["last_input_dir"] == str(data) and prefs["last_output_dir"] == str(data)


def test_settings_tab_gives_a_cli_config(app):
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    yaml_text = next(
        c.value for c in app.code if c.value.startswith("# LiDAR Tree Inventory settings")
    )
    import yaml

    from forest_inventory_pipeline import inventory as inv
    from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

    cfg = yaml.safe_load(yaml_text)
    inv.GroundParams(**cfg["ground"]), inv.SegmentParams(**cfg["segment"]), FitParams(**cfg["fit"])


def test_reviewer_can_exclude_a_tree(app):
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    before = int(metric(app, "Trees fitted").value.split(" / ")[0])
    import re

    ms = next(m for m in app.multiselect if m.label.startswith("Exclude from the results"))
    first_tree = int(re.search(r"\d+", ms.options[0]).group())  # options are display labels
    ms.set_value([first_tree]).run()
    assert not app.exception and not app.error
    assert int(metric(app, "Trees fitted").value.split(" / ")[0]) == before - 1


def test_site_profile_sets_the_sidebar(app):
    sb = app.sidebar
    prof = next(s for s in sb.selectbox if s.label == "Site profile")
    assert prof.value == "Default" and prof.options[1:] == [
        "Roadside / Farmstead", "Shrubs", "Isolated Trees", "Clear Forest", "Tall Wide Trees",
        "Large DBH Trees", "Veteran / 59 in+ Historic",
    ]
    prof.set_value("Large DBH Trees").run()
    assert not app.exception and not app.error
    slider = lambda label: next(s for s in app.sidebar.slider if s.label.startswith(label))  # noqa: E731
    assert slider("Max DBH").value == 300
    assert slider("Stem gap").value == 30
    assert slider("Neighbours k").value == 150  # big-tree profiles keep the segmentation
    mindbh = next(n for n in app.sidebar.number_input if n.label.startswith("Minimum DBH"))
    assert mindbh.value == 20.0
    assert any("heritage" in c.value for c in app.sidebar.caption)
    # a profile setting without a slider reaches the fit (shown in the Settings tab's YAML)
    next(s for s in app.sidebar.selectbox if s.label == "Site profile").set_value("Shrubs").run()
    slider("Max stem tilt").set_value(30.0).run()
    assert any("changed from this profile" in c.value for c in app.sidebar.caption)
    app.sidebar.number_input[0].set_value(8)  # demo plot still runs under a profile
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception and not app.error
    yaml_text = next(c.value for c in app.code if c.value.startswith("# LiDAR Tree Inventory"))
    assert "min_top_above_breast_height: 1.2" in yaml_text and "site profile: Shrubs" in yaml_text
    assert "max_tilt_deg: 30.0" in yaml_text  # the reviewer's change is kept


def test_reviewer_can_keep_a_rejected_cluster_as_a_tree(app, tmp_path, monkeypatch):
    import numpy as np

    from forest_inventory_pipeline.synthetic import make_plot

    monkeypatch.setenv("FIP_HOME", str(tmp_path / "home"))
    plot = make_plot(n_trees=6, seed=6)
    rng = np.random.default_rng(0)  # a shrub-like blob the checks reject
    gx, gy = plot.points[:, 0].min() + 3.0, plot.points[:, 1].min() + 3.0
    gz = float(np.percentile(plot.points[:, 2], 5))
    pts = np.vstack([plot.points, rng.normal(0, 0.35, (6000, 3)) + [gx, gy, gz + 1.7]])
    _write_las(tmp_path / "plot.laz", pts)
    app.sidebar.radio[0].set_value("path").run()
    app.text_input(key="input_typed").set_value(str(tmp_path / "plot.laz")).run()
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    pick = next(s for s in app.selectbox if any("failed" in str(o) for o in s.options))
    failed = next(o for o in pick.options if "failed" in str(o))
    pick.set_value(failed).run()
    next(b for b in app.button if b.label == "✚ This is a tree").click().run()
    assert not app.exception and not app.error
    pick = next(s for s in app.selectbox if any("added by reviewer" in str(o) for o in s.options))
    assert any(str(o).split(" · ")[0] == str(failed).split(" · ")[0] for o in pick.options
               if "added" in str(o))
    assert any(b.label == "Not a tree after all" for b in app.button)


def test_georeference_panel_shows_satellite_map_and_gpx(app, tmp_path):
    import math

    import numpy as np

    from forest_inventory_pipeline import georef

    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    # a drive past the demo plot, and GNSS fixes of it under a known rotation and shift
    t = np.arange(0.0, 60.0, 0.1)
    xy = np.column_stack([np.linspace(-20, 50, len(t)), 5 * np.sin(t / 10)])
    np.savetxt(tmp_path / "traj.csv", np.column_stack([t, xy]), delimiter=",",
               header="time_s,x,y", comments="")
    th = math.radians(20)
    en = xy[::5] @ np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]]).T
    lat, lon, _ = georef.enu_to_geodetic(np.column_stack([en, np.zeros(len(en))]), 30.08, -83.09, 0)
    np.savetxt(tmp_path / "gnss.csv", np.column_stack([t[::5], lat, lon]), delimiter=",",
               header="time_s,lat,lon", comments="", fmt="%.9f")
    app.text_input(key="georef_traj_typed").set_value(str(tmp_path / "traj.csv")).run()
    app.text_input(key="georef_gnss_typed").set_value(str(tmp_path / "gnss.csv")).run()
    next(b for b in app.button if b.label == "Georeference").click().run()
    assert not app.exception and not app.error
    assert any(s.value.startswith("Georeferenced") for s in app.success)
    assert any(d.label.startswith("Download trees.gpx") for d in app.get("download_button"))



def test_scanner_profile_reset_and_evidence(app):
    sb = app.sidebar
    next(s for s in sb.selectbox if s.label == "Site profile").set_value("Large DBH Trees").run()
    dens = lambda: next(s for s in app.sidebar.slider if s.label.startswith("Min. points per m"))  # noqa: E731
    assert dens().value == 300  # vehicle 600 x 0.5
    next(s for s in app.sidebar.selectbox if s.label == "Scanner").set_value("Drone (UAV)").run()
    assert not app.exception and dens().value == 75  # drone 150 x 0.5
    assert any(c.value.startswith("✓ Checked on real data") for c in app.sidebar.caption)
    assert any("What this profile changes" in e.label for e in app.sidebar.expander)
    dens().set_value(500).run()
    next(b for b in app.sidebar.button if b.label == "↺ Reset").click().run()
    assert dens().value == 75
    next(s for s in app.sidebar.selectbox if s.label == "Site profile").set_value("Shrubs").run()
    assert next(s for s in app.sidebar.selectbox if s.label.startswith("Short object")).value == "reject"
    assert any(c.value.startswith("⚠ Untested") for c in app.sidebar.caption)


def test_save_current_settings_as_a_profile(app, tmp_path):
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    next(s for s in app.sidebar.slider if s.label.startswith("Max stem tilt")).set_value(27.5).run()
    app.text_input(key="profile_save_name").set_value("Old pines").run()
    next(b for b in app.button if b.label == "Save as profile").click().run()
    assert not app.exception and any("Saved profile" in s.value for s in app.success)
    prof = next(s for s in app.sidebar.selectbox if s.label == "Site profile")
    assert "Old pines" in prof.options
    from forest_inventory_pipeline import profiles

    assert profiles.get("Old pines").fit == {"max_tilt_deg": 27.5}


def test_rejection_summary_in_the_app(app, tmp_path, monkeypatch):
    import numpy as np

    from forest_inventory_pipeline.synthetic import make_plot

    monkeypatch.setenv("FIP_HOME", str(tmp_path / "home"))
    plot = make_plot(n_trees=6, seed=6)
    rng = np.random.default_rng(0)
    gx, gy = plot.points[:, 0].min() + 3.0, plot.points[:, 1].min() + 3.0
    gz = float(np.percentile(plot.points[:, 2], 5))
    _write_las(tmp_path / "plot.laz", np.vstack([plot.points, rng.normal(0, 0.35, (6000, 3)) + [gx, gy, gz + 1.7]]))
    app.sidebar.radio[0].set_value("path").run()
    app.text_input(key="input_typed").set_value(str(tmp_path / "plot.laz")).run()
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception
    exp = next(e for e in app.expander if e.label.startswith("Why"))
    assert "rejected" in exp.label
    cols = [list(t.value.columns) for t in app.dataframe]
    assert ["Reason", "Objects", "Setting to try"] in cols


def test_changed_settings_table_and_keyed_controls(app):
    tilt = next(s for s in app.sidebar.slider if s.label.startswith("Max stem tilt"))
    tilt.set_value(30.0).run()
    cov = next(s for s in app.sidebar.slider if s.label == "Min arc coverage")
    cov.set_value(0.5).run()
    exp = next(e for e in app.sidebar.expander if e.label.startswith("Changed from the profile"))
    text = " ".join(m.value for m in exp.markdown)
    assert "| max tilt (°) | 22.5 | 30 |" in text
    assert "| min arc coverage | 0.4 | 0.5 |" in text
    next(b for b in app.sidebar.button if b.label == "↺ Reset").click().run()
    assert next(s for s in app.sidebar.slider if s.label == "Min arc coverage").value == 0.4
    assert next(s for s in app.sidebar.slider if s.label.startswith("Ground class threshold")).value == 0.5


def test_too_little_memory_is_reported_before_processing(app, monkeypatch):
    from forest_inventory_pipeline import guards

    monkeypatch.setattr(guards, "available_memory_bytes", lambda: 2**20)  # 1 MB free
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert any("memory" in e.value for e in app.error), [e.value for e in app.error]


def test_whole_drive_panel_makes_one_map(app, tmp_path):
    from test_drive import _segment  # two synthetic segments, 150 m apart

    import numpy as np

    from forest_inventory_pipeline import georef

    d = tmp_path / "drive"
    d.mkdir()
    parts = [_segment(d, "segment_0-60s", 1, 0.0, 0.0), _segment(d, "segment_100-160s", 2, 100.0, 150.0)]
    t = np.concatenate([p[0] for p in parts])
    en = np.vstack([p[1] for p in parts])
    lat, lon, _ = georef.enu_to_geodetic(np.column_stack([en, np.zeros(len(en))]), 30.08, -83.09, 0.0)
    np.savetxt(tmp_path / "gnss.csv", np.column_stack([t, lat, lon]), delimiter=",",
               header="time_s,lat,lon", comments="", fmt="%.9f")
    app.text_input(key="drive_dir_typed").set_value(str(d)).run()
    assert any("2 segments" in c.value for c in app.caption)
    app.text_input(key="drive_gnss_typed").set_value(str(tmp_path / "gnss.csv")).run()
    next(b for b in app.button if b.label == "Run whole drive").click().run()
    assert not app.exception and not app.error, [e.value for e in app.error]
    assert any("one map" in s.value for s in app.success)
    assert any(b.label.startswith("Download trees_merged.gpx") for b in app.get("download_button"))
    assert (d / "drive_output" / "merged" / "trees_merged_wgs84.csv").exists()


def test_full_self_test_including_the_web_app(tmp_path):
    """The release build runs `fip self-test` (with the app) on the frozen program; v0.1.12
    failed there because the self-test clicked the first button on the page, which a new
    panel had moved. Run the same check here so it fails before a release, not during it."""
    import os
    import subprocess
    import sys

    res = subprocess.run(
        [sys.executable, "-m", "forest_inventory_pipeline.fip", "self-test"],
        capture_output=True, text=True, timeout=600,
        env={**os.environ, "COLUMNS": "200", "LOG_LEVEL": "info", "FIP_HOME": str(tmp_path)},
    )
    assert res.returncode == 0, (res.stdout + res.stderr)[-2500:]
    assert "self-test passed" in res.stdout + res.stderr


def test_profile_extras_never_collide_with_sidebar_fit_keywords(app):
    """Every FitParams key the sidebar passes explicitly is dropped from profile extras."""
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    app.session_state["profile_extra"] = {
        "max_band_half_width": 0.9, "stem_gap": 0.5, "min_dbh": 0.3, "confidence": 0.5,
        "min_surface_density": 1.0, "large_tree_dbh": 0.45,  # the last has no widget: it is kept
    }
    app.run()
    assert not app.exception and not app.error  # a duplicate keyword raised TypeError before
    assert metric(app, "Trees fitted").value.split(" / ")[0] != "0"


def test_huge_trees_do_not_fill_the_map():
    """Airborne crowns fitted as 4 m stems used to cover it; tiny trees must stay clickable."""
    import numpy as np

    from forest_inventory_pipeline.app.results_view import _marker_size
    from forest_inventory_pipeline.app.styles import (
        CATEGORY_STYLE, STATUS_OK, TREE_LOW, TREE_MODERATE,
    )

    size = np.array([8.0, 24.0, 40.0])  # a tiny, a medium and a huge (>= 1 m) DBH
    for key in (STATUS_OK, TREE_LOW, TREE_MODERATE):
        px = _marker_size(size, CATEGORY_STYLE[key])
        assert px.min() >= 5 and px.max() <= 13 and px[0] < px[1] < px[2]


def test_every_setting_of_an_imported_profile_reaches_the_run(app):
    """Also those without a slider: grouping and band settings were silently dropped before."""
    import yaml

    from forest_inventory_pipeline import profiles

    doc = {
        "name": "From the simulation", "source": "simulation",
        "ground": {"cloth_resolution": 0.6, "refine_cell": 1.2},
        "segment": {"k": 120, "lower_trunk_cores": True},
        "fit": {"band_half_width": 0.3, "min_stem_continuity": 0.7, "ransac_iterations": 3000,
                "max_radius": 0.9, "post_max_dbh": 0.16, "adaptive_surface_density": True,
                "reject_walls": False, "trunk_ground_ring": False},
    }
    profiles.import_user_profile(yaml.safe_dump(doc))
    app.run()
    next(s for s in app.sidebar.selectbox if s.label == "Site profile").set_value(doc["name"]).run()
    assert not app.exception
    assert not any("changed from this profile" in c.value for c in app.sidebar.caption)
    app.sidebar.number_input[0].set_value(8)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception and not app.error
    text = next(c.value for c in app.code if c.value.startswith("# LiDAR Tree Inventory"))
    used = yaml.safe_load(text)
    for section in ("ground", "segment", "fit"):
        for key, value in doc[section].items():
            assert used[section][key] == pytest.approx(value), key


def test_profile_values_outside_the_sliders_do_not_break_the_app(app):
    from forest_inventory_pipeline import profiles
    from forest_inventory_pipeline.app.profile_panel import limited_settings

    profiles.import_user_profile('{"name": "Extreme", "segment": {"k": 900}, "fit": {"max_tilt_deg": 3}}')
    assert len(limited_settings("Extreme")) == 2
    app.run()
    next(s for s in app.sidebar.selectbox if s.label == "Site profile").set_value("Extreme").run()
    assert not app.exception


def test_airborne_switch_and_run(app, monkeypatch):
    from forest_inventory_pipeline import inventory as inv

    crowns = dict(fitted=9, warning_share=1.0, median_dbh_m=2.4)
    monkeypatch.setattr(inv, "airborne_crown_fit_check", lambda records: crowns)
    app.sidebar.number_input[0].set_value(6)
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception
    app.button(key="switch_airborne").click().run()
    assert not app.exception and app.session_state["s_workflow"] == "airborne_screen"
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception and int(metric(app, "Canopy candidates").value) > 0
    table = next(d.value for d in app.dataframe if "dbh_estimate_cm" in d.value)
    assert (table.dbh_estimate_low_cm < table.dbh_estimate_cm).all()
    assert any("do not use these diameters" in e.value for e in app.error)


def test_a_canopy_tree_can_be_confirmed_or_excluded(app, monkeypatch):
    from dataclasses import replace

    from forest_inventory_pipeline import canopy
    from forest_inventory_pipeline import inventory as inv

    fit = inv.fit_trees

    def one_canopy(*a, **kw):
        first, *rest = fit(*a, **kw)
        return [canopy.with_estimate(replace(first, status="canopy", message="m"), 20.0, 8.0), *rest]

    monkeypatch.setattr(inv, "fit_trees", one_canopy)
    app.sidebar.number_input[0].set_value(5)
    app.sidebar.number_input[1].set_value(987)  # not a cached run
    next(b for b in app.sidebar.button if b.label == "Run tree extraction").click().run()
    assert not app.exception
    tree = next(s for s in app.selectbox if s.label == "Tree")
    tid = next(o for o in tree.options if "canopy" in o)
    tree.select(tid).run()
    n = int(tid.split(" ")[0])
    assert app.button(key=f"toggle_excl_{n}").label == "Exclude this tree"
    app.button(key=f"toggle_add_{n}").click().run()
    assert not app.exception and app.button(key=f"toggle_add_{n}").label == "Not a tree after all"
