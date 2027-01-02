"""Read and validate exported QGIS layers and local navigation requests."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from qgis.core import (
    NULL,
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsRendererCategory,
    QgsVectorLayer,
)

REVIEW_FIELDS = (
    "name",
    "project_id",
    "frame_id",
    "frame_revision",
    "design_level",
    "window_start_m",
    "window_end_m",
    "context_m",
)
SCHEMA_FIELDS = {
    "review_metadata": (*REVIEW_FIELDS, "schema_version", "horizontal_unit", "vertical_unit", "distance_basis"),
    "alignment_traces": ("start_m", "end_m", "role", "scope"),
    "alignment_samples": (
        "pair_id",
        "role",
        "canonical_s_m",
        "alignment_s_m",
        "alignment",
        "design_m",
        "ground_m",
        "terrain_source",
        "terrain_reason",
        "terrain_status",
    ),
    "depth_comparison": ("fid", "canonical_s_m", "scope", "delta_m", "change_class"),
}
MAX_NAVIGATION_BYTES = 32_768


def _number(value: object) -> float:
    if type(value) not in (float, int):
        raise ValueError("Expected a finite numeric sample.")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError("Expected a finite numeric sample.") from exc
    if not math.isfinite(number):
        raise ValueError("Expected a finite numeric sample.")
    return number


def _optional_number(value: object) -> float | None:
    return None if value is None or value == NULL else _number(value)


@dataclass(frozen=True)
class Observation:
    """One native sample location and its profile evidence."""

    fid: int
    alignment: str
    alignment_s_m: float
    east_m: float
    north_m: float
    design_m: float
    ground_m: float | None
    terrain_source: str
    reason: str

    def witness(self) -> dict[str, object]:
        """Return the identity fields included in a desktop navigation request."""
        return {
            "alignment": self.alignment,
            "alignment_s_m": self.alignment_s_m,
            "east_m": self.east_m,
            "north_m": self.north_m,
            "design_m": self.design_m,
            "ground_m": self.ground_m,
            "terrain_source": self.terrain_source,
        }


@dataclass(frozen=True)
class Pair:
    """Baseline and option observations keyed by a comparison feature."""

    fid: int
    station_m: float
    baseline: Observation
    option: Observation
    scope: str
    delta_m: float | None


@dataclass
class Export:
    """Layers and ordered observations for one local export."""

    metadata: dict[str, object]
    layers: dict[str, QgsVectorLayer]
    pairs: list[Pair]


def _style_layers(layers: dict[str, QgsVectorLayer]) -> None:
    for layer, field, entries in (
        (
            layers["depth_comparison"],
            "change_class",
            (
                ("increased", "Higher depth", "177,58,47", "triangle"),
                ("decreased", "Lower depth", "31,109,160", "triangle"),
                ("equal", "Equal depth", "105,105,105", "circle"),
                ("unverified", "Depth change unverified", "212,136,0", "cross2"),
            ),
        ),
        (
            layers["alignment_samples"],
            "terrain_status",
            (
                ("sampled", "Sampled ground", "44,110,99", "circle"),
                ("unverified", "Ground unverified", "212,136,0", "cross2"),
            ),
        ),
        (
            layers["alignment_traces"],
            "scope",
            (
                ("context", "Approach context", "124,132,138", "dash"),
                ("locked", "Locked length", "49,67,87", "solid"),
                ("editable", "Editable length", "0,125,111", "solid"),
                ("window_edge", "Window edge connector", "124,132,138", "dot"),
                ("edit_edge", "Edit edge connector", "0,125,111", "dot"),
            ),
        ),
    ):
        categories = []
        for value, label, color, shape in entries:
            symbol = (
                QgsLineSymbol.createSimple({"line_color": color, "line_style": shape, "line_width": "0.55"})
                if field == "scope"
                else QgsMarkerSymbol.createSimple({"color": color, "name": shape, "size": "2.4"})
            )
            categories.append(QgsRendererCategory(value, symbol, label))
        layer.setRenderer(QgsCategorizedSymbolRenderer(field, categories))


def load_export(path: Path) -> Export:
    """Load all layers needed for a linked review without modifying the export."""
    if not path.is_file() or path.suffix.lower() != ".gpkg":
        raise ValueError("Select a local review GeoPackage file.")
    if "|" in str(path):
        raise ValueError("The GeoPackage path contains the QGIS layer URI separator (|).")
    layers = {}
    options = QgsVectorLayer.LayerOptions()
    options.forceReadOnly = True
    options.loadDefaultStyle = False
    for name, fields in SCHEMA_FIELDS.items():
        layer = QgsVectorLayer(str(path.absolute()) + f"|layername={name}", name, "ogr", options)
        if not layer.isValid() or not set(fields).issubset(layer.fields().names()):
            raise ValueError(f"The GeoPackage is missing a valid {name} layer.")
        layer.setReadOnly(True)
        layers[name] = layer
    metadata_rows = list(layers.pop("review_metadata").getFeatures())
    if len(metadata_rows) != 1:
        raise ValueError("The GeoPackage must contain a single review metadata row.")
    metadata = metadata_rows[0]
    if (
        metadata["schema_version"],
        metadata["horizontal_unit"],
        metadata["vertical_unit"],
        metadata["distance_basis"],
    ) != (1, "m", "m", "ground"):
        raise ValueError("The desktop reviewer requires review schema 1 in ground metres.")
    for name, layer in layers.items():
        if not layer.crs().isValid():
            raise ValueError(f"The {name} layer has an invalid CRS.")
    observations = {}
    for feature in layers["alignment_samples"].getFeatures():
        geom = feature.geometry()
        if geom.isEmpty() or geom.wkbType() != Qgis.WkbType.Point:
            raise ValueError("An alignment sample has no valid XY position.")
        xy = geom.asPoint()
        station = _number(feature["canonical_s_m"])
        key = (feature["pair_id"], feature["role"])
        if key in observations:
            raise ValueError("A sample pair repeats a role.")
        reason = feature["terrain_reason"]
        observations[key] = (
            station,
            Observation(
                feature.id(),
                str(feature["alignment"]),
                _number(feature["alignment_s_m"]),
                _number(xy.x()),
                _number(xy.y()),
                _number(feature["design_m"]),
                _optional_number(feature["ground_m"]),
                str(feature["terrain_source"]),
                "" if reason == NULL else str(reason),
            ),
        )
    pairs = []
    for feature in layers["depth_comparison"].getFeatures():
        station = _number(feature["canonical_s_m"])
        try:
            baseline_station, baseline = observations.pop((feature["fid"], "baseline"))
            option_station, option = observations.pop((feature["fid"], "option"))
        except KeyError as exc:
            raise ValueError("A comparison row is missing one of its paired samples.") from exc
        if station != baseline_station or station != option_station:
            raise ValueError("A comparison row and its samples disagree on canonical chainage.")
        pairs.append(
            Pair(feature.id(), station, baseline, option, str(feature["scope"]), _optional_number(feature["delta_m"]))
        )
    pairs.sort(key=lambda pair: pair.station_m)
    if not pairs or observations or len({pair.station_m for pair in pairs}) != len(pairs):
        raise ValueError("The GeoPackage does not contain unique, complete sample pairs.")
    _style_layers(layers)
    return Export({name: metadata[name] for name in REVIEW_FIELDS}, layers, pairs)


def _strict_match(value: object, expected: object) -> bool:
    if isinstance(expected, dict):
        return (
            isinstance(value, dict)
            and value.keys() == expected.keys()
            and all(_strict_match(value[key], item) for key, item in expected.items())
        )
    if type(expected) in (int, float):
        return type(value) in (float, int) and value == expected
    return type(value) is type(expected) and value == expected


def match_navigation(payload: str, export: Export) -> tuple[int, bool]:
    """Resolve one bounded navigation request against the currently loaded export."""
    if len(payload.encode()) > MAX_NAVIGATION_BYTES:
        raise ValueError("The navigation request is too large.")
    try:
        request = json.loads(payload)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Paste the JSON navigation object from the MCP tool.") from exc
    if not isinstance(request, dict) or request.get("action") not in ("select", "zoom"):
        raise ValueError("The navigation request must select or zoom to one sample.")
    station = _number(request.get("canonical_s_m"))
    for index, pair in enumerate(export.pairs):
        if station == pair.station_m:
            expected = {
                "version": 1,
                "action": request["action"],
                "canonical_s_m": pair.station_m,
                "review": export.metadata,
                "baseline": pair.baseline.witness(),
                "option": pair.option.witness(),
            }
            if _strict_match(request, expected):
                return index, request["action"] == "zoom"
            break
    raise ValueError("The request does not match a sample in this review export.")
