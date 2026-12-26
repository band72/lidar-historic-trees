"""An output file that could not be written must not look like a complete run."""

import csv
import json
from pathlib import Path

import pytest
import yaml

from forest_inventory_pipeline import drive, fip
from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.errors import ExportError, InputDataError
from forest_inventory_pipeline.plugins import load_plugins, registry
from forest_inventory_pipeline.synthetic import make_plot
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams
from test_drive import drive_folder  # noqa: F401  (fixture)
from test_import_export import write_las

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def broken_dxf(monkeypatch):
    load_plugins()

    def fail(*args, **kwargs):
        raise ExportError("disk full")

    monkeypatch.setattr(registry.exporter("dxf"), "export", fail)


def test_export_records_reports_what_failed(broken_dxf, tmp_path):
    ctx = inv.context_for("x", FitParams())
    errors: list[str] = []
    written = inv.export_records([], tmp_path, ["csv", "dxf"], ctx, errors=errors)
    assert tmp_path / "trees.csv" in written
    assert errors == ["dxf: disk full"]


def test_command_line_exits_3_when_an_export_failed(broken_dxf, tmp_path):
    write_las(tmp_path / "plot.laz", make_plot(n_trees=2, size=10.0, seed=1).points)
    with pytest.raises(SystemExit) as exc:
        fip.inventory(inputs=[tmp_path / "plot.laz"], output_dir=tmp_path / "o",
                      export=["csv", "dxf"])
    assert exc.value.code == 3
    assert (tmp_path / "o" / "trees.csv").exists()
    assert "disk full" in json.dumps(json.loads((tmp_path / "o" / "run.json").read_text()))
    assert "disk full" in (tmp_path / "o" / "fip.log").read_text()


def test_a_drive_keeps_the_trees_of_a_segment_whose_drawing_failed(
    broken_dxf, drive_folder, tmp_path, monkeypatch  # noqa: F811
):
    d, gnss = drive_folder
    from forest_inventory_pipeline import merge

    monkeypatch.setattr(merge, "write_merged", lambda *a, **k: [])  # the merged map also has a DXF
    res = drive.run_drive(d, gnss, tmp_path / "out")
    assert all(s["trees"] >= 4 and not s["error"] for s in res["segments"])
    assert list(csv.DictReader((tmp_path / "out" / "segment_0-60s" / "trees.csv").open()))


def test_a_drive_does_not_reuse_an_old_tree_table_when_the_new_one_failed(
    drive_folder, tmp_path, monkeypatch  # noqa: F811
):
    d, gnss = drive_folder
    load_plugins()
    old = tmp_path / "out" / "segment_0-60s"
    old.mkdir(parents=True)
    (old / "trees.csv").write_text("tree_id,x,y\n1,0,0\n")

    def fail(*args, **kwargs):
        raise ExportError("disk full")

    monkeypatch.setattr(registry.exporter("csv"), "export", fail)
    with pytest.raises(InputDataError, match="segment_0-60s: measuring failed"):
        drive.run_drive(d, gnss, tmp_path / "out")


def test_weekly_check_cannot_hide_a_failure_behind_a_pipe():
    """`command | tee` succeeds when the command fails, unless bash runs with pipefail."""
    flow = yaml.safe_load((ROOT / ".github/workflows/weekly-health.yml").read_text())
    job = flow["jobs"]["health"]
    default = job.get("defaults", flow.get("defaults", {})).get("run", {}).get("shell")
    for step in job["steps"]:
        if "| tee" in step.get("run", ""):
            assert step.get("shell", default) == "bash", step["name"]
