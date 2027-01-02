"""End-to-end controls for the editable project inventory."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from alignment_checker.conditions import Condition, Context
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Observation, Scope
from alignment_checker.criteria_io import load_criteria, loads_criteria

EXAMPLE = Path(__file__).parents[1] / "examples" / "criteria.toml"
CONFIG = load_criteria(EXAMPLE)
DAY = date(2027, 1, 1)


def ref(name: str) -> RevisionRef:
    """Use the synthetic project's identifiers."""
    return RevisionRef("example-road", name, "1")


SCOPE = Scope(ref("axis"), ref("demo"), "concept", "normal", "road")
LOCAL = Context(100, "soil", "floodplain", 80, "left", "fill", 6, "client")


def test_approach_and_batter() -> None:
    """Simultaneous rules intersect. Only local rules change at each boundary."""
    for context, grade, batter in (
        (LOCAL, 0.05, 4),
        (replace(LOCAL, chainage_m=200), 0.08, 4),
        (replace(LOCAL, design_speed_kmh=79), 0.08, 4),
        (replace(LOCAL, authority="other"), 0.08, 4),
        (replace(LOCAL, side="right"), 0.05, 2),
        (replace(LOCAL, height_m=5), 0.05, 2),
        (replace(LOCAL, geology="rock"), 0.05, 2),
        (replace(LOCAL, zone="upland"), 0.05, 2),
    ):
        register = CONFIG.resolve(SCOPE, DAY, context)
        assert register.extrema_bounds("profile.grade", "m/m") == (-0.06, grade)
        assert register.extrema_bounds("batter.fill", "H:V") == (batter, None)
    cut = CONFIG.resolve(SCOPE, DAY, replace(LOCAL, earthwork="cut", height_m=None))
    assert cut.extrema_bounds("batter.cut", "H:V") == (1.5, None)


def test_actuals() -> None:
    """Test exact boundary acceptance, ranking and an independently measured failure."""
    register = CONFIG.resolve(SCOPE, DAY, LOCAL)
    observations = (
        Observation(ref("grade"), SCOPE, "profile.grade.minimum", "m/m", 0, 0),
        Observation(ref("grade"), SCOPE, "profile.grade.maximum", "m/m", 0.05, 0.05),
        Observation(ref("section"), SCOPE, "batter.fill.minimum", "H:V", 4, 4),
    )
    result = register.assess(observations)
    assert result.eligible
    assert result.penalty == (0.05 - 0.04) * 100
    assert not register.assess((*observations[:2], replace(observations[2], low=3, high=3))).eligible


def test_unresolved_and_gaps() -> None:
    """Prevent a missing selector or required metric from silently falling back."""
    with pytest.raises(ValueError, match=r"high-fill.*geology"):
        CONFIG.resolve(SCOPE, DAY, replace(LOCAL, geology=None))
    with pytest.raises(ValueError, match="Missing required hard metric"):
        CONFIG.resolve(SCOPE, DAY, LOCAL, required_metrics=("batter.cut.minimum",))
    with pytest.raises(ValueError, match="Missing applicable hard"):
        CONFIG.resolve(replace(SCOPE, asset="rail"), DAY, Context())
    with pytest.raises(ValueError, match="Conflicting extrema"):
        loads_criteria(EXAMPLE.read_text().replace("limit = 0.05", "limit = -0.07")).resolve(SCOPE, DAY, LOCAL)


def test_inactive_bindings() -> None:
    """Reject configuration defects even outside the selected domain."""
    with pytest.raises(ValueError, match="duplicate"):
        replace(CONFIG, conditions=CONFIG.conditions * 2)
    with pytest.raises(ValueError, match="Unknown"):
        replace(CONFIG, conditions=((ref("obsolete"), Condition()),))
    with pytest.raises(ValueError, match="soft"):
        replace(CONFIG, weights=((ref("high-fill"), 1),))


def test_local_departure() -> None:
    """A departure replaces only its named active rule in the approved case."""
    config = loads_criteria(
        EXAMPLE.read_text()
        + """
[[departures]]
id = "exception"
revision = "1"
target_id = "approach"
target_revision = "1"
authority = "client"
approval = "fixture"
rationale = "control"
start = 2027-01-01
end = 2027-01-01
replacement = 0.07
[departures.scope]
subject_id = "axis"
subject_revision = "1"
scenario_id = "demo"
scenario_revision = "1"
stage = "concept"
case = "normal"
asset = "road"
"""
    )
    for scope, context, limit in (
        (SCOPE, LOCAL, 0.07),
        (replace(SCOPE, case="other"), LOCAL, 0.05),
        (SCOPE, replace(LOCAL, chainage_m=201), 0.08),
    ):
        assert config.resolve(scope, DAY, context).extrema_bounds("profile.grade", "m/m") == (-0.06, limit)
