"""Reproducible long-corridor mesh and finite search controls."""

from dataclasses import replace
from time import perf_counter

from corridor_control import FRAME, model_for, ref, round_trip, section_at

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop, reassess
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor import SectionInput, assess_reach
from alignment_checker.formation import SectionPoint, StationSpan
from alignment_checker.geometry import Approach
from alignment_checker.interchange import EditableAlignment
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import GradeLine

LENGTH = 24576
HALF = 1024


def _road() -> EditableAlignment:
    base = round_trip().geometry
    domain = replace(base.plan.domain, ref=ref("long"), length_m=LENGTH)
    plan = replace(base.plan, domain=domain, elements=(replace(base.plan.elements[0], length_m=LENGTH),))
    project = replace(base.project, ref=ref("long-project"), alignments=(domain,))
    profile = replace(
        base.profile,
        alignment=domain.ref,
        level_model=ref("long-level"),
        plan_length_m=LENGTH,
        elements=(GradeLine("flat", 0, LENGTH, 11, 0),),
    )
    return EditableAlignment(
        AlignmentGeometry(project, plan, profile),
        StationMap(domain.ref, FRAME.ref, (StationBranch("through", 0, LENGTH, 0),)),
    )


def _sample(road: EditableAlignment, s: int) -> SectionInput:
    item = section_at(road, s, Approach.FROM_LOWER_S if s == LENGTH else Approach.FROM_HIGHER_S)
    z = 9.75 + abs(s % (2 * HALF) - HALF) / 2048
    dem = ref("triangle")
    ground = replace(item.terrain, ref=dem, runs=((SectionPoint(-8, z), SectionPoint(8, z)),))
    return replace(item, terrain=ground, request=replace(item.request, rule_set=ref("long-rules"), terrain=dem))


def test_end_area_convergence() -> None:
    """Recover the exact quadratic quadrature defect at every nested mesh."""
    road = _road()
    model = model_for(road.geometry.profile.level_model)
    model = replace(
        model,
        rule_set=ref("long-rules"),
        rules=tuple(replace(r, stations=StationSpan(0, LENGTH, True)) for r in model.rules),
    )
    for n in (1, 2, 4, 8, 16, 32, 64):
        start = perf_counter()
        samples = tuple(_sample(road, s) for s in range(0, LENGTH + 1, HALF // n))
        result = assess_reach(
            road.geometry,
            model,
            samples,
            zones=(),
            owner=ref("owner"),
            envelope=ref(f"strip-{n}"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        q = result.quantities
        assert q is not None
        assert q.cut_m3 == 0
        excess = q.fill_m3 - 148480
        assert q.fill_m3 > 148480
        assert excess == 2048 / (n * n)
        print(len(samples), q.fill_m3, excess, perf_counter() - start)


def test_catalogue() -> None:
    """Check every result, including an interrupted scan and a binding cap."""
    land, water, supply = map(ref, ("strip", "level", "capacity"))
    price, volume = Objective("haul", "AUD"), Objective("fill", "m3")
    scope = Scope(ref("triangle-analytic"), (land, water, supply), (price, volume))
    inputs = {ref(f"trial-{y}-{i}"): (y, i) for y in range(-16, 17) for i in range(16, 48)}

    def evaluate(key: RevisionRef) -> Evidence:
        y, i = inputs[key]
        h = i / 32
        fill = LENGTH * (4 * h + 2 * h * h) + 1024
        conditions = (abs(y) > 5.5 + 2 * (h + 0.25), h + y / 32 >= 1.25, fill <= 148480)
        checks = tuple(
            (rule, RuleStatus.PASS if ok else RuleStatus.FAIL)
            for rule, ok in zip(scope.required, conditions, strict=True)
        )
        cost = 2 * fill * (1 + y * y / 32)
        return Evidence(key, scope.basis, checks, (Interval(price, cost, cost), Interval(volume, fill, fill)))

    run = reassess(scope, tuple(inputs), evaluate, budget=len(inputs))
    assert run.stop is Stop.COMPLETE
    assert len(run.evaluated) == 1056
    passed = set[tuple[int, int]]()
    for e in run.evaluated:
        y, i = inputs[e.candidate]
        expected = 48 * i * i + 3072 * i + 1024
        assert e.values[1].low == expected
        if e.status(scope) is RuleStatus.PASS:
            passed.add((y, i))
    assert passed == {(y, i) for y in range(9, 17) for i in range(40 - y, 33)}
    assert {inputs[k] for k in run.frontier} == {(y, 40 - y) for y in range(9, 17)}
    print(len(run.evaluated), len(passed), len(run.frontier), run.elapsed_s)
    early = reassess(scope, tuple(inputs), evaluate, budget=800)
    assert early.stop is Stop.CAPPED
    assert not early.frontier
    assert not early.all_failed
