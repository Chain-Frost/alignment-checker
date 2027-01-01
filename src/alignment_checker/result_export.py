"""Publish and verify a bounded local evidence bundle for one earthworks partition."""

import csv
import json
import os
import re
import shutil
import sqlite3
import stat
import struct
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from itertools import pairwise
from pathlib import Path
from typing import cast

from shapely import __version__ as shapely_version
from shapely import (
    geos_version_string,
    get_num_coordinates,  # pyright: ignore[reportUnknownVariableType]
    to_wkb,
)

from ._validation import finite_number
from .contracts import RevisionRef
from .earthworks import EarthworksReach, QuantityKey, Volume
from .formation import HeightCondition, SectionRequest
from .geometry import Approach
from .profile_io import INPUT_BYTES, Record, encode_report, parse_profile_request, profile_report
from .project import DistanceBasis, ProjectSnapshot, SpatialContext
from .spatial import FramedPolygon

_MAX_FILES = 32
_MAX_REACHES = 2048
_MAX_VERTICES = 200_000
_MAX_QUANTITIES = 32_768
_MAX_FILE_BYTES = 64 * 1024 * 1024
_MANIFEST_BYTES = 128 * 1024
_FIXED_OUTPUTS = {"footprints.gpkg": "geopackage-1.3.1", "quantities.csv": "earthworks-csv-v1"}
_PROFILE_OUTPUT = "profile.json"
_PROFILE_FORMAT = "profile-report-v1"
_SRS_ID = 100_000
_WGS84 = (
    'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
    'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],'
    'AXIS["Latitude",NORTH],AXIS["Longitude",EAST],AUTHORITY["EPSG","4326"]]'
)
_GPKG_SCHEMA = """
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
CREATE TABLE sampled_envelopes (
    fid INTEGER PRIMARY KEY, geom GEOMETRY NOT NULL,
    project_id TEXT NOT NULL, alignment_id TEXT NOT NULL, alignment_revision TEXT NOT NULL,
    owner_id TEXT NOT NULL, owner_revision TEXT NOT NULL, envelope_id TEXT NOT NULL, envelope_revision TEXT NOT NULL,
    frame_id TEXT NOT NULL, frame_revision TEXT NOT NULL, vertical_datum TEXT NOT NULL,
    horizontal_unit TEXT NOT NULL, vertical_unit TEXT NOT NULL, distance_basis TEXT NOT NULL,
    coordinate_epoch REAL, start_m REAL NOT NULL, end_m REAL NOT NULL,
    stage_id TEXT NOT NULL, stage_revision TEXT NOT NULL, case_id TEXT NOT NULL, case_revision TEXT NOT NULL
);
"""


class ExportError(ValueError):
    """Report a stable export or verification failure code without paths."""

    def __init__(self, code: str) -> None:
        """Create a redacted diagnostic."""
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class SourceArtifact:
    """Exact source bytes and the digest declared by the caller's provenance.

    Use role ``profile_request`` with format ``profile-request-v1`` to run the
    existing profile sampler on the verified bytes. Other roles are archived
    as opaque source evidence under their caller-declared formats.
    """

    ref: RevisionRef
    role: str
    format_id: str
    sha256: str
    data: bytes


@dataclass(frozen=True, slots=True)
class ExportRequest:
    """Pin a snapshot, scenario and one contiguous, existing reach partition.

    The active frame's horizontal CRS is a caller-authorised projected or
    local WKT1 definition and axes use metres. Provide at least one input
    artifact and explicit assumptions and limitations. ``timestamp`` is an
    aware datetime and ``code_revision`` is a 40-digit Git commit identifier.
    """

    project: ProjectSnapshot
    scenario: RevisionRef
    reaches: tuple[EarthworksReach, ...]
    sources: tuple[SourceArtifact, ...]
    assumptions: tuple[str, ...]
    limitations: tuple[str, ...]
    timestamp: datetime
    code_revision: str


