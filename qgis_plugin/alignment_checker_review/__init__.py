"""QGIS entry point for the alignment screening reviewer."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from qgis.gui import QgisInterface

    from .plugin import ReviewPlugin


def classFactory(iface: QgisInterface) -> ReviewPlugin:
    """Construct the plugin using the interface supplied by QGIS."""
    from .plugin import ReviewPlugin

    return ReviewPlugin(iface)
