"""Connect a QGIS map and longitudinal profile for one review export."""

from pathlib import Path

from qgis.core import QgsCsException, QgsPointXY, QgsProject, QgsRectangle
from qgis.gui import QgisInterface
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

from .data import Export, Observation, load_export, match_navigation
from .profile import SERIES, Profile

MENU = "Alignment Checker Review"


def _metres(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.12g} m"


def _sample_line(name: str, point: Observation) -> str:
    return (
        f"{name} {point.alignment} · native chainage {_metres(point.alignment_s_m)} · "
        f"XY ({point.east_m:.12g}, {point.north_m:.12g}) · "
        f"design {_metres(point.design_m)} · ground {_metres(point.ground_m)}"
        + (f" ({point.reason})" if point.reason else "")
        + f" · {point.terrain_source}"
    )


class ReviewPlugin:
    """Expose an offline review dock and map tools in QGIS."""

    def __init__(self, iface: QgisInterface) -> None:
        self.iface = iface
        self.project = QgsProject.instance()
        self.export: Export | None = None
        self.dock: QDockWidget | None = None
        self.action: QAction | None = None
        self.layer_ids: list[str] = []
        self.group = None
        self.active: int | None = None
        self.syncing = False

    def initGui(self) -> None:
        """Register the local export picker in the QGIS Plugins menu."""
        self.action = QAction("Open Review GeoPackage…", self.iface.mainWindow())
        self.action.triggered.connect(self.choose_export)
        self.iface.addPluginToMenu(MENU, self.action)
        self.project.layersWillBeRemoved["QStringList"].connect(self._layers_removing)

    def unload(self) -> None:
        """Disconnect review controls and remove the menu action."""
        self.project.layersWillBeRemoved["QStringList"].disconnect(self._layers_removing)
        self._close_panel()
        if self.action is not None:
            self.iface.removePluginMenu(MENU, self.action)
            self.action.deleteLater()
            self.action = None

    def _close_panel(self) -> None:
        if self.export is not None:
            self.export.layers["alignment_samples"].selectionChanged.disconnect(self._sample_selection)
            self.export.layers["depth_comparison"].selectionChanged.disconnect(self._comparison_selection)
        self.export = None
        self.active = None
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

    def _layers_removing(self, layer_ids: list[str]) -> None:
        if set(layer_ids).intersection(self.layer_ids):
            self._close_panel()
            self.layer_ids = [layer_id for layer_id in self.layer_ids if layer_id not in layer_ids]

    def choose_export(self) -> None:
        """Prompt for an exported local review and show validation errors."""
        path, _ = QFileDialog.getOpenFileName(
            self.iface.mainWindow(), "Open Review GeoPackage", "", "GeoPackage (*.gpkg)"
        )
        if path:
            try:
                self.open_export(Path(path))
            except ValueError as exc:
                self.iface.messageBar().pushWarning(MENU, str(exc))

    def open_export(self, path: Path) -> None:
        """Open validated review layers and the linked profile dock."""
        export = load_export(path)
        root = self.project.layerTreeRoot()
        previous_group = self.group
        previous_ids, self.layer_ids = self.layer_ids, []
        self._close_panel()
        self.project.removeMapLayers(previous_ids)
        if previous_group is not None and not sip.isdeleted(previous_group):
            parent = previous_group.parent()
            if parent is not None and not previous_group.children():
                parent.removeChildNode(previous_group)
        self.export = export
        self.group = root.insertGroup(0, str(export.metadata["name"]))
        self.layer_ids = []
        for name in ("depth_comparison", "alignment_samples", "alignment_traces"):
            layer = export.layers[name]
            self.project.addMapLayer(layer, False)
            self.group.addLayer(layer)
            self.layer_ids.append(layer.id())
        self.sample_indexes = {
            sample.fid: index for index, pair in enumerate(export.pairs) for sample in (pair.baseline, pair.option)
        }
        self.comparison_indexes = {pair.fid: index for index, pair in enumerate(export.pairs)}
        self._open_panel(export)
        export.layers["alignment_samples"].selectionChanged.connect(self._sample_selection)
        export.layers["depth_comparison"].selectionChanged.connect(self._comparison_selection)
        canvas = self.iface.mapCanvas()
        layer = export.layers["alignment_samples"]
        self.iface.setActiveLayer(layer)
        if len(self.project.mapLayers()) == len(self.layer_ids):
            self.project.setCrs(layer.crs())
        try:
            extent = canvas.mapSettings().layerExtentToOutputExtent(layer, layer.extent())
        except QgsCsException:
            self.iface.messageBar().pushWarning(MENU, "The review CRS cannot be transformed to the map CRS.")
            return
        if extent.width() == 0 or extent.height() == 0:
            extent.grow(max(extent.width(), extent.height(), 1.0) * 0.04)
        canvas.setExtent(extent)
        canvas.refresh()

    def _open_panel(self, export: Export) -> None:
        self.dock = QDockWidget(MENU, self.iface.mainWindow())
        self.dock.setObjectName("alignment_checker_review")
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.profile = Profile(export)
        self.profile.sample_chosen.connect(self.select)
        self.detail = QLabel("Select a sample in the chart or map.")
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.profile)
        legend = QLabel(
            " &nbsp; ".join(f'<span style="color:{color}">{name}</span>' for name, color, _, _, _ in SERIES)
        )
        legend.setStyleSheet("background: white; padding: 4px")
        layout.addWidget(legend)
        controls = QHBoxLayout()
        self.previous = QPushButton("Previous sample")
        self.previous.clicked.connect(lambda: self._step(-1))
        self.following = QPushButton("Next sample")
        self.following.clicked.connect(lambda: self._step(1))
        self.zoom = QPushButton("Zoom map to pair")
        self.zoom.clicked.connect(self.zoom_to_selection)
        reset = QPushButton("Reset chart zoom")
        reset.clicked.connect(self.profile.reset_view)
        request = QPushButton("Apply navigation JSON…")
        request.clicked.connect(self._paste_navigation)
        for button in (self.previous, self.following, self.zoom, reset, request):
            controls.addWidget(button)
        self.zoom.setEnabled(False)
        layout.addLayout(controls)
        layout.addWidget(self.detail)
        self.dock.setWidget(panel)
        self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.dock)
        self.dock.show()

    def _step(self, delta: int) -> None:
        if self.export is not None:
            index = 0 if self.active is None else self.active + delta
            self.select(max(0, min(index, len(self.export.pairs) - 1)))

    def _sample_selection(self, chosen: list[int], removed: list[int], clear: bool) -> None:
        self._from_map("alignment_samples", self.sample_indexes, chosen)

    def _comparison_selection(self, chosen: list[int], removed: list[int], clear: bool) -> None:
        self._from_map("depth_comparison", self.comparison_indexes, chosen)

    def _from_map(self, layer: str, indexes: dict[int, int], chosen: list[int]) -> None:
        if self.syncing or self.export is None:
            return
        ids = self.export.layers[layer].selectedFeatureIds()
        candidates = {indexes[fid] for fid in chosen if fid in ids}
        if not candidates:
            candidates = {indexes[fid] for fid in ids}
        self.select(min(candidates) if candidates else None)

    def select(self, index: int | None) -> None:
        """Synchronise both map layers with the highlighted profile pair."""
        if self.export is None:
            return
        self.active = index
        self.profile.select(index)
        self.zoom.setEnabled(index is not None)
        self.previous.setEnabled(index is None or index > 0)
        self.following.setEnabled(index is None or index < len(self.export.pairs) - 1)
        pair = None if index is None else self.export.pairs[index]
        self.syncing = True
        try:
            self.export.layers["alignment_samples"].selectByIds(
                [] if pair is None else [pair.baseline.fid, pair.option.fid]
            )
            self.export.layers["depth_comparison"].selectByIds([] if pair is None else [pair.fid])
        finally:
            self.syncing = False
        self.detail.setText(
            "Select a sample in the chart or map."
            if pair is None
            else f"Chainage {_metres(pair.station_m)} · {pair.scope} · depth change {_metres(pair.delta_m)}\n"
            f"{_sample_line('Baseline', pair.baseline)}\n{_sample_line('Option', pair.option)}"
        )

    def zoom_to_selection(self) -> None:
        """Use QGIS to zoom to the selected baseline and option positions."""
        if self.export is None or self.active is None:
            return
        layer = self.export.layers["alignment_samples"]
        canvas = self.iface.mapCanvas()
        settings = canvas.mapSettings()

        def position(point: Observation) -> QgsPointXY:
            return settings.layerToMapCoordinates(layer, QgsPointXY(point.east_m, point.north_m))

        pair = self.export.pairs[self.active]
        try:
            a, b = position(pair.baseline), position(pair.option)
            neighbours = self.export.pairs[max(0, self.active - 1) : self.active + 2]
            spacing = max(a.distance(position(other.baseline)) for other in neighbours)
        except QgsCsException:
            self.iface.messageBar().pushWarning(MENU, "The review CRS cannot be transformed to the map CRS.")
            return
        extent = QgsRectangle(a, b)
        padding = max(a.distance(b) * 0.15, spacing * 0.25)
        if padding == 0:
            padding = max(canvas.extent().width(), canvas.extent().height()) * 0.1
        extent.grow(padding)
        canvas.setExtent(extent)
        canvas.refresh()

    def apply_navigation(self, text: str) -> None:
        """Apply a matching local request after the user explicitly pastes it."""
        if self.export is None:
            raise ValueError("Load the corresponding review GeoPackage first.")
        index, zoom = match_navigation(text, self.export)
        self.select(index)
        if zoom:
            self.zoom_to_selection()

    def _paste_navigation(self) -> None:
        text, accepted = QInputDialog.getMultiLineText(
            self.dock, "Apply navigation", "Paste the navigation object returned by review_desktop_navigation."
        )
        if accepted:
            try:
                self.apply_navigation(text)
            except ValueError as exc:
                self.iface.messageBar().pushWarning(MENU, str(exc))
