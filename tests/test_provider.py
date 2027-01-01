"""Integrated engineering samples at ambiguous labels and independent knots."""

from dataclasses import replace
from datetime import date

import numpy as np
import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, DesignBasis, Observation, Scope, Severity, Source
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon, TieIn
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.terrain import RasterGrid, RasterQuery, RasterSource, RasterSurface, RasterTile
from alignment_checker.vertical import GradeLine, VerticalProfile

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


def _ref(name: str) -> RevisionRef:
    """Identify one input in the synthetic snapshot."""
    return RevisionRef("P", name, "1")


def _strip(name: str, left: float, right: float) -> FramedPolygon:
    """Build a one-metre-wide strip along the eastbound alignment."""
    return FramedPolygon(_ref(name), CONTEXT, Polygon([(left, -0.5), (right, -0.5), (right, 0.5), (left, 0.5)]))


def test_screening_between_stations() -> None:
    """Keep a footprint violation even where the second point passes its height check."""
    source = RasterSource(_ref("dem"), "ground", "base", "build", "synthetic", "fixture")
    surface = RasterSurface(
        source,
        CONTEXT,
        RasterGrid(2, 2, (0, -1), (100, 0), (0, 2)),
        (RasterTile(_ref("tile"), 0, 0, np.full((2, 2), 10.0), np.ones((2, 2), dtype=bool)),),
    )
    criterion = Criterion(
        _ref("minimum"),
        Source("owner", "synthetic", "1", "A", "fixture", "approved"),
        "road",
        "height",
        "m",
        Bound.MINIMUM,
        1,
        Severity.HARD,
    )
    basis = DesignBasis(_ref("basis"), (criterion,))
    for hit, x, z, expected in zip(
        MAP.inverse(45), (45, 55), (10.9, 11.1), (RuleStatus.FAIL, RuleStatus.PASS), strict=True
    ):
        query = replace(QUERY, location=hit.location)
        point = GEOMETRY.sample(query)
        tie = TieIn(_ref("tie-" + hit.branch_id), query, x, 0, z, 1e-9, 1e-9)
        assert tie.assess(PROJECT, point).status is RuleStatus.PASS
        terrain = surface.sample(RasterQuery(source.ref, CONTEXT, (point.east_m, point.north_m), "base", "build"))
        assert terrain.elevation_m == 10
        height = point.elevation_m - terrain.elevation_m
        scope = Scope(_ref("station-" + hit.branch_id), _ref("base"), "build", "normal", "road")
        measurement = Observation(_ref("obs-" + hit.branch_id), scope, "height", "m", height, height)
        report = basis.assess(scope, date(2027, 1, 1), (measurement,))
        assert report.results[0].effective.status is expected
    footprint = _strip("works", 45, 55)
    index = ExclusionIndex(_strip("survey", 0, 100), (_strip("hazard", 49.99, 50.01),))
    assert surface.check_footprint(footprint, scenario="base", stage="build").covered
    assert index.assess(footprint, ExclusionContact.ANY_CONTACT).status is RuleStatus.FAIL
