"""Check sampled GIS evidence, nulls, geometry and native reader compatibility."""

import shutil
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from struct import pack

import pytest

from alignment_checker.review_demo import demo
from alignment_checker.review_gis import write_review_gis


def test_review_geopackage_preserves_positions_depths_and_sources(tmp_path: Path) -> None:
    """Read a moved paired sample and a missing ground value independently."""
    review = demo(gap=True)
    gap = review.at(25_500)
    # A distinct option XY and chainage must remain joined to the baseline distance.
    moved = replace(gap, option=replace(gap.option, north_m=3.0, s_m=25_501.0))
    review = replace(review, rows=tuple(moved if row == gap else row for row in review.rows))
    package = write_review_gis(review, tmp_path / "review")
    with closing(sqlite3.connect(package)) as db:
        assert db.execute("PRAGMA application_id").fetchone() == (0x47504B47,)
        assert db.execute("PRAGMA user_version").fetchone() == (10301,)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT definition FROM gpkg_spatial_ref_sys WHERE srs_id = 100000").fetchone() == (
            review.frame.horizontal_crs,
        )
        assert db.execute(
            "SELECT project_id, frame_id, frame_revision, vertical_datum, design_level, "
            "window_start_m, window_end_m, context_m FROM review_metadata"
        ).fetchone() == ("demo", "EN", "1", review.frame.vertical_datum, review.level, 24_000, 27_000, 500)
        assert db.execute("SELECT start_m, end_m FROM editable_intervals").fetchall() == [(24_000, 27_000)]
        assert db.execute(
            "SELECT table_name, geometry_type_name, z, m FROM gpkg_geometry_columns ORDER BY table_name"
        ).fetchall() == [
            ("alignment_samples", "POINT", 0, 0),
            ("alignment_traces", "LINESTRING", 0, 0),
            ("depth_comparison", "POINT", 0, 0),
        ]
        assert db.execute(
            "SELECT geom, baseline_alignment, option_alignment, baseline_depth_m, option_depth_m, delta_m, "
            "comparison_status, change_class FROM depth_comparison WHERE canonical_s_m = 25500"
        ).fetchone() == (
            pack("<2sBBiBIdd", b"GP", 0, 1, 100000, 1, 1, 25_500, 3),
            moved.baseline.alignment,
            moved.option.alignment,
            moved.baseline.depth_m,
            None,
            None,
            "unverified",
            "unverified",
        )
        assert db.execute(
            "SELECT alignment_s_m, terrain_source, terrain_resolution_m, ground_m, terrain_status, terrain_reason "
            "FROM alignment_samples WHERE canonical_s_m = 25500 AND role = 'option'"
        ).fetchone() == (25_501, moved.option.source, 10, None, "unverified", moved.option.reason)
        assert db.execute(
            "SELECT t.offset_m, t.ground_m, t.terrain_status FROM terrain_offsets AS t "
            "JOIN alignment_samples AS a ON a.fid = t.sample_id "
            "WHERE a.canonical_s_m = 25500 AND a.role = 'option' AND t.offset_m = 0"
        ).fetchone() == (0, None, "unverified")
        assert db.execute(
            "SELECT geom, scope FROM alignment_traces WHERE start_m = 23900 AND role = 'baseline'"
        ).fetchone() == (
            pack("<2sBBiBIIdddd", b"GP", 0, 1, 100000, 1, 2, 2, 23_900, 0, 24_000, 0),
            "window_edge",
        )
        assert db.execute(
            "SELECT scope, terrain_source, terrain_resolution_m FROM alignment_samples "
            "WHERE role = 'option' AND canonical_s_m = 23500"
        ).fetchone() == ("context", review.at(23_500).option.source, 100)
        control = review.at(25_400)
        assert db.execute("SELECT delta_m, scope FROM depth_comparison WHERE canonical_s_m = 25400").fetchone() == (
            control.delta_m,
            "editable",
        )
        assert db.execute("SELECT scope FROM depth_comparison WHERE canonical_s_m = 24000").fetchone() == ("locked",)
        assert db.execute("SELECT count(*) FROM alignment_samples").fetchone() == (82,)
        assert db.execute("SELECT count(*) FROM alignment_traces").fetchone() == (80,)


def test_fixed_review_and_existing_destination(tmp_path: Path) -> None:
    """Preserve a locked comparison and protect an existing bundle."""
    review = demo(fixed=True)
    output = tmp_path / "review"
    package = write_review_gis(review, output)
    with closing(sqlite3.connect(package)) as db:
        assert db.execute("SELECT count(*) FROM editable_intervals").fetchone() == (0,)
        assert db.execute(
            "SELECT DISTINCT scope FROM depth_comparison WHERE canonical_s_m BETWEEN 24000 AND 27000"
        ).fetchall() == [("locked",)]
        assert db.execute("SELECT delta_m FROM depth_comparison WHERE canonical_s_m = 25500").fetchone() == (-2.0,)
    original = package.read_bytes()
    with pytest.raises(FileExistsError):
        write_review_gis(review, output)
    assert package.read_bytes() == original


def test_reject_undefined_crs_before_creating_output(tmp_path: Path) -> None:
    """Require author-supplied WKT rather than assigning an Earth CRS."""
    review = demo()
    output = tmp_path / "review"
    with pytest.raises(ValueError, match="UNSUPPORTED_CRS"):
        write_review_gis(replace(review, frame=replace(review.frame, horizontal_crs="synthetic")), output)
    assert not output.exists()


def test_invalid_xy_leaves_no_partial_bundle(tmp_path: Path) -> None:
    """Remove staging output when a supplied coordinate is unrepresentable."""
    review = demo()
    first = review.rows[0]
    bad = replace(first, baseline=replace(first.baseline, north_m=float("inf")))
    output = tmp_path / "review"
    with pytest.raises(ValueError, match="northing must be finite"):
        write_review_gis(replace(review, rows=(bad, *review.rows[1:])), output)
    assert not output.exists()


def test_gdal_reads_spatial_layers(tmp_path: Path) -> None:
    """Open the file with a native reader when GDAL is available."""
    ogrinfo = shutil.which("ogrinfo")
    if ogrinfo is None:
        pytest.skip("GDAL ogrinfo unavailable")
    path = write_review_gis(demo(), tmp_path / "review")
    result = subprocess.run(  # noqa: S603
        [ogrinfo, "-ro", "-so", "-al", str(path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert "Synthetic EN" in result.stdout
    assert result.stdout.count("Geometry: Point") == 2
    assert result.stdout.count("Geometry: Line String") == 1
    assert "Feature Count: 82" in result.stdout
    assert "Feature Count: 80" in result.stdout
    assert "Feature Count: 41" in result.stdout
