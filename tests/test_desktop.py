"""Exercise the QGIS plugin in QGIS's separate Python runtime."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from alignment_checker.review_demo import demo
from alignment_checker.review_gis import write_review_gis

_NATIVE = """
import json
import sys
from pathlib import Path

from alignment_checker_review import classFactory
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow

app = QgsApplication([], False)
app.initQgis()
project = QgsProject.instance()

class Interface:
    def __init__(self):
        self.window = QMainWindow()
        self.window.resize(1000, 800)
        self.canvas = QgsMapCanvas(self.window)
        self.window.setCentralWidget(self.canvas)
        self.menu = self.window.menuBar().addMenu("Plugins")

    def mainWindow(self): return self.window
    def addPluginToMenu(self, menu, action): self.menu.addAction(action)
    def removePluginMenu(self, menu, action): self.menu.removeAction(action)
    def addDockWidget(self, area, dock): self.window.addDockWidget(area, dock)
    def removeDockWidget(self, dock): self.window.removeDockWidget(dock)
    def setActiveLayer(self, layer): self.canvas.setLayers(list(project.mapLayers().values()))
    def mapCanvas(self): return self.canvas

iface = Interface()
iface.window.show()
plugin = classFactory(iface)
plugin.initGui()
package = Path(sys.argv[1])
before = package.read_bytes()
plugin.open_export(package)
app.processEvents()
assert len(project.mapLayers()) == 3
assert all(layer.readOnly() for layer in project.mapLayers().values())
assert plugin.profile.grab().width() > 410
samples = plugin.export.layers["alignment_samples"]
comparison = plugin.export.layers["depth_comparison"]
assert comparison.renderer().classAttribute() == "change_class"
assert plugin.profile.series[3][20] is None

# A chart click at 25.5 km selects both map observations and identifies NoData.
area = plugin.profile._area()
QTest.mouseClick(plugin.profile, Qt.MouseButton.LeftButton, pos=QPoint(round(area.center().x()), round(area.center().y())))
assert plugin.active == 20
assert set(samples.selectedFeatureIds()) == {41, 42}
assert comparison.selectedFeatureIds() == [21]
assert "ground unknown (nodata_support)" in plugin.detail.text()
QTest.mouseClick(plugin.following, Qt.MouseButton.LeftButton)
assert plugin.active == 21

# Native map/table selections move the chart cursor in the opposite direction.
samples.selectByIds([39])
assert plugin.active == 19
assert set(samples.selectedFeatureIds()) == {39, 40}
comparison.selectByIds([1])
assert plugin.active == 0
assert plugin.profile.selected == 0

# Pass through the actual stdio MCP witness, then verify mismatches never move the map.
request = json.loads(sys.argv[2])
original_extent = iface.canvas.extent()
plugin.apply_navigation(json.dumps(request))
assert plugin.active == 20
extent = iface.canvas.extent()
assert extent.width() < original_extent.width()
assert abs(extent.center().x() - 25500) < 1e-8
assert abs(extent.center().y()) < 1e-8
for change in (
    {"action": "execute"},
    {"version": 2},
    {"version": True},
    {"canonical_s_m": 25501},
    {"option": {**request["option"], "terrain_source": "different revision"}},
    {"review": {**request["review"], "frame_revision": "other frame"}},
    {"path": "/tmp/another-review.gpkg"},
):
    try:
        plugin.apply_navigation(json.dumps({**request, **change}))
    except ValueError:
        assert plugin.active == 20
        assert iface.canvas.extent() == extent
    else:
        raise AssertionError(change)

extra = QgsVectorLayer("point?crs=EPSG:4326", "Unrelated layer", "memory")
project.addMapLayer(extra, False)
plugin.group.addLayer(extra)
plugin.open_export(package)
assert len(project.mapLayers()) == 4
assert project.mapLayer(extra.id()) is extra
assert plugin.group.parent() is not None
plugin.group.parent().removeChildNode(plugin.group)
app.processEvents()
plugin.open_export(package)
assert len(project.mapLayers()) == 4
project.removeMapLayer(plugin.export.layers["alignment_samples"].id())
assert plugin.dock is None
plugin.unload()
assert project.mapLayer(extra.id()) is extra
project.clear()
assert package.read_bytes() == before
"""


def test_desktop_profile_map_and_mcp(tmp_path: Path) -> None:
    """Check installation layout, map links, missing evidence and local zoom using native QGIS."""
    python = Path(os.environ.get("QGIS_PYTHON", "/usr/bin/python3"))
    if not python.is_file():
        pytest.skip("Set QGIS_PYTHON to an interpreter with the QGIS Python bindings.")
    env = {
        **os.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONPATH": os.pathsep.join(filter(None, (str(tmp_path), os.environ.get("PYTHONPATH")))),
    }
    probe = subprocess.run(  # noqa: S603 - test-configured native interpreter.
        [str(python), "-c", "from qgis.core import Qgis; print(Qgis.QGIS_VERSION_INT)"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(f"QGIS Python bindings unavailable in {python}")
    if not 34000 <= int(probe.stdout.strip()) < 50000:
        pytest.skip("The plugin supports QGIS versions 3.40 through 4.x.")
    pytest.importorskip("mcp.server.mcpserver", exc_type=ImportError)
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters

    root = Path(__file__).resolve().parents[1]
    plugin = root / "qgis_plugin" / "alignment_checker_review"
    archive_path = tmp_path / "alignment_checker_review.zip"
    with ZipFile(archive_path, "w") as archive:
        for path in sorted(plugin.iterdir()):
            if path.is_file():
                archive.write(path, path.relative_to(plugin.parent))
    with ZipFile(archive_path) as archive:
        archive.extractall(tmp_path)

    async def request() -> str:
        server = StdioServerParameters(
            command=sys.executable,
            args=[
                "-c",
                "from alignment_checker.review_demo import demo; "
                "from alignment_checker.review_mcp import serve_review; serve_review(demo(gap=True))",
            ],
            env={"PYTHONPATH": str(root / "src")},
        )
        async with Client(server, read_timeout_seconds=10) as client:
            result = await client.call_tool("review_desktop_navigation", {"s_m": 25500, "action": "zoom"})
            assert not result.is_error, result.content
            assert result.structured_content is not None
            return json.dumps(result.structured_content["navigation"])

    package = write_review_gis(demo(gap=True), tmp_path / "export")
    result = subprocess.run(  # noqa: S603 - test-configured native interpreter.
        [str(python), "-c", _NATIVE, str(package), asyncio.run(request())],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