def _object(value: object, fields: str) -> Record:
    if type(value) is not dict or set(cast(Record, value)) != set(fields.split()):
        raise ExportError("INVALID_MANIFEST")
    return cast(Record, value)


def _text(value: object, max_bytes: int = 256) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise ExportError("INVALID_METADATA")
    if len(value.encode("utf-8")) > max_bytes:
        raise ExportError("LIMIT_EXCEEDED")
    return value


def _messages(value: object) -> tuple[str, ...]:
    if type(value) not in (list, tuple):
        raise ExportError("INVALID_METADATA")
    messages = cast(list[object] | tuple[object, ...], value)
    if not 1 <= len(messages) <= 16:
        raise ExportError("INVALID_METADATA")
    return tuple(_text(item, 1024) for item in messages)


def _hex(value: object, digits: int) -> str:
    text = _text(value)
    if len(text) != digits or any(char not in "0123456789abcdef" for char in text):
        raise ExportError("INVALID_DIGEST")
    return text


def _run_id(run_id: object) -> str:
    # No dots, Windows device names, case aliases or absolute path forms.
    if not isinstance(run_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", run_id):
        raise ExportError("INVALID_RUN_ID")
    if re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", run_id):
        raise ExportError("INVALID_RUN_ID")
    return run_id


def _ref_parts(ref: RevisionRef) -> tuple[str, str]:
    return _text(ref.entity_id), _text(ref.revision_id)


def _ref(ref: RevisionRef, project_id: str) -> Record:
    if type(ref) is not RevisionRef or ref.project_id != project_id:
        raise ExportError("REVISION_MISMATCH")
    entity, revision = _ref_parts(ref)
    return {"entity": entity, "revision": revision}


def _read_ref(value: object) -> tuple[str, str]:
    fields = _object(value, "entity revision")
    return _text(fields["entity"]), _text(fields["revision"])


def _crs_wkt(value: str) -> str:
    definition = _text(value, 8192)
    if not re.match(r'(?:LOCAL_CS|PROJCS)\[\s*"[^"]+"\s*,', definition) or not definition.endswith("]"):
        raise ExportError("UNSUPPORTED_CRS")
    # Inspect WKT structure without interpreting, transforming or assigning an authority CRS.
    depth = 0
    unit_count = 0
    for token in re.finditer(r'"(?:[^"]|"")*"|UNIT\s*\[|["\[\]]', definition):
        text = token.group()
        if text == '"':
            raise ExportError("UNSUPPORTED_CRS")
        if text.endswith("["):
            if depth == 1 and text.startswith("UNIT"):
                unit_count += 1
                if not re.match(r'\s*"[^"]+"\s*,\s*1(?:\.0+)?\s*(?:,|\])', definition[token.end() :]):
                    raise ExportError("UNSUPPORTED_CRS")
            depth += 1
        elif text == "]":
            depth -= 1
            if depth < 0 or (depth == 0 and token.end() != len(definition)):
                raise ExportError("UNSUPPORTED_CRS")
    if depth != 0 or unit_count != 1:
        raise ExportError("UNSUPPORTED_CRS")
    return definition


def _context(frame: SpatialContext) -> Record:
    definition = _crs_wkt(frame.horizontal_crs)
    return {
        "ref": _ref(frame.ref, frame.ref.project_id),
        "horizontal_crs_wkt": definition,
        "vertical_datum": _text(frame.vertical_datum),
        "horizontal_unit": frame.horizontal_unit,
        "vertical_unit": frame.vertical_unit,
        "distance_basis": frame.distance_basis.value,
        "coordinate_epoch": frame.coordinate_epoch,
        "requires_coordinate_epoch": frame.requires_coordinate_epoch,
    }


def _validate_partition(request: ExportRequest) -> tuple[SpatialContext, SectionRequest]:
    reaches = request.reaches
    if type(reaches) is not tuple or not 1 <= len(reaches) <= _MAX_REACHES:
        raise ExportError("INVALID_PARTITION")
    if any(type(reach) is not EarthworksReach or len(reach.sections) < 2 for reach in reaches):
        raise ExportError("INVALID_PARTITION")
    first_section = reaches[0].sections[0]
    first = first_section.result.request
    project_id = request.project.project_id
    _, frame = request.project.resolve(first.location)
    _context(frame)
    seen_envelopes: set[RevisionRef] = set()
    quantity_count = vertex_count = section_count = 0
    cursor = first.location.s_m
    for reach in reaches:
        _ref(reach.owner, project_id)
        envelope = reach.sampled_envelope
        if type(envelope) is not FramedPolygon or envelope.frame != frame or envelope.ref in seen_envelopes:
            raise ExportError("INVALID_PARTITION")
        _ref(envelope.ref, project_id)
        seen_envelopes.add(envelope.ref)
        vertex_count += int(get_num_coordinates(envelope.geometry))
        quantity_count += len(reach.volumes)
        section_count += len(reach.sections)
        if vertex_count > _MAX_VERTICES or section_count > _MAX_VERTICES // 2 or quantity_count > _MAX_QUANTITIES:
            raise ExportError("LIMIT_EXCEEDED")
        if reach.sections[0].station_m != cursor or any(
            b.station_m <= a.station_m for a, b in pairwise(reach.sections)
        ):
            raise ExportError("INVALID_PARTITION")
        if (
            reach.sections[0].sample.query.approach is not Approach.FROM_HIGHER_S
            or reach.sections[-1].sample.query.approach is not Approach.FROM_LOWER_S
        ):
            raise ExportError("INVALID_PARTITION")
        for section in reach.sections:
            section_request = section.result.request
            request.project.resolve(section_request.location)
            if (
                section_request.location.alignment != first.location.alignment
                or section_request.reference_level != first.reference_level
                or section_request.asset != first.asset
                or section_request.stage != first.stage
                or section_request.operating_case != first.operating_case
                or section_request.assessment_policy != first.assessment_policy
                or section_request.terrain != first.terrain
                or section.sample.query.location != section_request.location
                or section.sample.query.level_model != section_request.reference_level
                or section.sample.query.kind != first_section.sample.query.kind
                or section.sample.query.component_id != first_section.sample.query.component_id
                or section.sample.query.vertical_datum != frame.vertical_datum
            ):
                raise ExportError("REVISION_MISMATCH")
        cursor = reach.sections[-1].station_m
        keys: set[QuantityKey] = set()
        for volume in reach.volumes:
            if type(volume) is not Volume or type(volume.key) is not QuantityKey:
                raise ExportError("INVALID_QUANTITY")
            key = volume.key
            _ref(key.item, project_id)
            _ref(key.state, project_id)
            if (
                type(key.condition) is not HeightCondition
                or key.condition not in (HeightCondition.CUT, HeightCondition.FILL)
                or type(key.layer) is not bool
                or (key.layer and key.condition is not HeightCondition.FILL)
                or finite_number(volume.volume_m3, "volume") <= 0
                or key in keys
            ):
                raise ExportError("INVALID_QUANTITY")
            keys.add(key)
    return frame, first


def _source_profile(request: ExportRequest, frame: SpatialContext, first: SectionRequest) -> bytes | None:
    if type(request.sources) is not tuple or not 1 <= len(request.sources) <= _MAX_FILES:
        raise ExportError("INVALID_SOURCE")
    profile = None
    seen: set[RevisionRef] = set()
    for source in request.sources:
        if type(source) is not SourceArtifact:
            raise ExportError("INVALID_SOURCE")
        _ref(source.ref, request.project.project_id)
        _text(source.role)
        _text(source.format_id)
        if source.ref in seen or type(source.data) is not bytes:
            raise ExportError("INVALID_SOURCE")
        seen.add(source.ref)
        if len(source.data) > INPUT_BYTES:
            raise ExportError("LIMIT_EXCEEDED")
        if sha256(source.data).hexdigest() != _hex(source.sha256, 64):
            raise ExportError("CONTENT_MISMATCH")
        if source.role != "profile_request":
            continue
        if profile is not None or source.format_id != "profile-request-v1":
            raise ExportError("INVALID_SOURCE")
        try:
            parsed = parse_profile_request(source.data)
        except ValueError, TypeError, ArithmeticError, RecursionError:
            raise ExportError("INVALID_PROFILE") from None
        declared = parsed.profile
        domain, _ = request.project.resolve(first.location)
        first_query = request.reaches[0].sections[0].sample.query
        if (
            parsed.snapshot != request.project.ref
            or parsed.scenario != request.scenario
            or declared.alignment != domain.ref
            or declared.spatial_context != frame.ref
            or declared.level_model != first.reference_level
            or declared.kind != first_query.kind
            or declared.component_id != first_query.component_id
            or declared.plan_length_m != domain.length_m
            or declared.vertical_datum != frame.vertical_datum
        ):
            raise ExportError("REVISION_MISMATCH")
        for reach in request.reaches:
            for section in reach.sections:
                observed = section.sample
                generated = declared.evaluate(section.station_m, observed.query.approach)
                if (generated.elevation_m, generated.grade_dz_ds) != (observed.elevation_m, observed.grade_dz_ds):
                    raise ExportError("PROFILE_SAMPLE_MISMATCH")
        report = profile_report(source.data, dry_run=False)
        if report.get("state") != "sampled":
            raise ExportError("INVALID_PROFILE")
        profile = encode_report(report)
    return profile


def _quantity_order(volume: Volume) -> tuple[str, str, str, str, str, bool]:
    key = volume.key
    return (*_ref_parts(key.item), *_ref_parts(key.state), key.condition.value, key.layer)


def _write_quantities(path: Path, reaches: tuple[EarthworksReach, ...], first: SectionRequest) -> None:
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\r\n")
        writer.writerow(
            (
                "project_id",
                "alignment_id",
                "alignment_revision",
                "stage_id",
                "stage_revision",
                "case_id",
                "case_revision",
                "owner_id",
                "owner_revision",
                "envelope_id",
                "envelope_revision",
                "start_m",
                "end_m",
                "item_id",
                "item_revision",
                "state_id",
                "state_revision",
                "condition",
                "layer",
                "volume_m3",
            )
        )
        context = (
            first.location.alignment.project_id,
            *_ref_parts(first.location.alignment),
            *_ref_parts(first.stage),
            *_ref_parts(first.operating_case),
        )
        for reach in reaches:
            prefix = (
                *context,
                *_ref_parts(reach.owner),
                *_ref_parts(reach.sampled_envelope.ref),
                reach.sections[0].station_m,
                reach.sections[-1].station_m,
            )
            for volume in sorted(reach.volumes, key=_quantity_order):
                item, irev, state, srev, condition, layer = _quantity_order(volume)
                writer.writerow((*prefix, item, irev, state, srev, condition, int(layer), volume.volume_m3))
        stream.flush()
        os.fsync(stream.fileno())


def _write_geopackage(
    path: Path, request: ExportRequest, frame: SpatialContext, first: SectionRequest, timestamp: str
) -> None:
    # SQLite's default rollback journal leaves a standalone file after close.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(_GPKG_SCHEMA)
        db.executemany(
            "INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, ?)",
            (
                ("Undefined Cartesian", -1, "NONE", -1, "undefined", None),
                ("Undefined Geographic", 0, "NONE", 0, "undefined", None),
                ("WGS 84", 4326, "EPSG", 4326, _WGS84, None),
                (frame.ref.entity_id, _SRS_ID, "NONE", _SRS_ID, frame.horizontal_crs, "Author-supplied frame"),
            ),
        )
        bounds = [reach.sampled_envelope.geometry.bounds for reach in request.reaches]
        db.execute(
            "INSERT INTO gpkg_contents VALUES ('sampled_envelopes', 'features', 'sampled_envelopes', ?, ?, ?, ?, ?, ?, ?)",
            (
                "Sampled screening envelopes",
                timestamp,
                min(b[0] for b in bounds),
                min(b[1] for b in bounds),
                max(b[2] for b in bounds),
                max(b[3] for b in bounds),
                _SRS_ID,
            ),
        )
        db.execute(
            "INSERT INTO gpkg_geometry_columns VALUES ('sampled_envelopes', 'geom', 'GEOMETRY', ?, 0, 0)", (_SRS_ID,)
        )
        # Standard, non-empty, little-endian GeoPackage binary with no optional envelope.
        header = struct.pack("<2sBBi", b"GP", 0, 1, _SRS_ID)
        for fid, reach in enumerate(request.reaches, 1):
            envelope = reach.sampled_envelope
            geometry = header + to_wkb(envelope.geometry, output_dimension=2, byte_order=1, flavor="iso")
            db.execute(
                "INSERT INTO sampled_envelopes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    fid,
                    geometry,
                    request.project.project_id,
                    *_ref_parts(first.location.alignment),
                    *_ref_parts(reach.owner),
                    *_ref_parts(envelope.ref),
                    *_ref_parts(frame.ref),
                    frame.vertical_datum,
                    frame.horizontal_unit,
                    frame.vertical_unit,
                    frame.distance_basis.value,
                    frame.coordinate_epoch,
                    reach.sections[0].station_m,
                    reach.sections[-1].station_m,
                    *_ref_parts(first.stage),
                    *_ref_parts(first.operating_case),
                ),
            )
    with path.open("r+b") as stream:
        os.fsync(stream.fileno())


