"""VER-03 synthetic road with two culverts and an independently measured pay cell."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from corridor_control import ref
from test_corridor_criteria import policy
from test_geological_haul import _CLASSES, _DENSITIES, _EVIDENCE, _GRAPH, _RATES  # pyright: ignore[reportPrivateUsage]
from test_geology import ROCK, surface
from test_profile_culverts import BASE, INVENTORY, RATES, _scope, _site  # pyright: ignore[reportPrivateUsage]

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, frontier
from alignment_checker.candidate_reduction import CandidateGroup, reduce_candidates
from alignment_checker.conditions import Condition
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.formation_search import select_formations
from alignment_checker.geological_haul import allocate_geological_haul
from alignment_checker.geology import GeologicalLayer, classify_geology
from alignment_checker.geometry import Approach
from alignment_checker.profile_culverts import reassess_profile_culverts
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stripping import GroundClass
from alignment_checker.survey_volumes import GrossMeasures
from alignment_checker.terrain_formation import FormationPlan

GATE = policy(Condition(min_height_m=1.98))
LAND, WATER, HAUL = map(ref, ("easement", "water", "haul"))
COST = Objective("partial", "AUD")
SCOPE = Scope(ref("road-replay"), (GATE.rule, LAND, WATER, HAUL), (COST,))
LEVELS = {ref("low"): 10.75, ref("middle"): 11.1875, ref("high"): 11.21875}


def _cell(g: AlignmentGeometry, key: RevisionRef) -> Decimal:
    z = g.profile.evaluate(0, Approach.FROM_HIGHER_S).elevation_m
    assert g.profile.evaluate(4, Approach.FROM_LOWER_S).elevation_m == z
    gross = GrossMeasures(Fraction(8), Fraction(0), 8 * (Fraction(z) - 10))
    layers = (GeologicalLayer(surface("rock-base-flat", lambda x, y: 6), ROCK, GroundClass.COMPETENT),)
    balance = classify_geology(
        surface("flat-ground", lambda x, y: 10),
        surface(f"cell-{key.entity_id}", lambda x, y: z),
        layers,
        gross=gross,
        approval=ref("cell"),
        fill=ROCK,
        replacement=ROCK,
    )
    rates = replace(_RATES, revision=ref("road-rates"), financial=RATES.financial)
    result = allocate_geological_haul(
        balance,
        _GRAPH,
        rates,
        (_CLASSES[-1],),
        _DENSITIES,
        plan_revision=ref(f"haul-{key.entity_id}"),
        scenario=GATE.scenario,
        coverage=_EVIDENCE,
        tolerance_t=1e-9,
        tolerance_cost=1e-9,
    )
    assert result.audit is not None, result.message
    assert result.audit.status is RuleStatus.PASS
    _, replay = result.verify_for_pricing()
    (leg,) = replay.legs
    assert leg.dry_t_km == gross.fill_m3 * Fraction(3, 4) * 5
    assert leg.dry_t_km is not None
    (price,) = (r.money_per_dry_t_km for r in rates.arcs if (r.arc_id,) == leg.flow.path)
    return Decimal(str(leg.dry_t_km)) * Decimal(str(price))


def _evaluate(key: RevisionRef) -> Evidence:
    witness = _scope(key.entity_id, LEVELS[key])

    def assess(k: RevisionRef, g: AlignmentGeometry, p: FormationPlan) -> Evidence:
        assert g == witness.geometry
        assert p.model == witness.model
        # Monotonic profile on flat ground. Each toe stays within +/- 8 m.
        rise = g.profile.evaluate(100, Approach.FROM_LOWER_S).elevation_m - 10
        assert g.profile.grade_bounds()[0] >= 0
        assert 2 + 2 * rise <= 8
        sites = tuple(_site(witness, c) for c in INVENTORY.occurrences)
        assert len({site.flows[0].source for site in sites}) == 2
        assert len({site.flows[0].tailwater_source for site in sites}) == 2
        rows = reassess_profile_culverts(BASE, witness, INVENTORY, sites)
        assert len(rows) == 2
        cost = _cell(g, key)
        for row in rows:
            assert row.issue is None
            passing = [
                o.installation.cost.central
                for o in row.options
                if o.assessment.status is RuleStatus.PASS and o.installation.cost is not None
            ]
            if not passing:
                assert all(o.assessment.status is RuleStatus.FAIL for o in row.options)
                return Evidence(k, SCOPE.basis, ((WATER, RuleStatus.FAIL),), ())
            cost += min(passing)
        return Evidence(
            k,
            SCOPE.basis,
            tuple((r, RuleStatus.PASS) for r in (LAND, WATER, HAUL)),
            (Interval(COST, float(cost), float(cost)),),
        )

    result = select_formations(witness.geometry, GATE, SCOPE, ((key, witness.model),), assess, footprint_rule=LAND)
    return result.trials[0].evidence


def test_integrated_replay() -> None:
    """Hydraulics reject low, formation rejects high, audited partial cost selects middle."""
    rows = tuple(_evaluate(k) for k in LEVELS)
    assert (WATER, RuleStatus.FAIL) in rows[0].checks
    assert (GATE.rule, RuleStatus.FAIL) in rows[2].checks
    assert rows[1].values == (Interval(COST, 3079.06, 3079.06),)
    assert frontier(SCOPE, rows) == (ref("middle"),)
    group = CandidateGroup(ref("unbounded"), SCOPE.basis, tuple(reversed(LEVELS)), ())
    result = reduce_candidates(SCOPE, (group,), lambda _: False, _evaluate)
    assert result.selected == frontier(SCOPE, rows)
    assert result.evaluated == rows[::-1]
