"""Restore engineering inputs through canonical JSON in a fresh object graph."""

from dataclasses import replace
from hashlib import sha256

import pytest
from corridor_control import model_for, ref, round_trip, section_at

from alignment_checker.geometry import Approach
from alignment_checker.scenario import ReachScenario, encode_scenario, replay_scenario
from alignment_checker.vertical import ParabolicCurve

ENGINE = "b" * 40


def example(curved: bool = False) -> ReachScenario:
    """Return the editable case, optionally with a parabolic profile."""
    record = round_trip()
    if curved:
        g = record.geometry
        profile = replace(g.profile, elements=(ParabolicCurve("crest", 0, 100, 11, 0.02, -0.02),))
        record = replace(record, geometry=replace(g, profile=profile))
    inputs = tuple(
        section_at(record, s, a)
        for s, a in ((0, Approach.FROM_HIGHER_S), (50, Approach.FROM_HIGHER_S), (100, Approach.FROM_LOWER_S))
    )
    return ReachScenario(ref("case"), ENGINE, record, model_for(), inputs, ref("owner"), ref("envelope"), 4, 1e-12)


@pytest.mark.parametrize("curved", [True, False])
def test_rebuild(curved: bool) -> None:
    """The crest reaches 11.5 m. End-area sampling gives 825 m³ for this mesh."""
    source = example(curved)
    data = encode_scenario(source)
    case, result = replay_scenario(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
    assert case == source
    assert case.record is not source.record
    assert encode_scenario(case) == data
    assert len(case.record.stations.inverse(45)) == 2
    assert result.quantities is not None
    assert result.quantities.fill_m3 == (825 if curved else 600)
    assert len(result.evaluations) == 3


def test_stale() -> None:
    """A valid manifest digest cannot make stale terrain samples current."""
    stale = replace(example(True), inputs=example().inputs)
    data = encode_scenario(stale)
    with pytest.raises(ValueError, match="sample"):
        replay_scenario(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)


def test_conflicts() -> None:
    """Reject altered input, engine drift and wrong shapes even if rehashed."""
    data = encode_scenario(example())
    pin = sha256(data).hexdigest()
    with pytest.raises(ValueError, match="digest"):
        replay_scenario(data + b" ", expected_sha256=pin, engine=ENGINE)
    with pytest.raises(ValueError, match="engine"):
        replay_scenario(data, expected_sha256=pin, engine="c" * 40)
    for bad in (
        data + b" ",
        data.replace(b'"max_candidates":4', b'"max_candidates":true'),
        data.replace(b'"GradeLine"', b'"Unknown"'),
        data.replace(b'"case":', b'"extra":1,"case":', 1),
        data.replace(b'"max_candidates":4', b'"max_candidates":2,"max_candidates":4'),
        data.replace(b'"area_tolerance_m2":1e-12', b'"area_tolerance_m2":NaN'),
    ):
        assert bad != data
        with pytest.raises(ValueError, match=r"scenario|finite"):
            replay_scenario(bad, expected_sha256=sha256(bad).hexdigest(), engine=ENGINE)


def test_missing_terrain() -> None:
    """An archived survey gap must not become a zero quantity."""
    source = example()
    start, middle, end = source.inputs
    case = replace(source, inputs=(start, replace(middle, terrain=replace(middle.terrain, runs=())), end))
    data = encode_scenario(case)
    _, result = replay_scenario(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
    assert result.quantities is None


@pytest.mark.parametrize("field", ["owner", "envelope"])
def test_foreign_work(field: str) -> None:
    """Unresolved sections cannot bypass ownership validation during replay."""
    source = example()
    start, middle, end = source.inputs
    case = replace(source, inputs=(start, replace(middle, terrain=replace(middle.terrain, runs=())), end))
    data = encode_scenario(case)
    needle = f'"entity_id":"{field}","project_id":"synthetic"'.encode()
    assert data.count(needle) == 1
    data = data.replace(needle, needle.replace(b"synthetic", b"foreign"))
    with pytest.raises(ValueError, match="scenario project"):
        replay_scenario(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
