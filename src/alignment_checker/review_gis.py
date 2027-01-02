"""Export sampled corridor review evidence to GeoPackage and QGIS styles."""

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from struct import pack
from xml.etree.ElementTree import Element, SubElement, indent, tostring

from ._validation import finite_number
from .project import DistanceBasis

# Use the same CRS validation and package-local SRS convention as the earthworks export.
from .result_export import _SRS_ID, _WGS84, _crs_wkt  # pyright: ignore[reportPrivateUsage]
from .review import Point, Review, Row

_SCHEMA = """
PRAGMA application_id = 1196444487;
PRAGMA user_version = 10301;
CREATE TABLE gpkg_spatial_ref_sys (
    srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
    organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
    definition TEXT NOT NULL, description TEXT
);
CREATE TABLE gpkg_contents (
    table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
    description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
    srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id)
);
CREATE TABLE gpkg_geometry_columns (
    table_name TEXT NOT NULL UNIQUE REFERENCES gpkg_contents(table_name), column_name TEXT NOT NULL,
    geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL REFERENCES gpkg_spatial_ref_sys(srs_id),
    z TINYINT NOT NULL, m TINYINT NOT NULL, PRIMARY KEY (table_name, column_name)
);
CREATE TABLE review_metadata (
    fid INTEGER PRIMARY KEY, name TEXT NOT NULL, schema_version INTEGER NOT NULL,
    purpose TEXT NOT NULL, project_id TEXT NOT NULL, frame_id TEXT NOT NULL, frame_revision TEXT NOT NULL,
    vertical_datum TEXT NOT NULL, horizontal_unit TEXT NOT NULL, vertical_unit TEXT NOT NULL,
    distance_basis TEXT NOT NULL, coordinate_epoch REAL, requires_coordinate_epoch BOOLEAN NOT NULL,
    design_level TEXT NOT NULL, window_start_m REAL NOT NULL, window_end_m REAL NOT NULL, context_m REAL NOT NULL
);
CREATE TABLE editable_intervals (
    fid INTEGER PRIMARY KEY, start_m REAL NOT NULL, end_m REAL NOT NULL
);
CREATE TABLE alignment_samples (
    fid INTEGER PRIMARY KEY, geom POINT NOT NULL, pair_id INTEGER NOT NULL REFERENCES depth_comparison(fid),
    role TEXT NOT NULL, alignment TEXT NOT NULL, canonical_s_m REAL NOT NULL, alignment_s_m REAL NOT NULL,
    scope TEXT NOT NULL, design_m REAL NOT NULL, ground_m REAL, depth_m REAL,
    terrain_source TEXT NOT NULL, terrain_resolution_m REAL NOT NULL,
    terrain_status TEXT NOT NULL, terrain_reason TEXT, UNIQUE (pair_id, role)
);
CREATE TABLE alignment_traces (
    fid INTEGER PRIMARY KEY, geom LINESTRING NOT NULL,
    from_sample INTEGER NOT NULL REFERENCES alignment_samples(fid),
    to_sample INTEGER NOT NULL REFERENCES alignment_samples(fid),
    role TEXT NOT NULL, alignment TEXT NOT NULL, start_m REAL NOT NULL, end_m REAL NOT NULL,
    scope TEXT NOT NULL
);
CREATE TABLE depth_comparison (
    fid INTEGER PRIMARY KEY, geom POINT NOT NULL, canonical_s_m REAL NOT NULL UNIQUE,
    scope TEXT NOT NULL, baseline_alignment TEXT NOT NULL, option_alignment TEXT NOT NULL,
    baseline_depth_m REAL, option_depth_m REAL, delta_m REAL,
    comparison_status TEXT NOT NULL, change_class TEXT NOT NULL
);
CREATE TABLE terrain_offsets (
    fid INTEGER PRIMARY KEY, sample_id INTEGER NOT NULL REFERENCES alignment_samples(fid),
    offset_m REAL NOT NULL, ground_m REAL, terrain_status TEXT NOT NULL
);
"""
_HEADER = pack("<2sBBi", b"GP", 0, 1, _SRS_ID)
type XY = tuple[float, float]


def _geometry(points: tuple[XY, ...]) -> bytes:
    if len(points) == 1:
        return _HEADER + pack("<BIdd", 1, 1, *points[0])
    return _HEADER + pack("<BII", 1, 2, len(points)) + b"".join(pack("<dd", *p) for p in points)


def _xy(point: Point) -> XY:
    return finite_number(point.east_m, "easting"), finite_number(point.north_m, "northing")


def _scope(review: Review, start: float, end: float) -> str:
    window = review.window
    if end < window.start_m or start > window.end_m:
        return "context"
    if start < window.start_m or end > window.end_m:
        return "window_edge"
    if start == end:
        return "editable" if any(a < start < b for a, b in window.editable) else "locked"
    if any(a <= start and end <= b for a, b in window.editable):
        return "editable"
    if any(start < b and end > a for a, b in window.editable):
        return "edit_edge"
    return "locked"


