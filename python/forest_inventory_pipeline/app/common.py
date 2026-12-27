"""Small helpers shared by the app's pages."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from forest_inventory_pipeline.errors import FIPError
from forest_inventory_pipeline.utils import logger


def app_version() -> str:
    """Installed VERSION file, falling back to package metadata for source runs."""
    import sys
    from importlib.metadata import PackageNotFoundError, version

    version_file = Path(sys.executable).resolve().parent / "VERSION"
    try:
        installed = version_file.read_text(encoding="utf-8").strip()
        if installed:
            return installed
    except OSError:
        pass
    try:
        return version("forest_inventory_pipeline")
    except PackageNotFoundError:
        return "development"


def fail(stage: str, exc: Exception) -> None:
    """Show a pipeline error to the user and log it (traceback for unexpected ones)."""
    if isinstance(exc, FIPError):
        logger.error(f"{stage}: {exc}")
        st.error(f"**{stage} failed:** {exc}")
    else:
        logger.exception(f"{stage}: unexpected error")
        st.error(
            f"**{stage} failed unexpectedly:** {type(exc).__name__}: {exc}. Details are in the log tab."
        )
