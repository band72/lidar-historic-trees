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
import numpy as np
from scipy.spatial import cKDTree

from ..cloud import Cloud
from ..utils import logger
from .quickshiftpp import QuickshiftPP
from ..utils.decorators import log_scalars_in_arguments


#: height range (above ground) in which 2D cores are searched with ``lower_trunk_cores``
CORE_Z_MIN = 1.0
CORE_Z_MAX = 2.2
#: points above the core slice follow the stem below them if one lies within this XY distance (m);
#: wide enough for a trunk leaning up to ~30 degrees over the rest of the slice
CARRY_UP_RADIUS = 1.0


def _carry_labels_up(points: np.ndarray, instance: np.ndarray, lower: np.ndarray) -> np.ndarray:
    """
    Give points above the core slice the label of the nearest labelled lower-slice point.

    Cores exist only in the lower slice, so a point higher up has no core of its own and the
    3D density ascent can carry it to a neighbouring tree's core (a stem is then cut off at the
    top of the core slice). A stem is close to vertical, so the stem below is the better guess.
    Points with no lower-slice point within ``CARRY_UP_RADIUS`` keep their 3D assignment.
    """
    upper = points[:, 2] > CORE_Z_MAX
    anchors = lower & (instance >= 0)
    if not upper.any() or not anchors.any():
        return instance
    dist, idx = cKDTree(points[anchors, :2]).query(
        points[upper, :2], k=1, distance_upper_bound=CARRY_UP_RADIUS, workers=-1
    )
    found = np.isfinite(dist)
    out = instance.copy()
    upper_ids = np.flatnonzero(upper)[found]
    out[upper_ids] = instance[anchors][idx[found]]
    return out


@log_scalars_in_arguments()
def project_2d_then_cluster_3d(
    cloud: Cloud,
    k: int = 150,
    beta: float = 0.5,
    epsilon: float = 0.0,
    knn_algo: str = "kd_tree",
    leaf_size: int = 30,
    lower_trunk_cores: bool = False,
) -> Cloud:
    """
    Uses quickshift. First clusters cores on a 2d ground projection. Then clusters to cores in 3d.

    :param cloud: the cloud to cluster
    :param k: number of nearest neighbours
    :param beta: quickshift density parameter. 1. clusters everything as one, 0 every point as one.
    :param epsilon: unused
    :param knn_algo: kd_tree will suffice. alternative is ball_tree for high dimensional cases.
    :param leaf_size: kd_tree leaf size
    :param lower_trunk_cores: search cores between CORE_Z_MIN and CORE_Z_MAX only, instead of in
        the whole slice. Off by default: it lost real trees (see docs/how-it-works.md)
    :returns: cloud with an instance attribute and colors colorized by instance.
    """
    qspp = QuickshiftPP(k=k, beta=beta, epsilon=epsilon, knn_algo=knn_algo, leaf_size=leaf_size)
    points = cloud.points
    z = points[:, 2]
    lower = (z >= CORE_Z_MIN) & (z <= CORE_Z_MAX)
    if lower_trunk_cores and int(lower.sum()) >= k + 1:
        # Lower trunks are less contaminated by crowns, whose large dense core regions can pull
        # neighboring stems into one instance. Core labels are mapped back to the full point
        # vector before assignment, preserving Quickshift++'s index contract.
        # k counts neighbours in the whole slice; with only part of the points kept, the same k
        # would reach proportionally farther in XY and bridge neighbouring stems, so scale it (square root: linear scaling lost real shed-row posts)
        k_core = max(10, min(k, int(round(k * np.sqrt(lower.sum() / len(points))))))
        core_labels = qspp.cluster_cores(points[lower, :2], k=k_core)
        cores = np.full(len(points), -1, dtype=np.int32)
        cores[lower] = core_labels
        instance = _carry_labels_up(points, qspp.cluster_to_cores(points, cores), lower)
    else:
        # the original search; also used when the lower slice is too sparse
        cores = qspp.cluster_cores(points[:, :2])
        instance = qspp.cluster_to_cores(points, cores)
    # NOTE: qs currently returns -1 for noise points
    logger.info(f"point cloud has {len(np.unique(instance))} clusters")
    cluster_cloud = cloud.clone()
    cluster_cloud.instance = instance
    return cluster_cloud