def _change_class(delta: float | None) -> str:
    if delta is None:
        return "unverified"
    if delta > 0:
        return "increased"
    if delta < 0:
        return "decreased"
    return "equal"


def _register_layer(
    db: sqlite3.Connection, name: str, description: str, geometry: str | None = None, points: Iterable[XY] = ()
) -> None:
    bounds: tuple[float | None, ...] = (None, None, None, None)
    coordinates = tuple(points)
    if coordinates:
        x, y = zip(*coordinates, strict=True)
        bounds = min(x), min(y), max(x), max(y)
    db.execute(
        "INSERT INTO gpkg_contents (table_name, data_type, identifier, description, min_x, min_y, max_x, max_y, srs_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (name, "features" if geometry else "attributes", name, description, *bounds, _SRS_ID if geometry else None),
    )
    if geometry:
        db.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, 0, 0)", (name, geometry, _SRS_ID))


def _write_metadata(db: sqlite3.Connection, review: Review, definition: str) -> None:
    frame = review.frame
    db.executemany(
        "INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, ?)",
        (
            ("Undefined Cartesian", -1, "NONE", -1, "undefined", None),
            ("Undefined Geographic", 0, "NONE", 0, "undefined", None),
            ("WGS 84", 4326, "EPSG", 4326, _WGS84, None),
            (frame.ref.entity_id, _SRS_ID, "NONE", _SRS_ID, definition, "Author-supplied frame"),
        ),
    )
    db.execute(
        "INSERT INTO review_metadata VALUES (1, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            review.name,
            "Sampled feasibility screening",
            frame.ref.project_id,
            frame.ref.entity_id,
            frame.ref.revision_id,
            frame.vertical_datum,
            frame.horizontal_unit,
            frame.vertical_unit,
            frame.distance_basis.value,
            frame.coordinate_epoch,
            frame.requires_coordinate_epoch,
            review.level,
            review.window.start_m,
            review.window.end_m,
            review.window.context_m,
        ),
    )
    db.executemany("INSERT INTO editable_intervals (start_m, end_m) VALUES (?, ?)", review.window.editable)


def _write_samples(db: sqlite3.Connection, review: Review, pair_id: int, row: Row) -> None:
    station = finite_number(row.s_m, "canonical ground distance")
    scope = _scope(review, station, station)
    delta = row.delta_m
    db.execute(
        "INSERT INTO depth_comparison VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            pair_id,
            _geometry((_xy(row.option),)),
            station,
            scope,
            row.baseline.alignment,
            row.option.alignment,
            row.baseline.depth_m,
            row.option.depth_m,
            delta,
            "unverified" if delta is None else "sampled",
            _change_class(delta),
        ),
    )
    for index, (role, point) in enumerate((("baseline", row.baseline), ("option", row.option))):
        sample_id = 2 * pair_id - 1 + index
        db.execute(
            "INSERT INTO alignment_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sample_id,
                _geometry((_xy(point),)),
                pair_id,
                role,
                point.alignment,
                station,
                finite_number(point.s_m, "alignment ground distance"),
                scope,
                finite_number(point.design_m, "design elevation"),
                point.ground_m,
                point.depth_m,
                point.source,
                finite_number(point.resolution_m, "terrain resolution"),
                "unverified" if point.ground_m is None else "sampled",
                point.reason,
            ),
        )
        db.executemany(
            "INSERT INTO terrain_offsets (sample_id, offset_m, ground_m, terrain_status) VALUES (?, ?, ?, ?)",
            (
                (
                    sample_id,
                    finite_number(offset, "section offset"),
                    None if ground is None else finite_number(ground, "offset ground elevation"),
                    "unverified" if ground is None else "sampled",
                )
                for offset, ground in point.offsets
            ),
        )


def _write_traces(db: sqlite3.Connection, review: Review) -> tuple[XY, ...]:
    extent_coordinates: list[XY] = []
    for pair_id, (left, right) in enumerate(pairwise(review.rows), 1):
        for index, (role, start, end) in enumerate(
            (("baseline", left.baseline, right.baseline), ("option", left.option, right.option))
        ):
            coordinates = _xy(start), _xy(end)
            if coordinates[0] == coordinates[1] or start.alignment != end.alignment:
                continue
            sample_id = 2 * pair_id - 1 + index
            db.execute(
                "INSERT INTO alignment_traces (geom, from_sample, to_sample, role, alignment, start_m, end_m, scope) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    _geometry(coordinates),
                    sample_id,
                    sample_id + 2,
                    role,
                    start.alignment,
                    left.s_m,
                    right.s_m,
                    _scope(review, left.s_m, right.s_m),
                ),
            )
            extent_coordinates.extend(coordinates)
    return tuple(extent_coordinates)