def _regular_file(path: Path) -> int:
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise ExportError("INPUT_MISSING") from None
    if not stat.S_ISREG(info.st_mode):
        raise ExportError("INVALID_ARTIFACT")
    return info.st_size


def _artifact(path: Path, format_id: str) -> Record:
    size = _regular_file(path)
    if size > _MAX_FILE_BYTES:
        raise ExportError("LIMIT_EXCEEDED")
    with path.open("rb") as stream:
        checksum = file_digest(stream, "sha256").hexdigest()
    return {"path": path.name, "format_id": format_id, "byte_count": size, "sha256": checksum}


def _write_bytes(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _timestamp(value: datetime) -> str:
    if type(value) is not datetime or value.utcoffset() is None:
        raise ExportError("INVALID_TIMESTAMP")
    return value.astimezone(UTC).isoformat(timespec="microseconds").removesuffix("+00:00") + "Z"


def _manifest(request: ExportRequest, run_id: str, frame: SpatialContext, first: SectionRequest) -> Record:
    project_id = _text(request.project.project_id)
    return {
        "schema_version": 1,
        "run_id": run_id,
        "project_id": project_id,
        "snapshot": _ref(request.project.ref, project_id),
        "scenario": _ref(request.scenario, project_id),
        "alignment": _ref(first.location.alignment, project_id),
        "stage": _ref(first.stage, project_id),
        "operating_case": _ref(first.operating_case, project_id),
        "assessment_policy": _ref(first.assessment_policy, project_id),
        "reference_level": _ref(first.reference_level, project_id),
        "terrain": _ref(first.terrain, project_id),
        "frame": _context(frame),
        "timestamp": _timestamp(request.timestamp),
        "code_revision": _hex(request.code_revision, 40),
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "sqlite": sqlite3.sqlite_version,
            "shapely": shapely_version,
            "geos": geos_version_string,
        },
        "assumptions": _messages(request.assumptions),
        "limitations": _messages(request.limitations),
    }


