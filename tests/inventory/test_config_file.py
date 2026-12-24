"""config/inventory.yaml is documented as listing every setting at its default."""

import dataclasses
from pathlib import Path

import pytest

from forest_inventory_pipeline import inventory as inv
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams

yaml = pytest.importorskip("yaml")
CONFIG = Path(__file__).parents[2] / "config" / "inventory.yaml"
SECTIONS = (("ground", inv.GroundParams), ("segment", inv.SegmentParams), ("fit", FitParams))


@pytest.mark.parametrize("section, cls", SECTIONS)
def test_every_setting_is_listed_with_its_default(section, cls):
    listed = yaml.safe_load(CONFIG.read_text())[section]
    defaults = cls()
    fields = [f.name for f in dataclasses.fields(cls)]
    assert [k for k in fields if k not in listed] == [], "add the new setting to config/inventory.yaml"
    assert [k for k in listed if k not in fields] == [], "setting no longer exists"
    differs = {k: (v, getattr(defaults, k)) for k, v in listed.items()
               if v is not None and getattr(defaults, k) != v}
    assert not differs, f"file value vs code default: {differs}"
    cls(**listed)  # and it is valid
