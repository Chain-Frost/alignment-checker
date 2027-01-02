"""Direct Cartesian control for a two-stream grade and culvert study."""

from dataclasses import replace
from itertools import product

import pytest
from corridor_control import FRAME, ROAD, ref
from test_crossing_search import BASIS, CHOICES, FLOW, STUDY

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor_crossings import CorridorSearch, Independence, Site, search_corridor
from alignment_checker.crossing_search import GradeChoice, search_crossings
from alignment_checker.geometry import Approach
from alignment_checker.profile_search import LevelLock
from alignment_checker.waterways import AlignmentTrace, AreaSupport, DrainageNetwork, DrainageNode, DrainageReach

NETWORK = DrainageNetwork(
    BASIS,
    tuple(
        DrainageNode(f"{x}-{i}", (x, y), (AreaSupport(str(x), 80000),) if i == 0 else (), ())
        for x in (25, 75)
        for i, y in enumerate((5, 0, -5))
    ),
    tuple(
        DrainageReach(ref(f"stream-{x}"), ((x, 5), (x, 0), (x, -5)), tuple((i, f"{x}-{i}") for i in range(3)))
        for x in (25, 75)
    ),
)
INVENTORY = NETWORK.screen(AlignmentTrace(ROAD, FRAME, ((0, 0), (100, 0)), (0, 100)))


def local(c: GradeChoice, i: int) -> GradeChoice:
    """Pin each site's independent overflow level."""
    layout = ref(f"{i}-{c.layout.entity_id}")
    return replace(c, layout=layout, levels=tuple(replace(v, geometry=layout) for v in c.levels))


SITES = tuple(
    Site(
        replace(
            STUDY,
            inventory=INVENTORY,
            ref=ref(f"site-{i}"),
            crossing=c,
            flows=(replace(FLOW, crossing=c.key, source=ref(f"flow-{i}")),),
        ),
        tuple(local(g, i) for g in CHOICES),
    )
    for i, c in enumerate(INVENTORY.occurrences)
)


def run(sites: tuple[Site, ...] = SITES, budget: int = 20, approved: tuple[Site, ...] | None = None) -> CorridorSearch:
    """Evaluate the full independently registered pair of streams."""
    return search_corridor(
        sites,
        inventory=INVENTORY,
        ref=ref("corridor"),
        independence=Independence(ref("independent"), ref("corridor"), sites if approved is None else approved),
        max_trials=budget,
    )


def test_direct_product() -> None:
    """Check all prices, volumes, eligibility and both frontier points."""
    result = run()
    assert result.complete
    expected: set[RevisionRef] = set()
    for t, (q, a, b) in zip(result.trials, product(range(3, 8), (100, 150), (100, 150)), strict=True):
        fill = 100 * (q + q * q / 8)
        length = 4 + q
        cost = 1000 + (a + b) * length + fill
        assert len(t.cost.plan.charges) == 5
        assert tuple((v.low, v.high) for v in t.evidence.values) == ((cost, cost), (100 * length, 100 * length))
        eligible = q >= 5 or (q == 4 and a == b == 150)
        assert t.evidence.status(result.scope) is (RuleStatus.PASS if eligible else RuleStatus.FAIL)
        if (q, a, b) in ((4, 150, 150), (5, 100, 100)):
            expected.add(t.evidence.candidate)
    assert set(result.frontier) == expected


def test_lock_and_missing() -> None:
    """A locked stretch governs every crossing on a single affine road."""
    limits = replace(STUDY.limits, locks=tuple(LevelLock(x, Approach.FROM_HIGHER_S, 11, 0) for x in (20, 40)))
    locked = run(tuple(replace(s, study=replace(s.study, limits=limits)) for s in SITES))
    assert len(locked.frontier) == 1
    assert next(t for t in locked.trials if t.evidence.candidate in locked.frontier).evidence.values[0].low == 4000
    first, second = SITES
    incomplete = run((first, replace(second, study=replace(second.study, flows=()))))
    assert not incomplete.complete
    assert not incomplete.frontier
    blocked = run(
        (
            first,
            replace(
                second,
                study=replace(
                    second.study,
                    flows=(replace(second.study.flows[0], discharge_m3_s=1.5, source=ref("new")),),
                ),
            ),
        )
    )
    assert len(blocked.frontier) == 1


def test_invalid_joins() -> None:
    """Never omit a crossing, mix profiles or truncate a Cartesian search."""
    a, b = SITES
    with pytest.raises(ValueError, match="entire"):
        run((a,))
    with pytest.raises(ValueError, match="Inconsistent"):
        run((a, replace(b, choices=b.choices[::-1])))
    with pytest.raises(ValueError, match="budget"):
        run(budget=19)
    with pytest.raises(ValueError, match="unique"):
        run((a, replace(b, choices=a.choices)))
    with pytest.raises(ValueError, match="exactly one"):
        search_crossings(a.study, a.choices)

    with pytest.raises(ValueError, match="Stale"):
        run((a, replace(b, study=replace(b.study, ref=ref("changed")))), approved=SITES)
    with pytest.raises(ValueError, match="stock"):
        run((a, replace(b, study=replace(b.study, items=(replace(b.study.items[0], count=3),)))))
    with pytest.raises(ValueError, match="rule"):
        run(
            (
                a,
                replace(
                    b,
                    study=replace(b.study, crown_rules=tuple((i, replace(r, limit=1)) for i, r in b.study.crown_rules)),
                ),
            )
        )

    with pytest.raises(ValueError, match="Stale"):
        run(tuple(replace(site, choices=site.choices[1:]) for site in SITES), approved=SITES)
    with pytest.raises(ValueError, match="Stale"):
        run((a, replace(b, study=replace(b.study, flows=()))), approved=SITES)