def publish_export(root: Path, run_id: str, request: ExportRequest) -> Path:
    """Publish a manifest after flushing CSV, GeoPackage and source evidence.

    Use a trusted, pre-existing local output root. A new run ID reserves one
    directory exclusively. Successful return identifies its complete manifest.
    ``ExportError.code`` distinguishes invalid input, conflict and I/O failure.
    A process interruption can leave an incomplete directory reserving its ID.
    """
    run_id = _run_id(run_id)
    try:
        frame, first = _validate_partition(request)
        profile = _source_profile(request, frame, first)
        manifest = _manifest(request, run_id, frame, first)
    except ExportError:
        raise
    except AttributeError, IndexError, TypeError, ValueError, ArithmeticError:
        raise ExportError("INVALID_REQUEST") from None

    target = root / run_id
    try:
        target.mkdir(mode=0o700)
    except FileExistsError:
        raise ExportError("RUN_CONFLICT") from None
    except OSError:
        raise ExportError("IO_FAILURE") from None

    visible = False
    try:
        artifacts: list[Record] = []
        for index, source in enumerate(request.sources, 1):
            path = target / f"source-{index:02d}.bin"
            _write_bytes(path, source.data)
            details = _artifact(path, source.format_id)
            if details["sha256"] != source.sha256:
                raise ExportError("CONTENT_MISMATCH")
            artifacts.append({**details, "ref": _ref(source.ref, request.project.project_id), "role": source.role})
        _write_quantities(target / "quantities.csv", request.reaches, first)
        _write_geopackage(target / "footprints.gpkg", request, frame, first, cast(str, manifest["timestamp"]))
        outputs = dict(_FIXED_OUTPUTS)
        if profile is not None:
            _write_bytes(target / _PROFILE_OUTPUT, profile)
            outputs[_PROFILE_OUTPUT] = _PROFILE_FORMAT
        manifest["sources"] = artifacts
        manifest["outputs"] = [_artifact(target / name, format_id) for name, format_id in sorted(outputs.items())]
        encoded = encode_report(manifest)
        if len(encoded) > _MANIFEST_BYTES:
            raise ExportError("LIMIT_EXCEEDED")
        _verify_manifest(target, json.loads(encoded))
        pending = target / "manifest.pending"
        _write_bytes(pending, encoded)
        _sync_directory(target)
        completed = target / "manifest.json"
        pending.rename(completed)
        visible = True
        _sync_directory(target)
        _sync_directory(root)
        return completed
    except OSError, sqlite3.Error:
        raise ExportError("PUBLICATION_UNCERTAIN" if visible else "IO_FAILURE") from None
    finally:
        if not visible:
            shutil.rmtree(target, ignore_errors=True)


