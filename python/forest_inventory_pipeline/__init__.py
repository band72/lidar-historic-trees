from importlib.metadata import PackageNotFoundError, version as _pkg_version

try:
    __version__ = _pkg_version("forest_inventory_pipeline")
except PackageNotFoundError:
    __version__ = "0.1.14"

from .cloud import Cloud
from .render import render

__all__ = ["Cloud", "render", "__version__"]
