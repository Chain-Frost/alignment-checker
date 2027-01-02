"""Independent analytic controls for conservative continuous footprint screening."""

from math import cos, pi, sin

import pytest
from shapely import Point, Polygon

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.sweep import (
    SweepBounds,
    SweepCoverage,
    SweepSection,
    SweepStop,
    assess_sweep_exclusions,
    bound_sweep,
)


def _rectangle(west: float, south: float, east: float, north: float) -> Polygon:
    return Polygon([(west, south), (east, south), (east, north), (west, north)])


def _ref(entity: str) -> RevisionRef:
    return RevisionRef("synthetic", entity, "1")


def _fixture(
    kind: HorizontalKind, k: float = 0.0, *, end_k: float | None = None, translation: float = 0.0
) -> tuple[ProjectSnapshot, HorizontalAlignment, SpatialContext]:
    frame = SpatialContext(_ref("frame"), "local east north", "local z", "m", "m", DistanceBasis.GROUND)
    domain = AlignmentDomain(_ref("road"), frame.ref, 10)
    element = HorizontalElement("A", kind, 0, 10, translation, translation, 0, k, k if end_k is None else end_k)
    snapshot = ProjectSnapshot(_ref("snapshot"), (frame,), (domain,))
    return snapshot, HorizontalAlignment(domain, (element,), 0, 0), frame


_START = SweepSection(0, -1, 1)
_END = SweepSection(10, -1, 1)


def _bounds(
    project: ProjectSnapshot,
    plan: HorizontalAlignment,
    *,
    gap: float = 0.04,
    n: int = 64,
    start: SweepSection = _START,
    end: SweepSection = _END,
) -> SweepBounds:
    return bound_sweep(project, plan, _ref("affine formation"), start, end, area_gap_limit_m2=gap, max_panels=n)


@pytest.mark.parametrize("k", [0.1, -0.1])
def test_annular_sector_area_and_refinement(k: float) -> None:
    """Check both turn senses against the independent annular sector formula."""
    project, plan, _ = _fixture(HorizontalKind.ARC, k)
    coarse = _bounds(project, plan, n=2)
    fine = _bounds(project, plan)
    expected_area = 0.5 * (11**2 - 9**2) * 1
    assert coarse.stop is SweepStop.PANEL_LIMIT
    assert fine.stop is SweepStop.TARGET_MET
    assert len(coarse.panels) < len(fine.panels) <= fine.max_panels
    assert coarse.area_gap_m2 is not None
    assert fine.area_gap_m2 is not None
    assert 0 < fine.area_gap_m2 <= fine.area_gap_limit_m2 < coarse.area_gap_m2
    for bounds in (coarse, fine):
        inner = sum(panel.inner.geometry.area for panel in bounds.panels if panel.inner is not None)
        outer = sum(panel.outer.geometry.area for panel in bounds.panels)
        assert inner < expected_area < outer
        assert bounds.area_gap_m2 == pytest.approx(outer - inner, abs=1e-9)
        assert bounds.alignment == plan.domain.ref
        assert bounds.snapshot == project.ref


def test_thin_exclusion_between_coarse_sections_and_coverage() -> None:
    """A 20 mm polygon follows the outer sector away from the endpoint chord."""
    project, plan, frame = _fixture(HorizontalKind.ARC, 0.1)
    bounds = _bounds(project, plan)
    x, y = 10.95 * sin(0.5), 10 - 10.95 * cos(0.5)
    thin_polygon = _rectangle(x - 0.01, y - 0.01, x + 0.01, y + 0.01)
    thin = FramedPolygon(_ref("thin"), frame, thin_polygon)
    sampled_strip = Polygon([(0, -1), (11 * sin(1), 10 - 11 * cos(1)), (9 * sin(1), 10 - 9 * cos(1)), (0, 1)])
    assert sampled_strip.disjoint(thin.geometry)
    survey_polygon = _rectangle(-1, -2, 12, 8)
    coverage = FramedPolygon(_ref("survey"), frame, survey_polygon)
    holes = FramedPolygon(_ref("survey"), frame, Polygon(survey_polygon.exterior, [thin_polygon.exterior]))
    for contact in ExclusionContact:
        detected = assess_sweep_exclusions(bounds, ExclusionIndex(coverage, (thin,)), contact)
        assert detected.status is RuleStatus.FAIL
        assert detected.definite_hits == (thin.ref,)
        assert detected.coverage is SweepCoverage.COVERED
        incomplete = assess_sweep_exclusions(bounds, ExclusionIndex(holes, ()), contact)
        assert incomplete.coverage is SweepCoverage.UNCOVERED
        assert incomplete.status is RuleStatus.UNVERIFIED
        both = assess_sweep_exclusions(bounds, ExclusionIndex(holes, (thin,)), contact)
        assert both.coverage is SweepCoverage.UNCOVERED
        assert both.status is RuleStatus.FAIL
        clear = assess_sweep_exclusions(bounds, ExclusionIndex(coverage, ()), contact)
        assert clear.status is RuleStatus.PASS


