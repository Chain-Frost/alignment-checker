"""Reconcile bridge and wall ownership with analytic partition controls."""

from dataclasses import replace

import pytest
from corridor_control import FRAME, ROAD, STAGE, model_for, ref, round_trip, section_at

from alignment_checker.contracts import EngineeringLocation
from alignment_checker.corridor import assess_reach
from alignment_checker.earthworks import EarthworksReach, QuantityKey, Volume
from alignment_checker.formation import HeightCondition, StationSpan
from alignment_checker.geometry import Approach
from alignment_checker.structures import ConstructionEvent, StructuralVolume, StructureKind, account_replacements

FILL = QuantityKey(ref("fill"), ref("compacted"), HeightCondition.FILL, False)
LAYER = QuantityKey(ref("base"), ref("placed"), HeightCondition.FILL, True)

BRIDGE = ConstructionEvent(
    ref("bridge-event"),
    ref("bridge"),
    StructureKind.BRIDGE,
    EngineeringLocation(ROAD, FRAME.ref, 4),
    StationSpan(4, 8, False),
    STAGE,
    ref("case"),
    (FILL,),
    (StructuralVolume(ref("abutments-survey"), ref("abutments"), ref("concrete"), 6),),
)
WALL = ConstructionEvent(
    ref("wall-event"),
    ref("wall"),
    StructureKind.RETAINING_WALL,
    EngineeringLocation(ROAD, FRAME.ref, 6),
    StationSpan(6, 8, False),
    STAGE,
    ref("case"),
    (LAYER,),
    (StructuralVolume(ref("wall-survey"), ref("wall-stem"), ref("concrete"), 3),),
)


@pytest.fixture
def reaches() -> tuple[EarthworksReach, ...]:
    """Integrate a 10 m² prism with endpoints at every construction event."""
    record = round_trip()
    model = model_for()
    model = replace(model, treatments=(replace(model.treatments[0], width_m=4),))
    result: list[EarthworksReach] = []
    for start, end in ((0, 4), (4, 6), (6, 8), (8, 10)):
        outcome = assess_reach(
            record.geometry,
            model,
            (
                section_at(record, start, Approach.FROM_HIGHER_S),
                section_at(record, end, Approach.FROM_LOWER_S),
            ),
            zones=(),
            owner=ref("embankment"),
            envelope=ref(f"reach-{start}"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        assert outcome.quantities is not None
        result.append(outcome.quantities)
    return tuple(result)


def _volumes(values: tuple[Volume, ...]) -> dict[QuantityKey, float]:
    return {volume.key: volume.volume_m3 for volume in values}


def test_bridge_prism_and_independent_abutments(reaches: tuple[EarthworksReach, ...]) -> None:
    """Replace 40 m³ only, retaining 60 m³ plus the unrelated placed layer."""
    ledger = account_replacements(reaches, (BRIDGE,), start_m=0, end_m=10)
    baseline, retained, displaced = map(_volumes, (ledger.baseline, ledger.retained, ledger.displaced))
    assert baseline[FILL] == pytest.approx(100, rel=0, abs=1e-9)
    assert retained[FILL] == pytest.approx(60, rel=0, abs=1e-9)
    assert displaced[FILL] == pytest.approx(40, rel=0, abs=1e-9)
    assert retained[LAYER] == baseline[LAYER] == pytest.approx(20, rel=0, abs=1e-9)
    assert LAYER not in displaced
    assert ledger.events == (BRIDGE,)
    assert ledger.events[0].structural_volumes[0].volume_m3 == 6
    assert [tuple(row.event for row in reach.displaced) for reach in ledger.reaches] == [
        (),
        (BRIDGE.ref,),
        (BRIDGE.ref,),
        (),
    ]


def test_auxiliary_wall_owns_only_its_colocated_item(reaches: tuple[EarthworksReach, ...]) -> None:
    """Allow disjoint item scopes on one reach without mixing structural quantities."""
    ledger = account_replacements(reaches, (WALL, BRIDGE), start_m=0, end_m=10)
    reversed_input = account_replacements(reaches, (BRIDGE, WALL), start_m=0, end_m=10)
    assert ledger == reversed_input
    assert _volumes(ledger.retained) == pytest.approx({FILL: 60, LAYER: 16}, rel=0, abs=1e-9)
    assert _volumes(ledger.displaced) == pytest.approx({FILL: 40, LAYER: 4}, rel=0, abs=1e-9)
    assert {row.volume.key: row.event for row in ledger.reaches[2].displaced} == {
        FILL: BRIDGE.ref,
        LAYER: WALL.ref,
    }
    assert [(event.owner, event.structural_volumes[0].volume_m3) for event in ledger.events] == [
        (BRIDGE.owner, 6),
        (WALL.owner, 3),
    ]


def test_exact_boundaries_gaps_and_coverage(reaches: tuple[EarthworksReach, ...]) -> None:
    """Refuse to prorate a reach or silently fill missing item evidence."""
    for invalid, reason in (
        (replace(BRIDGE, span=StationSpan(4, 7, False)), "event boundary"),
        (replace(BRIDGE, span=StationSpan(4, 8, True)), "terminal station"),
        (replace(BRIDGE, stage=ref("wrong-stage")), "baseline context"),
        (replace(BRIDGE, displaced_keys=(replace(FILL, item=ref("missing")),)), "Incomplete displaced item"),
    ):
        with pytest.raises(ValueError, match=reason):
            account_replacements(reaches, (invalid,), start_m=0, end_m=10)
    with pytest.raises(ValueError, match="Station gap"):
        account_replacements((reaches[0], *reaches[2:]), (BRIDGE,), start_m=0, end_m=10)
    with pytest.raises(ValueError, match="ownership overlap"):
        account_replacements((reaches[0], *reaches), (), start_m=0, end_m=10)
    terminal = replace(BRIDGE, span=StationSpan(4, 10, True))
    ledger = account_replacements(reaches, (terminal,), start_m=0, end_m=10)
    assert _volumes(ledger.displaced)[FILL] == pytest.approx(60, rel=0, abs=1e-9)


def test_duplicate_contributions_fail_closed(reaches: tuple[EarthworksReach, ...]) -> None:
    """Reject competing replacement keys, duplicate bridge or repeated measurements."""
    for invalid, reason in (
        (BRIDGE, "Duplicate construction event"),
        (replace(WALL, displaced_keys=(FILL,)), "Overlapping displaced item"),
        (replace(WALL, kind=StructureKind.BRIDGE), "Overlapping primary bridge"),
        (replace(WALL, structural_volumes=BRIDGE.structural_volumes), "Duplicate structural measurement"),
        (
            replace(
                WALL, structural_volumes=(replace(WALL.structural_volumes[0], item=BRIDGE.structural_volumes[0].item),)
            ),
            "Overlapping structural item",
        ),
        (
            replace(WALL, structural_volumes=(replace(WALL.structural_volumes[0], item=LAYER.item),)),
            "Overlapping structural item",
        ),
    ):
        with pytest.raises(ValueError, match=reason):
            account_replacements(reaches, (BRIDGE, invalid), start_m=0, end_m=10)
    duplicate = replace(reaches[0], volumes=(*reaches[0].volumes, reaches[0].volumes[0]))
    with pytest.raises(ValueError, match="Duplicate baseline"):
        account_replacements((duplicate, *reaches[1:]), (), start_m=0, end_m=10)
