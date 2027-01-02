"""Independently check a grade and culvert product search with synthetic rates."""

from dataclasses import replace
from decimal import Decimal

import pytest
from corridor_control import FRAME, ROAD, STAGE, ref
from test_culvert_catalogue import BOOK, BOX, PIPE, rate
from test_culvert_geometry import LEVEL, POLICY, ROAD_LEVEL
from test_culvert_screen import HIGH, SUB
from test_hydraulic_screen import BASIS
from test_survey_daylight import MESH, SCOPE

from alignment_checker.contracts import RuleStatus
from alignment_checker.crossing_cases import RequiredCase
from alignment_checker.crossing_search import CrossingStudy, GradeChoice, search_crossings
from alignment_checker.design_flows import FlowScope, RationalApproval, RationalInputs, Tailwater, catchment_design_flow
from alignment_checker.formation import Coverage
from alignment_checker.pricing import MeasureUnit, ValueRange
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.vertical import GradeLine
from alignment_checker.waterways import AlignmentTrace, AreaSupport, DrainageNetwork, DrainageNode, DrainageReach

NETWORK = DrainageNetwork(
    BASIS,
    (
        DrainageNode("up", (50, 5), (AreaSupport("upper", 50000),), ()),
        DrainageNode("site", (50, 0), (AreaSupport("local", 30000),), ()),
        DrainageNode("end", (50, -5), (), ()),
    ),
    (DrainageReach(ref("stream"), ((50, 5), (50, 0), (50, -5)), ((0, "up"), (1, "site"), (2, "end"))),),
)
INVENTORY = NETWORK.screen(AlignmentTrace(ROAD, FRAME, ((0, 0), (100, 0)), (0, 100)))
CROSSING = INVENTORY.occurrences[0]
BOUNDARY = FlowScope(CROSSING.key, HIGH.case, HIGH.event, STAGE, BASIS.scenario, FRAME.ref)
INPUTS = RationalInputs(BOUNDARY, ref("runoff"), ref("rain"), ref("time"), 0.5, 112.5, 1200, 1200)
APPROVAL = RationalApproval(ref("Q"), ref("method"), ref("applies"), ref("review"), CROSSING, INPUTS, 0, 80000)
FLOW = catchment_design_flow(
    APPROVAL, Tailwater(BOUNDARY, ref("downstream"), FRAME.vertical_datum, 9.9), (SUB,), inventory=INVENTORY
)
FILL = replace(rate("bulk", MeasureUnit.M, 1), unit=MeasureUnit.M3, material=ref("fill"), state="compacted")
RATES = replace(BOOK, rates=tuple(replace(r, stage=STAGE) for r in (*BOOK.rates, FILL)))
CROWN = replace(SUB, ref=ref("crown"), metric="subgrade.internal_crown_gap", limit=0.125)
STUDY = CrossingStudy(
    ref("comparison"),
    SCOPE,
    MESH,
    CROSSING,
    INVENTORY,
    0,
    0,
    POLICY,
    1e-9,
    1e-12,
    ProfileLimits(ref("limits"), 10.5, 11.75, 0, 0, ()),
    ref("hydraulics"),
    (RequiredCase(FLOW.event, FLOW.case, (SUB,)),),
    (FLOW,),
    (PIPE, BOX),
    ((PIPE.ref, CROWN), (BOX.ref, CROWN)),
    RATES,
    "bulk",
)


def choice(q: int) -> GradeChoice:
    """Construct a flat grade q quarter metres above ground for this reach."""
    layout = ref(f"layout-{q}")
    z = 10 + q / 4
    return GradeChoice(
        layout,
        ref(f"grade-{q}"),
        GradeLine("grade", 0, 100, z, 0),
        replace(ROAD_LEVEL, level_model=ref(f"surface-{q}")),
        (replace(LEVEL, geometry=layout, elevation_m=z + 0.25, source=ref(f"crest-{q}")),),
    )


CHOICES = tuple(choice(q) for q in range(3, 8))


