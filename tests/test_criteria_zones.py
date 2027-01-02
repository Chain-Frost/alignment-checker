"""Analytic centreline polygon classification controls with exact station comparisons."""

from dataclasses import replace
from fractions import Fraction

import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria_zones import CriteriaMap, ZoneClass
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import FramedPolygon
from alignment_checker.vertical import GradeLine, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("P", name, "1")


FRAME = SpatialContext(_ref("frame"), "synthetic EN", "local Z", "m", "m", DistanceBasis.GROUND)


def _geometry(*elements: HorizontalElement, position_tolerance_m: float = 0) -> AlignmentGeometry:
    alignment = _ref("axis")
    domain = AlignmentDomain(alignment, FRAME.ref, elements[-1].end_s_m)
    snapshot = ProjectSnapshot(_ref("snapshot"), (FRAME,), (domain,))
    plan = HorizontalAlignment(domain, elements, position_tolerance_m, 0)
    profile = VerticalProfile(
        alignment,
        FRAME.ref,
        domain.length_m,
        FRAME.vertical_datum,
        _ref("levels"),
        ReferenceKind.FINISHED_SURFACE,
        "axis",
        (GradeLine("G", 0, domain.length_m, 10, 0),),
    )
    return AlignmentGeometry(snapshot, plan, profile)


def _area(name: str, shape: Polygon) -> FramedPolygon:
    return FramedPolygon(_ref(name), FRAME, shape)


def _class(name: str, start: float, end: float) -> ZoneClass:
    return ZoneClass(name, _area(name, Polygon([(start, -1), (end, -1), (end, 1), (start, 1)])))


STRAIGHT = _geometry(HorizontalElement("T", HorizontalKind.TANGENT, 0, 100, 0, 0, 0))
COVERAGE = _area("survey", Polygon([(-1, -2), (101, -2), (101, 2), (-1, 2)]))


def test_shared_edges_and_overlap_apply_all_classes() -> None:
    """Keep all closed memberships at exact contacts and inside overlaps."""
    criteria = CriteriaMap(COVERAGE, (_class("soil", -1, 40), _class("rock", 40, 101), _class("fault", 35, 50)))
    assert criteria.boundaries(STRAIGHT) == (0, 35, 40, 50, 100)
    assert criteria.at(STRAIGHT, 0) == ("soil",)
    assert criteria.at(STRAIGHT, Fraction(71, 2)) == ("soil", "fault")
    assert criteria.at(STRAIGHT, 40) == ("soil", "rock", "fault")
    assert criteria.at(STRAIGHT, 50) == ("rock", "fault")
    assert criteria.at(STRAIGHT, 100) == ("rock",)


def test_coverage_hole_and_missing_class() -> None:
    """Retain coverage ring cuts and distinguish survey gaps from class gaps."""
    coverage = _area(
        "survey",
        Polygon(
            [(-1, -2), (101, -2), (101, 2), (-1, 2)],
            holes=[[(30, -1), (40, -1), (40, 1), (30, 1)]],
        ),
    )
    criteria = CriteriaMap(coverage, (_class("soil", 10, 90),))
    assert criteria.boundaries(STRAIGHT) == (0, 10, 30, 40, 90, 100)
    assert criteria.at(STRAIGHT, 30) == ("soil",)
    assert criteria.at(STRAIGHT, 40) == ("soil",)
    with pytest.raises(ValueError, match="outside map coverage"):
        criteria.at(STRAIGHT, 35)
    with pytest.raises(ValueError, match="no mapped class"):
        criteria.at(STRAIGHT, 5)
    with pytest.raises(ValueError, match="outside the alignment domain"):
        criteria.at(STRAIGHT, 101)


def test_tangent_seam_and_isolated_touch() -> None:
    """Rebase the second track and retain a polygon contact at one station."""
    geometry = _geometry(
        HorizontalElement("A", HorizontalKind.TANGENT, 0, 60, 0, 0, 0),
        HorizontalElement("B", HorizontalKind.TANGENT, 60, 40, 60, 0, 0),
    )
    tip = ZoneClass("tip", _area("tip", Polygon([(75, 0), (76, 1), (74, 1)])))
    criteria = CriteriaMap(COVERAGE, (_class("soil", -1, 101), tip))
    assert criteria.boundaries(geometry) == (0, 60, 75, 100)
    assert criteria.at(geometry, 60) == ("soil",)
    assert criteria.at(geometry, 74) == ("soil",)
    assert criteria.at(geometry, 75) == ("soil", "tip")
    assert criteria.at(geometry, 76) == ("soil",)


def test_unrepresentable_cut() -> None:
    """A boundary at exactly one-third metre cannot be shifted to a float."""
    angled = ZoneClass("angled", _area("angled", Polygon([(0, -1), (1, 2), (3, -1)])))
    criteria = CriteriaMap(COVERAGE, (angled,))
    with pytest.raises(ValueError, match="boundary station is not exactly representable"):
        criteria.boundaries(STRAIGHT)
    assert criteria.at(STRAIGHT, Fraction(1, 3)) == ("angled",)


def test_stale_frame() -> None:
    """Reject a stale frame revision even when XY axes and geometry agree."""
    stale_frame = replace(FRAME, ref=replace(FRAME.ref, revision_id="old"))
    stale_coverage = replace(COVERAGE, frame=stale_frame)
    soil = _class("soil", -1, 101)
    with pytest.raises(ValueError, match="same pinned frame"):
        CriteriaMap(stale_coverage, (soil,))
    criteria = CriteriaMap(stale_coverage, (replace(soil, area=replace(soil.area, frame=stale_frame)),))
    with pytest.raises(ValueError, match="same pinned frame"):
        criteria.boundaries(STRAIGHT)


def test_unsupported_geometry_and_rounded_displacement() -> None:
    """Reject curves and tangents with endpoint displacement lost to rounding."""
    criteria = CriteriaMap(COVERAGE, (_class("soil", -1, 101),))
    curved = _geometry(HorizontalElement("curve", HorizontalKind.ARC, 0, 100, 0, 0, 0, 0.01, 0.01))
    with pytest.raises(ValueError, match="requires a tangent plan"):
        criteria.at(curved, 50)
    rounded = _geometry(HorizontalElement("large-coordinate", HorizontalKind.TANGENT, 0, 1, 1e16, 0, 0))
    with pytest.raises(ValueError, match="rounded tangent displacement"):
        criteria.boundaries(rounded)


def test_discontinuous_tangent_seam() -> None:
    """Reject a geometrical jump tolerated by the source plan."""
    geometry = _geometry(
        HorizontalElement("A", HorizontalKind.TANGENT, 0, 60, 0, 0, 0),
        HorizontalElement("B", HorizontalKind.TANGENT, 60, 40, 60.5, 0, 0),
        position_tolerance_m=0.5,
    )
    criteria = CriteriaMap(COVERAGE, (_class("soil", -1, 101),))
    with pytest.raises(ValueError, match="exact tangent continuity"):
        criteria.boundaries(geometry)
