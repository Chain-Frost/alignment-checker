"""Independent analytic, file-format and publication controls for export v1."""

import csv
import json
import shutil
import sqlite3
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from itertools import repeat
from pathlib import Path
from threading import Barrier
from typing import cast

import pytest
from corridor_control import FRAME, model_for, ref, round_trip, section_at
from shapely import from_wkb

from alignment_checker import result_export
from alignment_checker.corridor import assess_reach
from alignment_checker.geometry import Approach
from alignment_checker.profile_io import Record, encode_report
from alignment_checker.result_export import ExportError, ExportRequest, SourceArtifact, publish_export, read_export

_WKT = (
    'LOCAL_CS["Fixture EN",LOCAL_DATUM["Fixture origin",10000],UNIT["metre",1],'
    'AXIS["Easting",EAST],AXIS["Northing",NORTH]]'
)


@pytest.fixture
def request_data() -> ExportRequest:
    """Measure the 10 m reach of the existing synthetic control."""
    record = round_trip()
    sections = (
        section_at(record, 45, Approach.FROM_HIGHER_S),
        section_at(record, 55, Approach.FROM_LOWER_S),
    )
    reach = assess_reach(
        record.geometry,
        model_for(),
        sections,
        zones=(),
        owner=ref("owner"),
        envelope=ref("footprint"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    ).quantities
    assert reach is not None
    frame = replace(FRAME, horizontal_crs=_WKT)
    project = replace(record.geometry.project, spatial_contexts=(frame,))
    profile = encode_report(
        {
            "schema_version": 1,
            "project": "synthetic",
            "snapshot": {"entity": "project", "revision": "1"},
            "scenario": {"entity": "scenario", "revision": "1"},
            "alignment": {"entity": "road", "revision": "1"},
            "frame": {"entity": "frame", "revision": "1"},
            "level": {"entity": "subgrade", "revision": "1"},
            "datum": "local Z",
            "kind": "subgrade",
            "component": "axis",
            "length_m": 100,
            "elevation_tolerance_m": 1e-9,
            "grade_tolerance": 1e-12,
            "elements": [{"id": "level", "start_m": 0, "end_m": 100, "z_m": 11, "grade": 0}],
            "queries": [{"s_m": 45, "approach": "from_higher_s"}, {"s_m": 55, "approach": "from_lower_s"}],
        }
    )
    return ExportRequest(
        project,
        ref("scenario"),
        (replace(reach, sampled_envelope=replace(reach.sampled_envelope, frame=frame)),),
        (
            SourceArtifact(
                ref("profile-command"), "profile_request", "profile-request-v1", sha256(profile).hexdigest(), profile
            ),
        ),
        ("Level terrain and formation over the synthetic reach.",),
        ("Sampled envelope with no independent clearance finding.",),
        datetime(2027, 1, 1, tzinfo=UTC),
        "1dea543cbe95e2c6d194e3ebd5b61a3dcaebfe5e",
    )


def test_replay_and_independent_file_reads(tmp_path: Path, request_data: ExportRequest) -> None:
    """Read outputs via CSV, SQLite and GEOS against analytic control values."""
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    first = publish_export(left, "run-1", request_data).parent
    second = publish_export(right, "run-1", request_data).parent
    manifest = read_export(left, "run-1")
    assert manifest == read_export(right, "run-1")
    for artifact in first.iterdir():
        assert artifact.read_bytes() == (second / artifact.name).read_bytes()
    assert {item.name for item in first.iterdir()} == {
        "manifest.json",
        "footprints.gpkg",
        "profile.json",
        "quantities.csv",
        "source-01.bin",
    }
    assert (first / "source-01.bin").read_bytes() == request_data.sources[0].data
    profile = cast(Record, json.loads((first / "profile.json").read_bytes()))
    assert profile["request_sha256"] == request_data.sources[0].sha256
    assert [(sample["s_m"], sample["elevation_m"]) for sample in cast(list[Record], profile["samples"])] == [
        (45, 11),
        (55, 11),
    ]
    with (first / "quantities.csv").open(encoding="utf-8", newline="") as stream:
        layer, fill = csv.DictReader(stream)
    assert (layer["item_id"], layer["state_id"], layer["layer"]) == ("base", "placed", "1")
    assert (fill["item_id"], fill["state_id"], fill["layer"]) == ("fill", "compacted", "0")
    assert float(layer["volume_m3"]) == pytest.approx(10, abs=1e-9, rel=0)
    assert float(fill["volume_m3"]) == pytest.approx(60, abs=1e-9, rel=0)
    assert fill["start_m"] != fill["end_m"]
    assert (float(fill["start_m"]), float(fill["end_m"])) == (45, 55)
    assert (fill["owner_id"], fill["envelope_id"], fill["stage_id"], fill["case_id"]) == (
        "owner",
        "footprint",
        "build",
        "case",
    )
    assert (first / "footprints.gpkg").read_bytes()[68:72] == b"GPKG"
    with closing(sqlite3.connect(f"{(first / 'footprints.gpkg').as_uri()}?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA user_version").fetchall() == [(10301,)]
        (contents,) = db.execute("SELECT data_type, min_x, min_y, max_x, max_y FROM gpkg_contents").fetchall()
        assert contents == ("features", 45, -4, 55, 4)
        ((geom, datum, entity, revision, srs_id, definition, org),) = db.execute("""
            SELECT geom, vertical_datum, frame_id, frame_revision, srs.srs_id, definition, organization
            FROM sampled_envelopes, gpkg_geometry_columns AS gc JOIN gpkg_spatial_ref_sys AS srs ON gc.srs_id = srs.srs_id
        """).fetchall()
        assert (datum, entity, revision, definition, org) == ("local Z", "frame", "1", _WKT, "NONE")
        blob = cast(bytes, geom)
        assert struct.unpack("<2sBBi", blob[:8]) == (b"GP", 0, 1, srs_id)
        polygon = from_wkb(blob[8:])
        assert polygon.area == pytest.approx(80, abs=1e-9, rel=0)
        assert polygon.bounds == (45, -4, 55, 4)


def test_gdal_reads_and_converts_geopackage(tmp_path: Path, request_data: ExportRequest) -> None:
    """Verify GDAL recognises the CRS and reads the standard feature geometry."""
    ogrinfo, ogr2ogr = shutil.which("ogrinfo"), shutil.which("ogr2ogr")
    if ogrinfo is None or ogr2ogr is None:
        pytest.skip("GDAL command-line independent reader unavailable")
    gpkg = publish_export(tmp_path, "gdal-control", request_data).with_name("footprints.gpkg")
    info = subprocess.run(  # noqa: S603
        [ogrinfo, "-ro", "-so", str(gpkg), "sampled_envelopes"],
        capture_output=True,
        check=True,
        text=True,
    )
    assert "using driver `GPKG" in info.stdout
    assert "Feature Count: 1" in info.stdout
    assert "Fixture EN" in info.stdout
    ogr_json = subprocess.run(  # noqa: S603
        [ogr2ogr, "-f", "GeoJSON", "/vsistdout/", str(gpkg), "sampled_envelopes"],
        capture_output=True,
        check=True,
        text=True,
    )
    collection = cast(Record, json.loads(ogr_json.stdout))
    (feature,) = cast(list[Record], collection["features"])
    geometry = cast(Record, feature["geometry"])
    assert geometry["type"] == "Polygon"
    (ring,) = cast(list[list[list[int]]], geometry["coordinates"])
    assert {tuple(pair) for pair in ring} == {(45, -4), (45, 4), (55, -4), (55, 4)}
    properties = cast(Record, feature["properties"])
    assert (properties["frame_revision"], properties["vertical_datum"], properties["distance_basis"]) == (
        "1",
        "local Z",
        "ground",
    )


def test_prepublication_failure_and_conflict(
    tmp_path: Path, request_data: ExportRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write failure publishes no manifest and a retry can use that run ID."""

    def fail(*args: object) -> None:
        del args
        raise OSError("simulated write error")

    with monkeypatch.context() as isolated:
        isolated.setattr(result_export, "_write_geopackage", fail)
        with pytest.raises(ExportError, match=r"^IO_FAILURE$"):
            publish_export(tmp_path, "run", request_data)
    assert list(tmp_path.iterdir()) == []
    path = publish_export(tmp_path, "run", request_data)
    original = path.read_bytes()
    with pytest.raises(ExportError, match=r"^RUN_CONFLICT$"):
        publish_export(tmp_path, "run", request_data)
    assert path.read_bytes() == original


def test_concurrent_owners_and_interrupted_run(tmp_path: Path, request_data: ExportRequest) -> None:
    """Publish once under competing writers and ignore incomplete directories."""
    barrier = Barrier(2)

    def attempt(_: int) -> str:
        barrier.wait(timeout=10)
        try:
            publish_export(tmp_path, "concurrent", request_data)
        except ExportError as exc:
            return exc.code
        return "published"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, repeat(0, 2))) == ["RUN_CONFLICT", "published"]
    assert read_export(tmp_path, "concurrent")["run_id"] == "concurrent"
    partial = tmp_path / "partial"
    partial.mkdir()
    (partial / "manifest.pending").write_bytes(b"{}")
    with pytest.raises(ExportError, match=r"^INPUT_MISSING$"):
        read_export(tmp_path, "partial")


def test_reject_stale_sources_and_invalid_bindings(tmp_path: Path, request_data: ExportRequest) -> None:
    """Reject changed input content and foreign profile or spatial-frame metadata."""
    (source,) = request_data.sources
    (reach,) = request_data.reaches
    for bad_request, code in (
        (replace(request_data, sources=(replace(source, data=source.data + b" "),)), "CONTENT_MISMATCH"),
        (replace(request_data, scenario=ref("other")), "REVISION_MISMATCH"),
        (
            replace(
                request_data, reaches=(replace(reach, sampled_envelope=replace(reach.sampled_envelope, frame=FRAME)),)
            ),
            "INVALID_PARTITION",
        ),
        (replace(request_data, reaches=(reach, reach)), "INVALID_PARTITION"),
    ):
        with pytest.raises(ExportError, match=f"^{code}$"):
            publish_export(tmp_path, "rejected", bad_request)
    assert list(tmp_path.iterdir()) == []


def test_reject_changed_evidence_and_manifest_traversal(tmp_path: Path, request_data: ExportRequest) -> None:
    """Verify all declared artifact bytes and refuse edited paths or schema."""
    path = publish_export(tmp_path, "run", request_data)
    manifest = read_export(tmp_path, "run")
    quantity = path.with_name("quantities.csv")
    data = quantity.read_bytes()
    quantity.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    with pytest.raises(ExportError, match=r"^CONTENT_MISMATCH$"):
        read_export(tmp_path, "run")
    quantity.write_bytes(data)
    original = path.read_bytes()
    path.write_bytes(original.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1'))
    with pytest.raises(ExportError, match=r"^INVALID_MANIFEST$"):
        read_export(tmp_path, "run")
    path.write_bytes(encode_report({**manifest, "schema_version": 2}))
    with pytest.raises(ExportError, match=r"^UNSUPPORTED_SCHEMA$"):
        read_export(tmp_path, "run")
    sources = cast(list[Record], manifest["sources"])
    sources[0]["path"] = "../source.bin"
    path.write_bytes(encode_report(manifest))
    with pytest.raises(ExportError, match=r"^INVALID_MANIFEST$"):
        read_export(tmp_path, "run")
    with pytest.raises(ExportError, match=r"^INVALID_RUN_ID$"):
        publish_export(tmp_path, "../escape", request_data)


def test_profile_rejects_same_revision_with_changed_ordinates(tmp_path: Path, request_data: ExportRequest) -> None:
    """Check station observations even when the export query list omits them."""
    (source,) = request_data.sources
    raw = cast(Record, json.loads(source.data))
    raw["queries"] = [{"s_m": 45, "approach": "from_higher_s"}]
    (original,) = cast(list[Record], raw["elements"])
    for elements in (
        [{**original, "z_m": 111}],
        [
            {**original, "end_m": 50},
            {**original, "id": "altered", "start_m": 50, "end_grade": 0.25},
        ],
        [{**original, "z_m": 5.375, "grade": 0.125}],
    ):
        payload = encode_report({**raw, "elements": elements})
        changed = replace(source, data=payload, sha256=sha256(payload).hexdigest())
        with pytest.raises(ExportError, match=r"^PROFILE_SAMPLE_MISMATCH$"):
            publish_export(tmp_path, "stale-level", replace(request_data, sources=(changed,)))
    assert list(tmp_path.iterdir()) == []


def test_reject_forged_section_level_binding(tmp_path: Path, request_data: ExportRequest) -> None:
    """Do not archive an observation from a different model revision."""
    (reach,) = request_data.reaches
    start, end = reach.sections
    changed = replace(start.sample, query=replace(start.sample.query, level_model=ref("different-level")))
    forged = replace(reach, sections=(replace(start, sample=changed), end))
    with pytest.raises(ExportError, match=r"^REVISION_MISMATCH$"):
        publish_export(tmp_path, "wrong-level", replace(request_data, reaches=(forged,)))
    assert list(tmp_path.iterdir()) == []
