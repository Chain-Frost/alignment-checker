"""Integrated engineering samples at ambiguous labels and independent knots."""

from dataclasses import replace

import pytest
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.vertical import GradeLine, VerticalProfile

from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationBranch, StationMap

LINE = RevisionRef("P", "line", "1")
FRAME = RevisionRef("P", "local", "2")
LEVEL = RevisionRef("P", "levels", "1")
CONTEXT = SpatialContext(FRAME, "synthetic EN", "local Z", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(LINE, FRAME, 100)
PROJECT = ProjectSnapshot(RevisionRef("P", "snapshot", "1"), (CONTEXT,), (DOMAIN,))
MAP = StationMap(LINE, FRAME, (StationBranch("A", 0, 50, 0), StationBranch("B", 50, 100, 40)))
PLAN = HorizontalAlignment(
    DOMAIN,
    (
        HorizontalElement("P1", HorizontalKind.TANGENT, 0, 45, 0, 0, 0),
        HorizontalElement("P2", HorizontalKind.TANGENT, 45, 55, 45, 0, 0),
    ),
    0,
    0,
)
PROFILE = VerticalProfile(
    LINE,
    FRAME,
    100,
    "local Z",
    LEVEL,
    ReferenceKind.SUBGRADE,
    "axis",
    (GradeLine("V1", 0, 55, 10, 0.02), GradeLine("V2", 55, 100, 11.1, 0.02)),
)
GEOMETRY = AlignmentGeometry(PROJECT, PLAN, PROFILE)
QUERY = SampleQuery(MAP.location(45), LEVEL, ReferenceKind.SUBGRADE, "axis", "local Z", Approach.FROM_LOWER_S)


def test_branches() -> None:
    """Check the four distinct limits at two canonical stations sharing one label."""
    PROJECT.validate_station_map(MAP)
    points = [
        GEOMETRY.sample(replace(QUERY, location=match.location, approach=side))
        for match in MAP.inverse(45)
        for side in (Approach.FROM_LOWER_S, Approach.FROM_HIGHER_S)
    ]
    assert [(p.plan_element_id, p.profile_element_id) for p in points] == [
        ("P1", "V1"),
        ("P2", "V1"),
        ("P2", "V1"),
        ("P2", "V2"),
    ]
    for point, (x, z) in zip(points, [(45, 10.9)] * 2 + [(55, 11.1)] * 2, strict=True):
        assert (point.east_m, point.north_m, point.elevation_m) == pytest.approx((x, 0, z), abs=1e-9, rel=0)
        assert point.grade_dz_ds == 0.02


def test_mismatch() -> None:
    """Reject divergent extents and identities before returning a plausible sample."""
    with pytest.raises(ValueError, match="domain"):
        replace(GEOMETRY, profile=replace(PROFILE, plan_length_m=55, elements=PROFILE.elements[:1]))
    with pytest.raises(ValueError, match="domain"):
        replace(GEOMETRY, plan=replace(PLAN, domain=replace(DOMAIN, ref=replace(LINE, revision_id="2"))))
    with pytest.raises(ValueError, match="datum"):
        replace(GEOMETRY, profile=replace(PROFILE, vertical_datum="other"))
    with pytest.raises(ValueError, match="mapping"):
        GEOMETRY.sample(replace(QUERY, kind=ReferenceKind.RAILHEAD))
