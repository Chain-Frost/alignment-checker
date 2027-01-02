"""Exercise strict TOML decoding of synthetic project criteria."""

from datetime import date
from pathlib import Path

import pytest

from alignment_checker.conditions import Condition
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Bound, Departure, Scope, Severity, Source
from alignment_checker.criteria_io import load_criteria, loads_criteria

_HEADER = """
schema = 1
project = "trial"
id = "basis"
revision = "01"
"""
_SOURCE = (
    'source = {authority = "owner", document = "synthetic control", edition = "amended résumé", '
    'clause = "A", derivation = "test fixture", approval = "decision"}'
)
_HARD = f"""
[[rules]]
id = "grade-lower"
revision = "02"
asset = "road"
metric = "profile.grade"
unit = "m/m"
direction = "minimum"
limit = -0.0625
severity = "hard"
{_SOURCE}
"""
_SOFT = _HARD.replace("grade-lower", "preference").replace('"hard"', '"soft"') + "weight = 4\n"
_ADVISORY = (
    _HARD.replace("grade-lower", "advisory")
    .replace('"minimum"', '"maximum"')
    .replace("-0.0625", "0.0625")
    .replace('"hard"', '"soft"')
    .replace(', approval = "decision"', "")
)
_CONDITION = """
[rules.when]
geology = "rock"
zone = "Z1"
side = "left"
earthwork = "cut"
authority = "owner"
min_chainage_m = 0
max_chainage_m = 120
min_design_speed_kmh = 40
max_design_speed_kmh = 80
min_height_m = 0
max_height_m = 2.5
"""
_DEPARTURE = """
[[departures]]
id = "departure"
revision = "1"
target_id = "grade-lower"
target_revision = "02"
authority = "owner"
approval = "exception-decision"
rationale = "synthetic case"
start = 2027-01-01
end = 2027-01-02
replacement = -0.125

[departures.scope]
subject_id = "axis"
subject_revision = "03"
scenario_id = "scenario"
scenario_revision = "04"
stage = "concept"
case = "normal"
asset = "road"
"""


def test_load_criteria(tmp_path: Path) -> None:
    """Preserve rule order, signed limits, selector fields and revision links."""
    text = _HEADER + _HARD + _CONDITION + _SOFT + _ADVISORY + _DEPARTURE
    path = tmp_path / "criteria.toml"
    path.write_text(text, encoding="utf-8")
    config = load_criteria(path)
    assert config == loads_criteria(text)
    assert config.basis.ref == RevisionRef("trial", "basis", "01")
    hard, weighted, advisory = config.basis.rules
    assert (hard.ref, weighted.ref, advisory.ref) == (
        RevisionRef("trial", "grade-lower", "02"),
        RevisionRef("trial", "preference", "02"),
        RevisionRef("trial", "advisory", "02"),
    )
    assert hard.limit == -0.0625
    assert hard.direction is Bound.MINIMUM
    assert hard.severity is Severity.HARD
    assert hard.source == Source("owner", "synthetic control", "amended résumé", "A", "test fixture", "decision")
    assert weighted.severity is advisory.severity is Severity.SOFT
    assert advisory.direction is Bound.MAXIMUM
    assert advisory.limit == 0.0625
    assert advisory.source.approval is None
    assert config.weights == ((weighted.ref, 4.0),)
    assert config.conditions == (
        (
            hard.ref,
            Condition(
                geology="rock",
                zone="Z1",
                side="left",
                earthwork="cut",
                authority="owner",
                min_chainage_m=0.0,
                max_chainage_m=120.0,
                min_design_speed_kmh=40.0,
                max_design_speed_kmh=80.0,
                min_height_m=0.0,
                max_height_m=2.5,
            ),
        ),
    )
    assert config.basis.departures == (
        Departure(
            ref=RevisionRef("trial", "departure", "1"),
            target=hard.ref,
            scope=Scope(
                RevisionRef("trial", "axis", "03"), RevisionRef("trial", "scenario", "04"), "concept", "normal", "road"
            ),
            authority="owner",
            approval="exception-decision",
            rationale="synthetic case",
            start=date(2027, 1, 1),
            end=date(2027, 1, 2),
            replacement=-0.125,
            revoked=False,
        ),
    )


