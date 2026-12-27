# MIT License
#
# Copyright (c) 2024 Meher Malladi, Luca Lobefaro, Tiziano Guadagnino, Cyrill Stachniss
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""Settings of the ground and segmentation stages (the fit's are in traits/dbh/robust_fit.py)."""

from __future__ import annotations

from dataclasses import dataclass

from .errors import ParameterError


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ParameterError(msg)


@dataclass
class GroundParams:
    """Cloth Simulation Filter + IDW normalization parameters."""

    cloth_resolution: float = 0.5
    class_threshold: float = 0.5
    rigidness: int = 3
    time_step: float = 0.65
    iterations: int = 500
    slope_smooth: bool = False
    idw_k: int = 5
    idw_p: float = 2.0
    idw_rmax: float = 10.0
    #: drop CSF "ground" points this far above the local terrain (None disables)
    refine_tolerance: float | None = 0.15
    refine_cell: float = 1.0
    #: where ground comes from: "auto" (the file's ASPRS ground class if present, else CSF),
    #: "csf" (always run the Cloth Simulation Filter), "classification" (require class 2)
    source: str = "auto"

    def __post_init__(self):
        _require(
            self.source in ("auto", "csf", "classification"),
            f"source must be auto, csf or classification, got {self.source!r}",
        )
        _require(
            self.refine_tolerance is None or 0.01 <= self.refine_tolerance <= 2,
            f"refine_tolerance must be None or in [0.01, 2] m, got {self.refine_tolerance}",
        )
        _require(
            0.1 <= self.refine_cell <= 20,
            f"refine_cell must be in [0.1, 20] m, got {self.refine_cell}",
        )
        _require(
            0.05 <= self.cloth_resolution <= 10,
            f"cloth_resolution must be in [0.05, 10] m, got {self.cloth_resolution}",
        )
        _require(
            0.01 <= self.class_threshold <= 5,
            f"class_threshold must be in [0.01, 5] m, got {self.class_threshold}",
        )
        _require(self.rigidness in (1, 2, 3), f"rigidness must be 1, 2 or 3, got {self.rigidness}")
        _require(
            0.01 <= self.time_step <= 2, f"time_step must be in [0.01, 2], got {self.time_step}"
        )
        _require(
            10 <= self.iterations <= 5000,
            f"iterations must be in [10, 5000], got {self.iterations}",
        )
        _require(1 <= self.idw_k <= 64, f"idw_k must be in [1, 64], got {self.idw_k}")
        _require(0 < self.idw_p <= 10, f"idw_p must be in (0, 10], got {self.idw_p}")
        _require(self.idw_rmax > 0, f"idw_rmax must be > 0, got {self.idw_rmax}")


@dataclass
class SegmentParams:
    """Quickshift++ instance segmentation on a height slice of the normalized cloud."""

    k: int = 150
    beta: float = 0.5
    voxel_size: float | None = 0.15
    min_z: float = 1.0
    max_z: float | None = 4.0
    upsample: bool = True
    min_tree_points: int = 50
    #: stop before the k-NN query when its neighbour arrays would not fit in free memory;
    #: ``fip inventory --no-memory-check`` turns this off together with the other memory guards
    memory_check: bool = True
    #: search cluster cores on the lower trunk (1.0-2.2 m) only, instead of in the whole slice
    lower_trunk_cores: bool = False

    def __post_init__(self):
        _require(
            isinstance(self.lower_trunk_cores, bool),
            f"lower_trunk_cores must be true or false, got {self.lower_trunk_cores!r}",
        )
        _require(2 <= self.k <= 2000, f"k must be in [2, 2000], got {self.k}")
        _require(0 < self.beta < 1, f"beta must be in (0, 1), got {self.beta}")
        _require(
            self.voxel_size is None or 0.005 <= self.voxel_size <= 2,
            f"voxel_size must be None or in [0.005, 2] m, got {self.voxel_size}",
        )
        _require(self.min_z >= 0, f"min_z must be >= 0, got {self.min_z}")
        _require(
            self.max_z is None or self.max_z > self.min_z,
            f"max_z must be > min_z, got {self.max_z} <= {self.min_z}",
        )
        _require(
            self.min_tree_points >= 3, f"min_tree_points must be >= 3, got {self.min_tree_points}"
        )