def _verify_entry(root: Path, entry: Record, name: str, max_size: int) -> None:
    if entry["path"] != name:
        raise ExportError("INVALID_MANIFEST")
    size = entry["byte_count"]
    if type(size) is not int or not 0 <= size <= max_size:
        raise ExportError("INVALID_MANIFEST")
    digest = _hex(entry["sha256"], 64)
    path = root / name
    if _regular_file(path) != size or _artifact(path, _text(entry["format_id"]))["sha256"] != digest:
        raise ExportError("CONTENT_MISMATCH")


def _verify_manifest(root: Path, raw: object) -> Record:
    manifest = _object(
        raw,
        "schema_version run_id project_id snapshot scenario alignment stage operating_case "
        "assessment_policy reference_level terrain frame timestamp code_revision environment assumptions limitations sources outputs",
    )
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise ExportError("UNSUPPORTED_SCHEMA")
    if manifest["run_id"] != root.name:
        raise ExportError("INVALID_MANIFEST")
    project_id = _text(manifest["project_id"])
    for name in (
        "snapshot",
        "scenario",
        "alignment",
        "stage",
        "operating_case",
        "assessment_policy",
        "reference_level",
        "terrain",
    ):
        _read_ref(manifest[name])
    if _read_ref(manifest["snapshot"])[0] == _read_ref(manifest["scenario"])[0]:
        raise ExportError("INVALID_MANIFEST")
    _hex(manifest["code_revision"], 40)
    timestamp = _text(manifest["timestamp"])
    if timestamp != _timestamp(datetime.fromisoformat(timestamp)):
        raise ExportError("INVALID_MANIFEST")
    for value in _object(manifest["environment"], "python platform sqlite shapely geos").values():
        _text(value)
    _messages(manifest["assumptions"])
    _messages(manifest["limitations"])
    context = _object(
        manifest["frame"],
        "ref horizontal_crs_wkt vertical_datum horizontal_unit vertical_unit "
        "distance_basis coordinate_epoch requires_coordinate_epoch",
    )
    if context["distance_basis"] != "ground" or (context["horizontal_unit"], context["vertical_unit"]) != ("m", "m"):
        raise ExportError("INVALID_MANIFEST")
    epoch = context["coordinate_epoch"]
    requires_epoch = context["requires_coordinate_epoch"]
    if type(requires_epoch) is not bool:
        raise ExportError("INVALID_MANIFEST")
    _context(
        SpatialContext(
            RevisionRef(project_id, *_read_ref(context["ref"])),
            _text(context["horizontal_crs_wkt"], 8192),
            _text(context["vertical_datum"]),
            "m",
            "m",
            DistanceBasis.GROUND,
            None if epoch is None else finite_number(epoch, "coordinate epoch"),
            requires_epoch,
        )
    )

    sources = manifest["sources"]
    outputs = manifest["outputs"]
    if (
        type(sources) is not list
        or not 1 <= len(cast(list[object], sources)) <= _MAX_FILES
        or type(outputs) is not list
    ):
        raise ExportError("INVALID_MANIFEST")
    outputs = cast(list[object], outputs)
    seen: set[tuple[str, str]] = set()
    expected = dict(_FIXED_OUTPUTS)
    for index, source in enumerate(cast(list[object], sources), 1):
        entry = _object(source, "path format_id byte_count sha256 ref role")
        ref = _read_ref(entry["ref"])
        role = _text(entry["role"])
        if ref in seen:
            raise ExportError("INVALID_MANIFEST")
        seen.add(ref)
        if role == "profile_request":
            if _PROFILE_OUTPUT in expected or entry["format_id"] != "profile-request-v1":
                raise ExportError("INVALID_MANIFEST")
            expected[_PROFILE_OUTPUT] = _PROFILE_FORMAT
        _verify_entry(root, entry, f"source-{index:02d}.bin", INPUT_BYTES)
    if len(outputs) != len(expected):
        raise ExportError("INVALID_MANIFEST")
    for output, (name, format_id) in zip(outputs, sorted(expected.items()), strict=True):
        entry = _object(output, "path format_id byte_count sha256")
        if entry["format_id"] != format_id:
            raise ExportError("INVALID_MANIFEST")
        _verify_entry(root, entry, name, _MAX_FILE_BYTES)
    return manifest


def read_export(root: Path, run_id: str) -> Record:
    """Read a completed canonical v1 manifest and verify each listed file.

    Treat the local root and its completed bundles as immutable for the
    duration of verification and subsequent consumption. Digests detect
    accidental modification and do not authenticate the publisher.
    """
    target = root / _run_id(run_id)
    try:
        if target.is_symlink() or target.is_junction():
            raise ExportError("INVALID_ARTIFACT")
        path = target / "manifest.json"
        if _regular_file(path) > _MANIFEST_BYTES:
            raise ExportError("LIMIT_EXCEEDED")
        with path.open("rb") as stream:
            data = stream.read(_MANIFEST_BYTES + 1)
        if len(data) > _MANIFEST_BYTES:
            raise ExportError("LIMIT_EXCEEDED")
        raw: object = json.loads(data)
        if type(raw) is not dict or encode_report(cast(Record, raw)) != data:
            raise ExportError("INVALID_MANIFEST")
        return _verify_manifest(target, cast(Record, raw))
    except ExportError:
        raise
    except OSError:
        raise ExportError("IO_FAILURE") from None
    except ValueError, TypeError, ArithmeticError, RecursionError:
        raise ExportError("INVALID_MANIFEST") from None
