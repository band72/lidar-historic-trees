"""The browser simulation must find the same trunks as the Python pipeline."""

import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

ROOT = Path(__file__).resolve().parents[2]
SIM = ROOT / "simulation"
DATA = ROOT / "tests" / "data"
RUN_JS = """
const fs = require("fs"), { Detector } = require(process.argv[1]);
const b = fs.readFileSync(process.argv[2]);
const P = new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.length));
const o = new Detector().run(P, P.length / 3, { fit: JSON.parse(process.argv[3]) });
console.log(JSON.stringify(o.records.filter((r) => r.status !== "failed").map((r) => [r.x, r.y, r.dbh])));
"""


def _javascript(points: np.ndarray, fit: dict, tmp_path: Path) -> np.ndarray:
    cloud = tmp_path / "cloud.f32"
    points.astype(np.float32).tofile(cloud)
    cmd = ["node", "-e", RUN_JS, str(SIM / "src" / "detector.js"), str(cloud), json.dumps(fit)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr
    return np.array(json.loads(out.stdout.strip().splitlines()[-1])).reshape(-1, 3)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
@pytest.mark.parametrize(
    "cloud, fit",
    [
        ("plot", {}),
        ("plot", {"trunk_ground_ring": False}),
        ("plot", {"correct_ground_offset": True, "ground_check_tolerance": 0.05}),
        ("tree_rows_2022-03-08.laz", {}),
        ("shed_row_2022-03-08.laz", {}),
    ],
)
def test_simulation_detector_matches_python(cloud, fit, tmp_path):
    points = make_plot(n_trees=8, seed=4).points if cloud == "plot" else None
    if points is None:
        points = inv.load_cloud(DATA / cloud).xyz
    points = np.asarray(points, dtype=np.float32).astype(float)
    records = inv.process_cloud(
        points, None, inv.GroundParams(), inv.SegmentParams(), FitParams(**fit)
    )
    expected = np.array([[r.x, r.y, r.dbh] for r in records if r.fitted]).reshape(-1, 3)
    found = _javascript(points, fit, tmp_path)
    assert len(found) == len(expected)
    if cloud.startswith("shed"):
        assert len(expected) == 0  # posts of a pole barn, not trees
        return
    assert len(expected) >= 8
    for x, y, dbh in expected:
        d = np.hypot(found[:, 0] - x, found[:, 1] - y)
        assert d.min() < 0.05
        assert found[d.argmin(), 2] == pytest.approx(dbh, abs=0.005)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_simulation_finds_the_same_sparse_trunks(tmp_path):
    plot = make_plot(n_trees=8, seed=4)  # thinned to about 400 points per m^2 of trunk
    ground = plot.points[:, 2] < np.percentile(plot.points[:, 2], 5) + 0.3
    keep = ground | (np.random.default_rng(0).random(len(ground)) < 0.045)
    points = np.asarray(plot.points[keep], dtype=np.float32).astype(float)
    counts = {}
    for limit in (0.0, 0.3):
        fit = {"sparse_trunk_min_dbh": limit}
        records = inv.process_cloud(
            points, None, inv.GroundParams(), inv.SegmentParams(), FitParams(**fit)
        )
        expected = np.array([[r.x, r.y, r.dbh] for r in records if r.fitted]).reshape(-1, 3)
        found = _javascript(points, fit, tmp_path)
        assert len(found) == len(expected)
        for x, y, dbh in expected:
            d = np.hypot(found[:, 0] - x, found[:, 1] - y)
            assert d.min() < 0.05 and found[d.argmin(), 2] == pytest.approx(dbh, abs=0.01)
        counts[limit] = len(expected)
    assert counts[0.3] >= counts[0.0] + 3


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_simulation_defaults_are_the_programs_defaults():
    code = "console.log(JSON.stringify(require(process.argv[1]).DEFAULTS))"
    cmd = ["node", "-e", code, str(SIM / "src" / "detector.js")]
    js = json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)
    python = {
        "ground": asdict(inv.GroundParams()),
        "segment": asdict(inv.SegmentParams()),
        "fit": FitParams().to_dict(),
    }
    for section, values in js.items():
        for key, value in values.items():
            assert python[section][key] == value, f"{section}.{key}"


