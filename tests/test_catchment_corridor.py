"""Synthetic full-width exclusion and external peak control for a finite search."""

from dataclasses import replace

import pytest
from corridor_control import ASSET, FRAME, model_for, ref, round_trip, section_at
from shapely import Polygon
from test_hydraulic_screen import EVENTS, MASK, NET, PEAK, RULE

from alignment_checker.assessment import Evidence, Interval, Objective, Scan, Scope, Stop
from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.geometry import Approach
from alignment_checker.hydraulic_screen import screen_peak_levels
from alignment_checker.profile_search import ProfileLimits, search_profiles
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.sweep import SweepSection, assess_sweep_exclusions, bound_sweep
from alignment_checker.vertical import GradeLine

LIMIT, LAND = ref("profile limits"), ref("protected strip")
PRICE = Objective("gross fill placement", "AUD")
INDEX = ExclusionIndex(
    MASK, (FramedPolygon(LAND, FRAME, Polygon([(50.1, 4.9), (50.2, 4.9), (50.2, 5.1), (50.1, 5.1)])),)
)
HEIGHTS = (0.5, 1.0, 1.25, 1.5, 1.75)


def corridor(case: str, heights: tuple[float, ...] = HEIGHTS) -> Scan:
    """Rebuild all evidence for each proposed level on the recovered plan."""
    road = round_trip()
    scope = Scope(ref(case), (LIMIT, LAND, RULE.ref), (PRICE,))
    profiles = tuple(
        replace(road.geometry.profile, level_model=ref(str(h)), elements=(GradeLine("flat", 0, 100, 10 + h, 0),))
        for h in heights
    )

    def assess(g: AlignmentGeometry) -> Evidence:
        key = g.profile.level_model
        model = model_for(key)
        record = replace(road, geometry=g)
        inputs = tuple(
            replace(section_at(record, s, side), trace_ref=ref(f"{key.entity_id}-{s}"))
            for s, side in ((0, Approach.FROM_HIGHER_S), (35, Approach.FROM_HIGHER_S), (100, Approach.FROM_LOWER_S))
        )
        result = assess_reach(
            g,
            model,
            inputs,
            zones=(),
            owner=ref("owner"),
            envelope=ref(f"strip-{key.entity_id}"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        q = result.quantities
        assert q is not None
        h = g.profile.elements[0].z_start_m - 10
        assert q.fill_m3 == 100 * (4 * h + 2 * h * h)
        edges: list[SweepSection] = []
        for section in result.evaluations:
            trace = section.trace
            assert trace is not None
            assert (trace.min_u_m, trace.max_u_m) == (-2 - 2 * h, 2 + 2 * h)
            edges.append(SweepSection(section.sample.query.location.s_m, trace.min_u_m, trace.max_u_m))
        sweep = bound_sweep(
            g.project, g.plan, q.sampled_envelope.ref, edges[0], edges[-1], area_gap_limit_m2=0, max_panels=1
        )
        land = assess_sweep_exclusions(sweep, INDEX, ExclusionContact.ANY_CONTACT).status
        upper = 10.0 if case == "lower" else 10.25
        peaks = tuple(
            replace(
                PEAK,
                event=e,
                profile=key,
                formation=model.template.ref,
                source=ref(f"{case}-{key.entity_id}-{i}"),
                low_m=upper if i else 9.0,
                high_m=upper if i else 9.75,
            )
            for i, e in enumerate(EVENTS)
        )
        if h == 1.25:
            if case == "missing":
                peaks = peaks[:1]
            if case == "uncertain":
                peaks = (peaks[0], replace(peaks[1], high_m=10.5))
        water = screen_peak_levels(
            g, NET, asset=ASSET, formation=model.template.ref, criterion=RULE, events=EVENTS, evidence=peaks
        )
        cost = 8 * q.fill_m3
        return Evidence(key, scope.basis, ((LAND, land), (RULE.ref, water.status)), (Interval(PRICE, cost, cost),))

    return search_profiles(
        road.geometry, profiles, ProfileLimits(LIMIT, 10, 12, 0, 0, ()), scope, assess, budget=len(profiles)
    )


@pytest.mark.parametrize(
    ("case", "winner"), [("base", "1.25"), ("lower", "1.0"), ("missing", None), ("uncertain", None)]
)
def test_selection(case: str, winner: str | None) -> None:
    """Check direct costs and distinguish missing evidence from definite rejection."""
    scan = corridor(case)
    assert scan.stop is Stop.COMPLETE
    assert [row.values[0].low for row in scan.evaluated] == [2000, 4800, 6500, 8400, 10500]
    assert scan.frontier == (() if winner is None else (ref(winner),))
    assert not scan.all_failed
    for h, row in zip(HEIGHTS, scan.evaluated, strict=True):
        checks = dict(row.checks)
        assert checks[LAND] is (RuleStatus.FAIL if h >= 1.45 else RuleStatus.PASS)
        minimum = 1 if case == "lower" else 1.25
        expected = RuleStatus.FAIL if h < minimum else RuleStatus.PASS
        if winner is None and h == 1.25:
            expected = RuleStatus.UNVERIFIED
        assert checks[RULE.ref] is expected


def test_dense_catalogue() -> None:
    """Independent analytical feasible set, in reverse offer order."""
    heights = tuple(0.5 + i / 128 for i in reversed(range(129)))
    scan = corridor("base", heights)
    assert scan.stop is Stop.COMPLETE
    assert scan.frontier == (ref("1.25"),)
    assert len(scan.evaluated) == 129
    for row in scan.evaluated:
        h = float(row.candidate.entity_id)
        checks = dict(row.checks)
        assert checks[LAND] is (RuleStatus.PASS if 2 + 2 * h < 4.9 else RuleStatus.FAIL)
        assert checks[RULE.ref] is (RuleStatus.PASS if h >= 1.25 else RuleStatus.FAIL)
        assert row.values[0].low == 800 * (4 * h + 2 * h * h)
