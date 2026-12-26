"""Wide, hollow, unbroken trunks may have fewer points per m^2 than fit.min_surface_density."""

import numpy as np
import pytest

from forest_inventory_pipeline.errors import FitError, ParameterError
from forest_inventory_pipeline.traits.dbh.robust_fit import FitParams, fit_stem, is_clear_trunk

BACKPACK = FitParams(min_surface_density=300.0)


def shell(r=0.30, density=180.0, seen=360.0, seed=0, noise=0.006, top=4.0):
    """The scanned surface of a trunk 1-4 m high with ``density`` points per m^2."""
    rng = np.random.default_rng(seed)
    n = int(density * np.radians(seen) * r * (top - 1.0))
    t = rng.uniform(0, np.radians(seen), n)
    q = r + rng.normal(0, noise, n)
    return np.c_[q * np.cos(t), q * np.sin(t), rng.uniform(1.0, top, n)]


@pytest.mark.parametrize("seed", range(4))
def test_a_wide_sparse_trunk_is_measured_as_a_warning(seed):
    sf = fit_stem(shell(seed=seed), BACKPACK)
    assert sf.dbh == pytest.approx(0.60, abs=0.02)
    assert any("points per m^2" in w and "300" in w for w in sf.warnings)


def test_the_rule_can_be_switched_off():
    with pytest.raises(FitError, match="sparse scatter"):
        fit_stem(shell(), FitParams(min_surface_density=300.0, sparse_trunk_min_dbh=0.0))


def test_a_dense_trunk_gets_no_sparse_warning():
    assert not any("per m^2" in w for w in fit_stem(shell(density=1500), BACKPACK).warnings)


@pytest.mark.parametrize(
    "points",
    [
        shell(r=0.10, density=200),  # too thin to see that it is hollow
        shell(density=55),  # too few points for any trunk
        shell(density=200, seen=120),  # a third of the circle
    ],
    ids=["thin", "very sparse", "one side"],
)
def test_unclear_sparse_objects_stay_rejected(points):
    with pytest.raises(FitError, match="not trunk-like"):
        fit_stem(points, BACKPACK)


def test_material_inside_or_just_outside_the_surface_is_not_a_clear_trunk():
    theta, rng = np.array([0.0, 0.0, 0.0, 0.0, 0.30]), np.random.default_rng(1)

    def clear(*extra):
        return is_clear_trunk(theta, np.vstack([shell(density=150), *extra]), 0.9, 150.0, BACKPACK)

    around = shell(r=0.35, density=150, noise=0.01, seed=2)
    filled = np.c_[rng.uniform(-0.12, 0.12, (600, 2)), rng.uniform(1.0, 4.0, 600)]
    assert clear() and not clear(around) and not clear(filled)


def test_random_scatter_is_never_accepted():
    accepted = 0
    for seed in range(40):
        rng = np.random.default_rng(seed)
        n = int(rng.integers(300, 1500))
        xy = rng.normal(0, rng.uniform(0.15, 0.5), (n, 2))
        try:
            fit_stem(np.c_[xy, rng.uniform(1.0, 4.0, n)], BACKPACK)
            accepted += 1
        except FitError:
            pass
    assert accepted == 0


def test_the_setting_is_validated():
    assert FitParams().sparse_trunk_min_dbh == 0.30
    for bad in (-0.1, 3.5):
        with pytest.raises(ParameterError, match="sparse_trunk_min_dbh"):
            FitParams(sparse_trunk_min_dbh=bad)


def test_a_tree_that_can_be_measured_without_the_rule_does_not_change():
    """Sparse at breast height only: completing over a taller window already measures it."""
    p, more = shell(density=250), shell(density=600, seed=9)
    p = np.vstack([p, more[np.abs(more[:, 2] - 1.3) > 0.25]])
    off = fit_stem(p, FitParams(min_surface_density=300.0, complete_partial_stems=True,
                                sparse_trunk_min_dbh=0.0))
    on = fit_stem(p, FitParams(min_surface_density=300.0, complete_partial_stems=True))
    assert off.dbh_method.startswith("taller window")
    assert (on.dbh, on.dbh_method, on.warnings) == (off.dbh, off.dbh_method, off.warnings)


def test_the_refit_above_corrected_ground_does_not_bring_the_rule_in():
    """The first fit stands when the refit fails without the rule (seen on the backpack map)."""
    from forest_inventory_pipeline import inventory as inv

    p = shell(density=600)
    band = np.abs(p[:, 2] - 1.35) < 0.25  # 10 cm up the band is sparse, at the first height not
    p = p[~(band & (p[:, 2] > 1.5)) | (np.random.default_rng(0).random(len(p)) < 0.3)]
    g = np.random.default_rng(1).uniform(-6, 6, (9000, 2))
    d = np.hypot(g[:, 0], g[:, 1])
    ground = np.c_[g, np.where(d < 0.45, 0.25, 0.0)]  # the model is 25 cm too high at the trunk
    limit = next(
        s for s in range(300, 700, 5)
        if _fits(p, s) and not _fits(p + [0, 0, 0.25], s)
    )
    off, on = (
        inv.fit_trees({1: p}, ground, FitParams(min_surface_density=limit, sparse_trunk_min_dbh=v))[0]
        for v in (0.0, 0.3)
    )
    assert off.fitted and (on.dbh, on.message) == (off.dbh, off.message)


def _fits(p, limit):
    try:
        fit_stem(p, FitParams(min_surface_density=limit, sparse_trunk_min_dbh=0.0))
        return True
    except FitError:
        return False
