"""Analytic small, local solids and invalid partition controls."""

from dataclasses import replace

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.earthworks import EarthworksReach, SectionSlice, integrate_reach, total_partition
from alignment_checker.formation import (
    AssetKind,
    Coverage,
    Footprint,
    FormationEvidence,
    HeightCondition,
    MaterialPolygon,
    SectionBreakline,
    SectionPoint,
    SectionRequest,
    SectionResult,
    Side,
    SideSection,
    Transition,
    TransitionKind,
)
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("P", name, "1")


LINE = _ref("line")
FRAME = _ref("frame")
LEVEL = _ref("level")
GROUND = _ref("dem")
CONTEXT = SpatialContext(FRAME, "local", "datum", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(LINE, FRAME, 100)
PROJECT = ProjectSnapshot(_ref("snapshot"), (CONTEXT,), (DOMAIN,))
PROFILE = VerticalProfile(
    LINE, FRAME, 100, "datum", LEVEL, ReferenceKind.SUBGRADE, "road", (GradeLine("v", 0, 100, 10, 0.02),)
)
EVIDENCE = FormationEvidence(_ref("method"), (GROUND,), _ref("policy"), Coverage.COMPLETE)
LEFT = (_ref("left"),)
RIGHT = (_ref("right"),)


def _geometry(k: float = 0) -> AlignmentGeometry:
    element = HorizontalElement("p", HorizontalKind.ARC if k else HorizontalKind.TANGENT, 0, 100, 0, 0, 0, k, k)
    return AlignmentGeometry(PROJECT, HorizontalAlignment(DOMAIN, (element,), 0, 0), PROFILE)


def _box(a: float, b: float, base: float, height: float, condition: HeightCondition) -> MaterialPolygon:
    corners = tuple(
        SectionPoint(u, z) for u, z in ((a, base), (b, base), (b, base + height), (a, base + height), (a, base))
    )
    return MaterialPolygon(_ref(condition.value), _ref("state"), condition, corners, (b - a) * height)


def _slice(s: float, h: float, *, mixed: bool = False, layer: bool = False) -> SectionSlice:
    pivot = SectionPoint(0, 10 + 0.02 * s)
    req = SectionRequest(
        EngineeringLocation(LINE, FRAME, s),
        AssetKind.ROAD,
        LEVEL,
        pivot,
        0,
        GROUND,
        _ref("zones"),
        _ref("template"),
        _ref("rules"),
        _ref("stage"),
        _ref("case"),
        _ref("policy"),
    )
    sides = tuple(
        SideSection(
            side, rules, (SectionBreakline("platform", (pivot, SectionPoint(edge, pivot.z_m))),), (), None, EVIDENCE
        )
        for side, rules, edge in ((Side.LEFT, LEFT, 0.5), (Side.RIGHT, RIGHT, -0.5))
    )
    polygons = (_box(0 if mixed else -0.5, 0.5, pivot.z_m - h, h, HeightCondition.FILL),) if h else ()
    if mixed:
        polygons += (_box(-0.5, 0, pivot.z_m, 1, HeightCondition.CUT),)
    layers = (_box(-0.5, 0.5, pivot.z_m, 0.25, HeightCondition.FILL),) if layer else ()
    trace = Footprint(_ref(f"trace-{s}"), req, LEFT, RIGHT, None, EVIDENCE)
    sample = _geometry().sample(
        SampleQuery(
            req.location,
            LEVEL,
            ReferenceKind.SUBGRADE,
            "road",
            "datum",
            Approach.FROM_LOWER_S if s else Approach.FROM_HIGHER_S,
        )
    )
    return SectionSlice(SectionResult(req, sides, polygons, trace, EVIDENCE, RuleStatus.PASS), sample, layers)


def _reach(*sections: SectionSlice, k: float = 0) -> EarthworksReach:
    sections = tuple(
        replace(
            item,
            sample=_geometry(k).sample(
                replace(
                    item.sample.query,
                    approach=Approach.FROM_LOWER_S
                    if i == len(sections) - 1 and item.station_m
                    else Approach.FROM_HIGHER_S,
                )
            ),
        )
        for i, item in enumerate(sections)
    )
    return integrate_reach(
        _geometry(k), sections, owner=_ref("owner"), envelope=_ref("envelope"), area_tolerance_m2=1e-12
    )


def test_prism_wedge_and_separate_layers() -> None:
    """Check the repeated label interval and a zero-area wedge end."""
    reach = _reach(_slice(45, 0.9, layer=True), _slice(55, 1.1, layer=True))
    assert reach.fill_m3 == pytest.approx(10, rel=0, abs=1e-9)
    assert reach.cut_m3 == 0
    assert [v.volume_m3 for v in reach.volumes if v.key.layer] == [2.5]
    assert reach.sampled_envelope.geometry.area == 10
    assert _reach(_slice(0, 0), _slice(10, 2)).fill_m3 == 10
    assert _reach(_slice(0, 2), _slice(10, 2)).fill_m3 == 20


def test_annular_sectors() -> None:
    """Compare a mixed section on both bends to annular sector volumes."""
    for sign in (-1, 1):
        reach = _reach(_slice(0, 1, mixed=True), _slice(10, 1, mixed=True), k=sign / 25)
        assert reach.fill_m3 == pytest.approx(abs(25**2 - (25 - sign * 0.5) ** 2) * 0.2, abs=1e-9, rel=0)
        assert reach.cut_m3 == pytest.approx(abs(25**2 - (25 + sign * 0.5) ** 2) * 0.2, abs=1e-9, rel=0)
        assert reach.fill_m3 + reach.cut_m3 == pytest.approx(10, abs=1e-9, rel=0)


def test_refinement() -> None:
    """Halving uniform steps quarters trapezoidal error for quadratic area."""
    for n in (1, 2, 4, 8, 16):
        result = _reach(*(_slice(i / n, (i / n) ** 2) for i in range(n + 1)))
        assert result.fill_m3 - 1 / 3 == pytest.approx(1 / (6 * n**2), abs=1e-9, rel=0)


def test_reject_bad_reach() -> None:
    """Reject missing, stale, duplicate, folded and inconsistent evidence."""
    a, b = _slice(0, 1), _slice(1, 1)
    with pytest.raises(ValueError, match="passing"):
        replace(a, result=replace(a.result, status=RuleStatus.UNVERIFIED))
    with pytest.raises(ValueError, match="increase"):
        _reach(a, a)
    with pytest.raises(ValueError, match="Overlapping"):
        _reach(a, replace(b, result=replace(b.result, materials=b.result.materials * 2)))
    with pytest.raises(ValueError, match="area"):
        _reach(a, replace(b, result=replace(b.result, materials=(replace(b.result.materials[0], area_m2=2),))))
    with pytest.raises(ValueError, match="folded"):
        _reach(a, b, k=2)
    with pytest.raises(ValueError, match="quarter turn"):
        _reach(a, _slice(50, 1), k=1 / 25)
    assert b.result.footprint is not None
    request = replace(b.result.request, stage=_ref("other"))
    with pytest.raises(ValueError, match="context"):
        _reach(
            a,
            replace(
                b, result=replace(b.result, request=request, footprint=replace(b.result.footprint, request=request))
            ),
        )
    rules = (_ref("other"),)
    side = replace(b.result.sides[0], rules=rules)
    with pytest.raises(ValueError, match="treatment"):
        _reach(
            a,
            replace(
                b,
                result=replace(
                    b.result, sides=(side, b.result.sides[1]), footprint=replace(b.result.footprint, left_rules=rules)
                ),
            ),
        )


def test_partition() -> None:
    """Share the event station while counting each interval exactly once."""
    a = _reach(_slice(0, 1), _slice(5, 1))
    b = replace(_reach(_slice(5, 2), _slice(10, 2)), owner=_ref("other"))
    (volume,) = total_partition((a, b), start_m=0, end_m=10)
    assert volume.volume_m3 == 15
    for parts in ((a, a, b), (b,)):
        with pytest.raises(ValueError, match="gap or ownership"):
            total_partition(parts, start_m=0, end_m=10)
    with pytest.raises(ValueError, match="extent"):
        total_partition((a,), start_m=0, end_m=10)


def test_sample_binding_and_offset_pivot() -> None:
    """Reject stale plan coordinates, accept an equivalent off-axis pivot."""
    a, b = _slice(0, 1), _slice(1, 1)
    assert a.result.footprint is not None
    req = replace(a.result.request, design_pivot=SectionPoint(0.25, 10))
    offset = replace(a, result=replace(a.result, request=req, footprint=replace(a.result.footprint, request=req)))
    assert _reach(offset, b).fill_m3 == 1
    with pytest.raises(ValueError, match="Source sample"):
        integrate_reach(
            _geometry(),
            (a, replace(b, sample=replace(b.sample, east_m=0))),
            owner=_ref("owner"),
            envelope=_ref("sweep"),
            area_tolerance_m2=0,
        )


def test_continuous_transition_evidence() -> None:
    """Require continuous authority on the changing side at the exact limits."""
    blend = Transition(
        _ref("blend"), _ref("narrow"), _ref("wide"), 0, 1, TransitionKind.CONTINUOUS, _ref("policy"), _ref("method")
    )
    slices: list[SectionSlice] = []
    for station, treatment in ((0, blend.source), (1, blend.target)):
        section = _slice(station, 1)
        result = section.result
        assert result.footprint is not None
        rules = (_ref(f"rule-{station}"),)
        side = replace(result.sides[0], rules=rules, evidence=replace(EVIDENCE, sources=(treatment, blend.ref)))
        slices.append(
            replace(
                section,
                result=replace(
                    result, sides=(side, result.sides[1]), footprint=replace(result.footprint, left_rules=rules)
                ),
            )
        )

    def calculate(change: Transition) -> EarthworksReach:
        return integrate_reach(
            _geometry(),
            tuple(slices),
            owner=_ref("owner"),
            envelope=_ref("sweep"),
            area_tolerance_m2=0,
            transitions=((Side.LEFT, change),),
        )

    assert calculate(blend).fill_m3 == 1
    assert calculate(replace(blend, end_m=2)).fill_m3 == 1
    with pytest.raises(ValueError, match="covering"):
        calculate(replace(blend, end_m=0.5))
    with pytest.raises(ValueError, match="transition evidence"):
        calculate(replace(blend, ref=_ref("unrelated")))