def test_tradeoff() -> None:
    """Enumerate all five grades by two products from the routed catchment."""
    assert FLOW.discharge_m3_s == 1.25
    result = search_crossings(STUDY, CHOICES)
    assert result.complete
    assert len(result.trials) == 10
    for i, trial in enumerate(result.trials):
        q = i // 2 + 3
        length = 4 + q
        volume = 100 * (q + q * q / 8)
        assert trial.gross.fill_m3 == volume
        assert trial.gross.footprint_m2 == length * 100
        assert trial.geometry.length_m == length
        cost = 500 + length * (100 if i % 2 == 0 else 150) + volume
        assert trial.evidence.values[0].low == trial.evidence.values[0].high == cost
        assert trial.evidence.status(result.scope) is (RuleStatus.PASS if i >= 3 else RuleStatus.FAIL)
    assert set(result.frontier) == {ref("layout-4/item/B1200"), ref("layout-5/item/P900")}
    assert search_crossings(STUDY, CHOICES[::-1]).frontier == result.frontier


def test_changes_in_flow_and_rates() -> None:
    """Increased flow or a higher fill rate shifts the eligible minimum."""
    higher = replace(FLOW, discharge_m3_s=1.5, source=ref("changed"))
    costly = replace(RATES, rates=(*RATES.rates[:-1], replace(RATES.rates[-1], value=ValueRange.exact(Decimal(2)))))
    for study in (replace(STUDY, flows=(higher,)), replace(STUDY, book=costly)):
        assert search_crossings(study, CHOICES).frontier == (ref("layout-4/item/B1200"),)


def test_fail_closed() -> None:
    """Missing prices, missing evidence and insufficient crown clearance block ranking."""
    for study in (
        replace(STUDY, flows=()),
        replace(STUDY, book=replace(RATES, rates=RATES.rates[:-1])),
        replace(STUDY, mesh=replace(MESH, faces=())),
    ):
        result = search_crossings(study, CHOICES)
        assert not result.complete
        assert not result.frontier
    high = replace(CROWN, limit=2)
    denied = search_crossings(replace(STUDY, crown_rules=((PIPE.ref, high), (BOX.ref, high))), CHOICES)
    assert denied.complete
    assert not denied.frontier
    assert not search_crossings(replace(STUDY, limits=replace(STUDY.limits, maximum_m=10.75)), CHOICES).frontier
    with pytest.raises(ValueError, match="Repeated"):
        search_crossings(STUDY, (CHOICES[0], CHOICES[0]))


def test_incomplete_inventory_and_rule_reuse() -> None:
    """A partial stream search or conflicting crown criteria cannot define an optimum."""
    with pytest.raises(ValueError, match="complete inventory"):
        search_crossings(replace(STUDY, inventory=replace(INVENTORY, coverage=Coverage.PARTIAL)), CHOICES)
    with pytest.raises(ValueError, match="criterion"):
        search_crossings(
            replace(STUDY, crown_rules=((PIPE.ref, CROWN), (BOX.ref, replace(CROWN, limit=0.25)))), CHOICES
        )
    incomplete = replace(STUDY, cases=(replace(STUDY.cases[0], obstruction=ref("debris")),))
    run = search_crossings(incomplete, CHOICES)
    assert not run.complete
    assert not run.frontier


def test_revision_conflicts() -> None:
    """Neither source nor derived levels can be silently repurposed."""
    base = SCOPE.geometry.profile
    with pytest.raises(ValueError, match="source subgrade"):
        search_crossings(STUDY, (replace(choice(5), profile=base.level_model),))
    bound = replace(SCOPE, geometry=replace(SCOPE.geometry, profile=replace(base, reference_offsets=(ROAD_LEVEL,))))
    with pytest.raises(ValueError, match="registered revision"):
        search_crossings(replace(STUDY, scope=bound), (replace(choice(5), road=ROAD_LEVEL),))
    with pytest.raises(ValueError, match="separate revisions"):
        search_crossings(STUDY, (replace(choice(4), profile=choice(5).road.level_model), choice(5)))
