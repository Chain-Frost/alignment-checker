"""Exact synthetic controls for declarative applicability."""

from dataclasses import replace
from math import inf, nextafter
from typing import Literal, cast

import pytest

from alignment_checker.conditions import Condition, Context

LOWER = Context(
    chainage_m=10,
    geology="gravel",
    zone="Z1",
    design_speed_kmh=60,
    side="left",
    earthwork="cut",
    height_m=2,
    authority="A",
)
SELECTOR = Condition(
    min_chainage_m=10,
    max_chainage_m=20,
    geology="gravel",
    zone="Z1",
    min_design_speed_kmh=60,
    max_design_speed_kmh=80,
    side="left",
    earthwork="cut",
    min_height_m=2,
    max_height_m=5,
    authority="A",
)


def test_interval_boundaries() -> None:
    """Include lower bounds exactly and exclude upper bounds exactly."""
    assert SELECTOR.matches(LOWER)
    assert SELECTOR.matches(
        replace(
            LOWER, chainage_m=nextafter(20, -inf), design_speed_kmh=nextafter(80, -inf), height_m=nextafter(5, -inf)
        )
    )
    for context in (
        replace(LOWER, chainage_m=nextafter(10, -inf)),
        replace(LOWER, design_speed_kmh=nextafter(60, -inf)),
        replace(LOWER, height_m=nextafter(2, -inf)),
        replace(LOWER, chainage_m=20),
        replace(LOWER, design_speed_kmh=80),
        replace(LOWER, height_m=5),
    ):
        assert not SELECTOR.matches(context)


def test_open_ended_intervals() -> None:
    """Use either supplied bound independently, including at the origin."""
    assert Condition().matches(Context())
    assert Condition(min_chainage_m=0).matches(Context(chainage_m=0))
    assert Condition(max_height_m=5).matches(Context(height_m=0))
    assert not Condition(max_height_m=5).matches(Context(height_m=5))


def test_categories() -> None:
    """Require each selected identifier to match exactly."""
    for context in (
        replace(LOWER, geology="Gravel"),
        replace(LOWER, zone="Z2"),
        replace(LOWER, side="right"),
        replace(LOWER, earthwork="fill"),
        replace(LOWER, authority="a"),
    ):
        assert not SELECTOR.matches(context)


def test_missing_context() -> None:
    """Raise for missing required evidence unless another selector excludes the case."""
    with pytest.raises(ValueError, match="authority"):
        SELECTOR.matches(replace(LOWER, authority=None))
    with pytest.raises(ValueError, match="zone, chainage_m"):
        SELECTOR.matches(replace(LOWER, zone=None, chainage_m=None))
    assert not SELECTOR.matches(replace(LOWER, geology=None, authority="B"))
    assert not SELECTOR.matches(replace(LOWER, geology=None, chainage_m=20))
    assert not SELECTOR.matches(replace(LOWER, chainage_m=None, height_m=5))
    assert not SELECTOR.matches(replace(LOWER, chainage_m=None, zone="Z2"))


def test_invalid_selectors() -> None:
    """Reject nonfinite, negative, empty, reversed and malformed selections."""
    for value in (inf, -inf, float("nan"), -1):
        with pytest.raises(ValueError, match="chainage_m"):
            Context(chainage_m=value)
        with pytest.raises(ValueError, match="max_height_m"):
            Condition(max_height_m=value)
    with pytest.raises(TypeError, match="design_speed_kmh"):
        Context(design_speed_kmh=True)
    with pytest.raises(ValueError, match="min_height_m"):
        Condition(min_height_m=2, max_height_m=2)
    with pytest.raises(ValueError, match="min_design_speed_kmh"):
        Condition(min_design_speed_kmh=80, max_design_speed_kmh=60)
    with pytest.raises(ValueError, match="trimmed"):
        Context(zone=" Z1")
    with pytest.raises(ValueError, match="nonempty"):
        Condition(authority="")
    with pytest.raises(ValueError, match="side"):
        Context(side=cast('Literal["left", "right"]', "centre"))
    with pytest.raises(ValueError, match="earthwork"):
        Condition(earthwork=cast('Literal["cut", "fill"]', "mixed"))