def test_simulation_sliders_are_settings_of_the_program():
    text = (SIM / "src" / "main.js").read_text(encoding="utf-8")
    text = text[text.index("const D = [") : text.index("const PRESET")]
    known = {
        "ground": set(asdict(inv.GroundParams())),
        "segment": set(asdict(inv.SegmentParams())),
        "fit": set(FitParams().to_dict()),
    }
    count = 0
    for section, rows in re.findall(r'^  \["[^"]+", "(\w+)", \[(.*)\]\],$', text, re.M):
        for key in re.findall(r'\["([a-z_]+)", "', rows):
            assert key in known[section], f"{section}.{key}"
            count += 1
    assert count > 45


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_optimize_button_has_a_preset_for_every_area():
    text = (SIM / "src" / "main.js").read_text(encoding="utf-8")
    presets = re.search(r"^const PRESET = \{.*?^\};", text, re.M | re.S).group()
    best = re.search(r"^const AREA_PRESET = .*;$", text, re.M).group()
    code = f"{presets}\n{best}\nconsole.log(JSON.stringify([Object.keys(PRESET), AREA_PRESET]))"
    names, chosen = json.loads(
        subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    )
    world = (SIM / "src" / "world.js").read_text(encoding="utf-8")
    world = world[world.index("export const AREAS = {") :]
    areas = re.findall(r"^  (\w+): \{", world[: world.index("\n};")], re.M)
    assert len(areas) == 3 and set(chosen) == set(areas)
    assert set(chosen.values()) <= set(names)


def test_simulation_page_is_up_to_date():
    out = subprocess.run(
        [sys.executable, str(SIM / "build.py"), "--check"], capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_a_simulated_scan_can_be_exported_with_its_true_trunks(tmp_path):
    from forest_inventory_pipeline.calibration import read_reference_csv

    def export(name, *more):
        cmd = [sys.executable, str(SIM / "build.py"), "--export-cloud", str(tmp_path / name),
               "--area", "park", "--set", "trees=6", "--set", "shrubs=0", "--set", "rate=5",
               "--set", "pattern=loop", "--set", "useDrone=false", *more]
        return subprocess.run(cmd, capture_output=True, text=True)

    res = export("a.npy")
    assert res.returncode == 0, res.stderr
    points = np.load(tmp_path / "a.npy")
    truth = read_reference_csv(tmp_path / "a_truth.csv")
    assert len(points) > 50_000 and len(truth) == 6 and (truth[:, 2] > 0.05).all()
    near = [(np.hypot(*(points[:, :2] - t[:2]).T) < 1.0).sum() for t in truth]
    assert max(near) > 100  # the scan and the true trunks are in the same coordinates
    assert export("b.npy").returncode == 0
    np.testing.assert_array_equal(points, np.load(tmp_path / "b.npy"))
    res = export("c.npy", "--set", "treees=3")
    assert res.returncode != 0 and "unknown setting: treees" in res.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_simulation_follows_the_same_shafts(tmp_path):
    from test_follow_shaft import crown, flat_layer, in_a_shrub_under_a_crown, shaft

    rng = np.random.default_rng(21)
    layer = flat_layer(rng)
    layer = layer[np.hypot(layer[:, 0], layer[:, 1]) > 0.3]
    scenes = [
        np.vstack([shaft(rng, low=0.0), crown(rng)]),  # few points
        np.vstack([shaft(rng, r=0.15, low=0.0, per_m2=2500.0), layer, crown(rng)]),  # "roof"
        in_a_shrub_under_a_crown(rng, 0.07, branches=True),
        in_a_shrub_under_a_crown(rng, 0.07, branches=False),  # a post
        np.vstack([shaft(rng, r=0.12, low=0.0, high=3.4, per_m2=2500.0), flat_layer(rng)]),  # a shed post
        np.vstack([shaft(rng, r=0.15, low=0.0, per_m2=2500.0), crown(rng)]),  # fits anyway
    ]
    ground = np.c_[rng.uniform(-6, 56, 150000), rng.uniform(-8, 8, 150000), rng.normal(0, 0.005, 150000)]
    points = np.vstack([ground] + [s + [10.0 * i, 0, 0] for i, s in enumerate(scenes)])
    points = points.astype(np.float32).astype(float)
    places = {}
    for on in (True, False):
        records = inv.process_cloud(
            points, None, inv.GroundParams(), inv.SegmentParams(), FitParams(follow_shaft=on)
        )
        expected = np.array(sorted([r.x, r.y, r.dbh] for r in records if r.fitted))
        found = _javascript(points, {"follow_shaft": on}, tmp_path)
        np.testing.assert_allclose(found[np.argsort(found[:, 0])], expected, atol=0.01)
        places[on] = {round(x / 10) for x in expected[:, 0]}
    assert places[False] == {5} and places[True] == {0, 1, 2, 5}