def _write_package(path: Path, review: Review, definition: str) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(_SCHEMA)
        _write_metadata(db, review, definition)
        for pair_id, row in enumerate(review.rows, 1):
            _write_samples(db, review, pair_id, row)
        _register_layer(db, "review_metadata", "Review window, frame, vertical reference and purpose")
        _register_layer(db, "editable_intervals", "Editable intervals in canonical ground metres")
        _register_layer(db, "terrain_offsets", "Native section offsets in metres, positive left")
        _register_layer(
            db,
            "alignment_samples",
            "Baseline and option sample positions and terrain evidence",
            "POINT",
            (_xy(point) for row in review.rows for point in (row.baseline, row.option)),
        )
        _register_layer(
            db,
            "depth_comparison",
            "Paired sampled design-minus-ground changes at option positions",
            "POINT",
            (_xy(row.option) for row in review.rows),
        )
        _register_layer(
            db,
            "alignment_traces",
            "Straight connectors between consecutive samples",
            "LINESTRING",
            _write_traces(db, review),
        )


def _write_style(path: Path, attribute: str, geometry: str, categories: tuple[tuple[str, str, str, str], ...]) -> None:
    root = Element("qgis", {"version": "3.40.6", "styleCategories": "Symbology"})
    renderer = SubElement(root, "renderer-v2", {"type": "categorizedSymbol", "attr": attribute})
    category_list = SubElement(renderer, "categories")
    symbols = SubElement(renderer, "symbols")
    for i, (value, label, color, style) in enumerate(categories):
        symbol_id = str(i)
        SubElement(
            category_list,
            "category",
            {"value": value, "type": "string", "label": label, "symbol": symbol_id, "render": "true"},
        )
        symbol = SubElement(symbols, "symbol", {"type": geometry, "name": symbol_id, "alpha": "1"})
        simple_class = "SimpleLine" if geometry == "line" else "SimpleMarker"
        layer = SubElement(symbol, "layer", {"class": simple_class, "enabled": "1", "pass": "0"})
        options = SubElement(layer, "Option", {"type": "Map"})
        properties = (
            {"line_color": color, "line_style": style, "line_width": "0.55", "line_width_unit": "MM"}
            if geometry == "line"
            else {"color": color, "name": style, "size": "2.4", "size_unit": "MM", "outline_style": "no"}
        )
        for name, setting in properties.items():
            SubElement(options, "Option", {"name": name, "type": "QString", "value": setting})
    indent(root)
    path.write_bytes(b'<!DOCTYPE qgis PUBLIC "http://mrcc.com/qgis.dtd" "SYSTEM">\n' + tostring(root, encoding="utf-8"))


def write_review_gis(review: Review, output: Path) -> Path:
    """Write a GeoPackage and matching QGIS layer styles in a new directory.

    Parameters
    ----------
    review : Review
        Sampled comparison in a declared ground-metre frame, with a local or
        projected horizontal WKT1 definition and a specified vertical datum.
    output : Path
        New directory in an existing parent directory. Existing files and
        directories are reserved for their current contents.

    Returns
    -------
    Path
        Path to the GeoPackage. Sample elevations, offsets and canonical
        distances use metres. Geometry uses the supplied horizontal frame.
    """
    frame = review.frame
    if frame.distance_basis is not DistanceBasis.GROUND or (frame.horizontal_unit, frame.vertical_unit) != ("m", "m"):
        raise ValueError("GIS review requires a ground-metre frame")
    definition = _crs_wkt(frame.horizontal_crs)
    output.mkdir()
    package = output / "review.gpkg"
    pending = output / "review.gpkg.partial"
    styles = (output / "alignment_samples.qml", output / "alignment_traces.qml", output / "depth_comparison.qml")
    try:
        _write_package(pending, review, definition)
        _write_style(
            styles[0],
            "terrain_status",
            "marker",
            (
                ("sampled", "Sampled ground", "26,110,138,255", "circle"),
                ("unverified", "Ground unverified", "234,172,34,255", "cross2"),
            ),
        )
        _write_style(
            styles[1],
            "scope",
            "line",
            (
                ("context", "Approach context", "124,132,138,255", "dash"),
                ("locked", "Locked review length", "49,67,87,255", "solid"),
                ("editable", "Editable review length", "0,125,111,255", "solid"),
                ("window_edge", "Window edge connector", "124,132,138,255", "dot"),
                ("edit_edge", "Edit edge connector", "0,125,111,255", "dot"),
            ),
        )
        _write_style(
            styles[2],
            "change_class",
            "marker",
            (
                ("increased", "Higher design-minus-ground depth", "176,60,43,255", "triangle"),
                ("decreased", "Lower design-minus-ground depth", "30,106,153,255", "triangle"),
                ("equal", "Equal sampled depth", "105,105,105,255", "circle"),
                ("unverified", "Depth change unverified", "234,172,34,255", "cross2"),
            ),
        )
        pending.rename(package)
    except Exception:
        for path in (pending, *styles):
            path.unlink(missing_ok=True)
        output.rmdir()
        raise
    return package