def test_boundary_contact_and_exhausted_refinement() -> None:
    """A tangent with exact vertices distinguishes point contact from overlap."""
    project, plan, frame = _fixture(HorizontalKind.TANGENT)
    bounds = _bounds(project, plan, gap=0, n=1)
    assert bounds.stop is SweepStop.TARGET_MET
    assert bounds.area_gap_m2 == 0
    touch = FramedPolygon(_ref("touch"), frame, _rectangle(2, 1, 4, 2))
    coverage = FramedPolygon(_ref("survey"), frame, _rectangle(0, -1, 10, 1))
    index = ExclusionIndex(coverage, (touch,))
    assert assess_sweep_exclusions(bounds, index, ExclusionContact.ANY_CONTACT).status is RuleStatus.FAIL
    assert assess_sweep_exclusions(bounds, index, ExclusionContact.POSITIVE_AREA).status is RuleStatus.PASS

    project, plan, frame = _fixture(HorizontalKind.ARC, 0.1)
    bounds = _bounds(project, plan, gap=0, n=1)
    broad = FramedPolygon(_ref("broad"), frame, _rectangle(-20, -20, 20, 20))
    incomplete = assess_sweep_exclusions(bounds, ExclusionIndex(broad, ()), ExclusionContact.ANY_CONTACT)
    assert bounds.stop is SweepStop.PANEL_LIMIT
    assert incomplete.status is RuleStatus.UNVERIFIED
    assert incomplete.coverage is SweepCoverage.COVERED


def test_affine_edge_controls_and_outer_only_hit() -> None:
    """Check a widening strip and retain uncertainty where only the outer bound hits."""
    project, plan, frame = _fixture(HorizontalKind.ARC, 0.1)
    start, end = SweepSection(0, -1, 0.5), SweepSection(10, -2, 2)
    bounds = _bounds(project, plan, gap=0.4, n=128, start=start, end=end)
    assert bounds.stop is SweepStop.TARGET_MET
    for panel in bounds.panels:
        s = (panel.start_s_m + panel.end_s_m) / 2
        right, left = -1 - s / 10, 0.5 + 1.5 * s / 10
        assert panel.inner is not None
        u = (right + left) / 2
        center = Point((10 - u) * sin(s / 10), 10 - (10 - u) * cos(s / 10))
        assert panel.inner.geometry.contains(center)
        for u in (right, left):
            edge = Point((10 - u) * sin(s / 10), 10 - (10 - u) * cos(s / 10))
            assert panel.outer.geometry.covers(edge)
            assert not panel.inner.geometry.contains(edge)
    coarse = _bounds(project, plan, n=1)
    x, y = 11.5 * sin(0.1), 10 - 11.5 * cos(0.1)
    uncertain = FramedPolygon(_ref("outer only"), frame, _rectangle(x - 0.01, y - 0.01, x + 0.01, y + 0.01))
    survey = FramedPolygon(_ref("survey"), frame, _rectangle(-20, -20, 20, 20))
    evidence = assess_sweep_exclusions(coarse, ExclusionIndex(survey, (uncertain,)), ExclusionContact.ANY_CONTACT)
    assert evidence.status is RuleStatus.UNVERIFIED
    assert evidence.definite_hits == ()
    assert evidence.possible_hits == (uncertain.ref,)


def test_unsupported_and_numerically_unresolved_inputs() -> None:
    """No evidence implies no clearance, including an unsupported cloth or focal reach."""
    project, plan, frame = _fixture(HorizontalKind.CLOTHOID, 0.1, end_k=0.2)
    coverage = FramedPolygon(_ref("survey"), frame, _rectangle(-20, -20, 20, 20))
    bounds = _bounds(project, plan)
    assert bounds.stop is SweepStop.UNSUPPORTED
    result = assess_sweep_exclusions(bounds, ExclusionIndex(coverage, ()), ExclusionContact.ANY_CONTACT)
    assert result.status is RuleStatus.UNVERIFIED
    assert result.coverage is SweepCoverage.UNVERIFIED

    project, plan, _ = _fixture(HorizontalKind.ARC, 0.2)
    assert _bounds(project, plan, end=SweepSection(10, -1, 6)).stop is SweepStop.UNSUPPORTED
    project, plan, _ = _fixture(HorizontalKind.ARC, pi / 10)
    assert _bounds(project, plan).stop is SweepStop.UNSUPPORTED
    project, plan, _ = _fixture(HorizontalKind.TANGENT, translation=1e20)
    assert _bounds(project, plan, n=2).stop is not SweepStop.TARGET_MET
    with pytest.raises(ValueError, match="panel budget"):
        _bounds(project, plan, n=0)
