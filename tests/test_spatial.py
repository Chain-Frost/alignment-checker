"""Deterministic exclusion and tie-in witness cases for GIS-01."""

from dataclasses import replace
from math import atan2, pi

import pytest
from shapely import Point, Polygon

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon, TieIn

FRAME = SpatialContext(RevisionRef("P", "local", "1"), "synthetic EN", "local Z", "m", "m", DistanceBasis.GROUND)
AREA_TOLERANCE_M2 = 1e-9  # ADR 0006 analytic 0.2 m by 0.1 m strip overlap.


def _box(name: str, left: float, bottom: float, right: float, top: float) -> FramedPolygon:
    return FramedPolygon(
        RevisionRef("P", name, "1"), FRAME, Polygon(((left, bottom), (right, bottom), (right, top), (left, top)))
    )


def test_narrow_strip_detection_with_exact_index_candidates() -> None:
    """Coarse centreline points miss the area; the full footprint fails."""
    exclusions = tuple(_box(f"remote-{i}", i + 20, 0, i + 20.5, 0.5) for i in range(4096))
    strip = _box("strip", 4.9, 0.4, 5.1, 0.6)
    footprint = _box("footprint", 0, -0.5, 10, 0.5)
    coverage = _box("coverage", -1, -1, 4200, 3)
    assert all(not strip.geometry.intersects(Point(s, 0)) for s in (0, 10))
    for catalogue in ((*exclusions, strip), (strip, *reversed(exclusions))):
        result = ExclusionIndex(coverage, catalogue).assess(footprint, ExclusionContact.POSITIVE_AREA)
        assert result.status is RuleStatus.FAIL
        assert result.covered
        assert result.bounding_box_candidates == 1
        assert tuple(hit.exclusion for hit in result.hits) == (strip.ref,)
        assert result.hits[0].area_m2 == pytest.approx(0.02, abs=AREA_TOLERANCE_M2, rel=0)
        shifted = _box("shifted", 0, 1.5, 10, 2.5)
        assert (
            ExclusionIndex(coverage, catalogue).assess(shifted, ExclusionContact.POSITIVE_AREA).status
            is RuleStatus.PASS
        )


def test_boundary_and_coverage_are_explicit() -> None:
    """Preserve missing catalogue coverage and the declared contact policy."""
    coverage = _box("coverage", 0, 0, 10, 10)
    exclusion = _box("touching", 1, 1, 2, 2)
    adjacent = _box("adjacent", 2, 1, 3, 2)
    index = ExclusionIndex(coverage, (exclusion,))
    assert index.assess(adjacent, ExclusionContact.POSITIVE_AREA).status is RuleStatus.PASS
    contact = index.assess(adjacent, ExclusionContact.ANY_CONTACT)
    assert contact.status is RuleStatus.FAIL
    assert contact.hits[0].area_m2 == 0
    crossing = _box("outside", -1, 1, 3, 2)
    partial = index.assess(crossing, ExclusionContact.ANY_CONTACT)
    assert partial.status is RuleStatus.FAIL
    assert not partial.covered
    assert ExclusionIndex(coverage, ()).assess(crossing, ExclusionContact.ANY_CONTACT).status is RuleStatus.UNVERIFIED
    assert ExclusionIndex(coverage, ()).assess(adjacent, ExclusionContact.ANY_CONTACT).status is RuleStatus.PASS
    different = replace(FRAME, vertical_datum="different")
    with pytest.raises(ValueError, match="pinned frame"):
        index.assess(replace(adjacent, frame=different), ExclusionContact.ANY_CONTACT)
    with pytest.raises(ValueError, match="valid"):
        replace(adjacent, geometry=Polygon(((0, 0), (2, 2), (0, 2), (2, 0))))


def test_bounding_box_candidate_is_not_itself_an_intersection() -> None:
    """Check the indexed candidate against full polygon topology, including holes."""
    coverage = _box("coverage", -1, -1, 8, 8)
    inclusion = _box("inside-hole", 2, 2, 3, 3)
    shell = [(0, 0), (5, 0), (5, 5), (0, 5)]
    hole = [(1, 1), (1, 4), (4, 4), (4, 1)]
    exclusion = FramedPolygon(RevisionRef("P", "holed", "1"), FRAME, Polygon(shell, [hole]))
    result = ExclusionIndex(coverage, (exclusion,)).assess(inclusion, ExclusionContact.ANY_CONTACT)
    assert result.status is RuleStatus.PASS
    assert result.hits == ()
    assert result.bounding_box_candidates == 1
    missing_coverage = ExclusionIndex(replace(coverage, geometry=exclusion.geometry), ())
    assert missing_coverage.assess(inclusion, ExclusionContact.ANY_CONTACT).status is RuleStatus.UNVERIFIED


def test_mandatory_tie_in_preserves_identity_residuals_and_missing_data() -> None:
    """Check inclusive limits and explicit physical reference, datum and approach."""
    alignment = RevisionRef("P", "alignment", "1")
    snapshot = ProjectSnapshot(
        RevisionRef("P", "snapshot", "1"), (FRAME,), (AlignmentDomain(alignment, FRAME.ref, 10),)
    )
    query = SampleQuery(
        EngineeringLocation(alignment, FRAME.ref, 10),
        RevisionRef("P", "cross-section", "1"),
        ReferenceKind.FINISHED_SURFACE,
        "centre",
        FRAME.vertical_datum,
        Approach.FROM_LOWER_S,
    )
    tie = TieIn(
        RevisionRef("P", "mandatory-tie", "1"),
        query,
        10,
        0,
        20,
        0.25,
        0.5,
        heading_rad=-pi,
        heading_tolerance_rad=0,
        grade=0.125,
        grade_tolerance=0.125,
    )
    actual = AlignmentSample(query, "tangent", "grade", 10, 0.25, 20.5, pi, 0, 0.25)
    passed = tie.assess(snapshot, actual)
    assert passed.status is RuleStatus.PASS
    assert (
        passed.horizontal_residual_m,
        passed.vertical_residual_m,
        passed.heading_residual_rad,
        passed.grade_residual,
    ) == (
        0.25,
        0.5,
        0,
        0.125,
    )
    assert tie.assess(snapshot, replace(actual, grade_dz_ds=0.375)).status is RuleStatus.FAIL
    assert tie.assess(snapshot, replace(actual, elevation_m=19)).status is RuleStatus.FAIL
    assert tie.assess(snapshot, replace(actual, north_m=0.5)).status is RuleStatus.FAIL
    assert tie.assess(snapshot, None).status is RuleStatus.UNVERIFIED
    with pytest.raises(ValueError, match="match"):
        tie.assess(snapshot, replace(actual, query=replace(query, kind=ReferenceKind.SUBGRADE)))
    with pytest.raises(ValueError, match="datum"):
        replace(tie, query=replace(query, vertical_datum="wrong datum")).assess(snapshot, None)
    with pytest.raises(ValueError, match="outside"):
        replace(tie, query=replace(query, approach=Approach.FROM_HIGHER_S)).assess(snapshot, None)

    # Independent trigonometric direction of 1e20 radians.
    direction = atan2(-0.6452512852657808, 0.7639704044417283)
    for expected, observed in ((1e20, direction), (direction, 1e20)):
        unwrapped = replace(tie, heading_rad=expected, heading_tolerance_rad=1e-12)
        checked = unwrapped.assess(snapshot, replace(actual, heading_rad=observed))
        assert checked.status is RuleStatus.PASS
        assert checked.heading_residual_rad == pytest.approx(0, abs=1e-12, rel=0)