def test_load_revoked_departure() -> None:
    """Retain an explicitly revoked departure for auditing."""
    text = _HEADER + _HARD + _DEPARTURE.replace("[departures.scope]", "revoked = true\n\n[departures.scope]")
    assert loads_criteria(text).basis.departures[0].revoked is True


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("schema = 1", "schema = 2", "Unsupported criteria schema version"),
        ("schema = 1", "schema = true", r"criteria\.schema must be int"),
        ("schema = 1", "schema = 1.0", r"criteria\.schema must be int"),
        ('project = "trial"', 'project = "trial"\nunexpected = true', "unknown fields: unexpected"),
        ('revision = "01"', "revision = 1", r"criteria\.revision must be str"),
        ('revision = "02"', "revision = 2", r"rules\[0\]\.revision must be str"),
        ('unit = "m/m"', "", "missing fields: unit"),
        ('unit = "m/m"', 'unit = "m/m"\nunknown = 1', "unknown fields: unknown"),
        ('direction = "minimum"', 'direction = "lower"', "valid Bound"),
        ('severity = "hard"', 'severity = "advisory"', "valid Severity"),
        ('clause = "A", ', "", "missing fields: clause"),
        ('approval = "decision"', 'unrecognised = "decision"', "unknown fields: unrecognised"),
        ("limit = -0.0625", "limit = true", "must be a built-in float or int"),
        ("limit = -0.0625", 'limit = "-0.0625"', "must be a built-in float or int"),
        ("limit = -0.0625", "limit = nan", "must be finite"),
        ("limit = -0.0625", "limit = 9007199254740993", "representable without loss"),
        ('severity = "hard"', 'severity = "hard"\nweight = 1', "positive weights"),
        ("max_chainage_m = 120", "max_chainage_m = 0", "must be less than"),
        ("max_height_m = 2.5", "height = 2.5", "unknown fields: height"),
        ('side = "left"', 'side = "centre"', "side must be left or right"),
        ("start = 2027-01-01", 'start = "2027-01-01"', r"departures\[0\]\.start must be date"),
        ("end = 2027-01-02", "end = 2027-01-02T00:00:00", r"departures\[0\]\.end must be date"),
        ("end = 2027-01-02", "end = 2026-12-31", "Invalid departure window"),
        ('target_revision = "02"', 'target_revision = "01"', "Invalid departure authority, scope or target"),
        ('scenario_revision = "04"', 'scenario_revision = "04"\nproject = "other"', "unknown fields: project"),
        ("replacement = -0.125", "replacement = -0.125\nrevoked = 1", r"departures\[0\]\.revoked must be bool"),
    ],
)
def test_reject_invalid_fields(old: str, new: str, error: str) -> None:
    """Reject unknown keys, implicit coercions and invalid model values."""
    text = (_HEADER + _HARD + _CONDITION + _DEPARTURE).replace(old, new, count=1)
    with pytest.raises(ValueError, match=error):
        loads_criteria(text)


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("", "missing fields: rules"),
        ("rules = []\n", "Empty rule inventory"),
        ("rules = {}\n", "rules must be an array of tables"),
        ("rules = [1]\n", r"rules\[0\] must be a table"),
        (_HARD + _HARD, "duplicate rule"),
        (_HARD + _SOFT.replace("weight = 4", "weight = 0"), "positive weights"),
        (_HARD.replace("limit = -0.0625", "limit = -0.0625\nlimit = 1"), "Cannot overwrite a value"),
    ],
)
def test_reject_invalid_inventory(body: str, error: str) -> None:
    """Reject ambiguous or empty rule inventories."""
    with pytest.raises(ValueError, match=error):
        loads_criteria(_HEADER + body)
