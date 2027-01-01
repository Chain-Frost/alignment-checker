"""Independent structural controls for ADR 0013."""

from dataclasses import FrozenInstanceError, replace
from math import inf, nan
from typing import cast

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus

LINE = RevisionRef("P", "road", "1")
FRAME = RevisionRef("P", "local", "2")


@pytest.mark.parametrize("bad", ["", " ", " a", "a\n"])
def test_reject_invalid_identity(bad: str) -> None:
    """Never silently normalise project, entity or revision keys."""
    with pytest.raises(ValueError, match="trimmed"):
        RevisionRef(bad, "road", "1")
    with pytest.raises(ValueError, match="trimmed"):
        replace(LINE, entity_id=bad)
    with pytest.raises(ValueError, match="trimmed"):
        replace(LINE, revision_id=bad)


def test_untyped_input() -> None:
    """Reject malformed dynamically supplied records."""
    with pytest.raises(TypeError):
        replace(FRAME, project_id=cast("str", 1))
    with pytest.raises(TypeError):
        EngineeringLocation(cast("RevisionRef", "road"), FRAME, 0)
    with pytest.raises(TypeError):
        EngineeringLocation(LINE, cast("RevisionRef", None), 0)


def test_project_boundary() -> None:
    """Identical local identifiers in a different project do not resolve."""
    with pytest.raises(ValueError, match="same project"):
        EngineeringLocation(LINE, replace(FRAME, project_id="Q"), 60)


def test_canonical_location() -> None:
    """Preserve distance and both identities independently of display labels."""
    point = EngineeringLocation(LINE, FRAME, 60)
    assert point.s_m == 60.0
    assert type(point.s_m) is float
    assert point != replace(point, spatial_context=replace(FRAME, revision_id="3"))
    assert point != replace(point, alignment=replace(LINE, revision_id="2"))
    assert point != replace(point, s_m=110)
    assert EngineeringLocation(LINE, FRAME, 0).s_m == 0
    with pytest.raises(FrozenInstanceError):
        point.s_m = 110  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.parametrize("value", [-1, inf, -inf, nan, 2**53 + 1, 10**400])
def test_invalid_distance(value: float) -> None:
    """Reject non-finite distances, negative distances and lossy conversion."""
    with pytest.raises(ValueError, match="s_m"):
        EngineeringLocation(LINE, FRAME, value)


@pytest.mark.parametrize("value", [True, False, "60", None, 1j])
def test_wrong_distance_type(value: object) -> None:
    """Do not coerce truth values or parse presentation strings."""
    with pytest.raises(TypeError):
        EngineeringLocation(LINE, FRAME, cast("float", value))


def test_rule_vocabulary() -> None:
    """Keep missing evidence distinct from success and solver exit."""
    assert {member.value for member in RuleStatus} == {"pass", "fail", "unverified", "not_applicable"}
    for member in RuleStatus:
        assert RuleStatus(member.value) is member
    with pytest.raises(ValueError, match="optimal"):
        RuleStatus("optimal")
