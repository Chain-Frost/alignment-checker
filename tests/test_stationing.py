"""Exercise station equations and canonical location boundaries."""

from dataclasses import FrozenInstanceError
from math import inf, nan, nextafter
from typing import cast

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.stationing import (
    EquationSide,
    StationBranch,
    StationError,
    StationErrorCode,
    StationMap,
    StationMatch,
)

LINE = RevisionRef("project", "alignment", "1")
FRAME = RevisionRef("project", "frame", "1")


def test_forward_jump_and_equation_endpoints() -> None:
    """Expose ahead by default and back by explicit request."""
    stations = StationMap(LINE, FRAME, (StationBranch("first", 0, 50, 0), StationBranch("next", 50, 100, 100)))
    assert stations.length_m == 100.0
    assert stations.forward(stations.location(60)).station_m == 110.0
    assert stations.inverse_one(110).location == EngineeringLocation(LINE, FRAME, 60)
    equation = stations.location(50)
    ahead = stations.forward(equation)
    back = stations.forward(equation, back=True)
    assert (ahead.branch_id, ahead.station_m, ahead.equation_side) == ("next", 100, EquationSide.AHEAD)
    assert (back.branch_id, back.station_m, back.equation_side) == ("first", 50, EquationSide.BACK)
    assert stations.inverse(50) == (back,)
    assert stations.inverse(100) == (ahead,)
    assert stations.inverse(75) == ()
    with pytest.raises(StationError) as exc:
        stations.inverse_one(75)
    assert exc.value.code == StationErrorCode.STATION_NOT_FOUND

    start = stations.forward(stations.location(0))
    end = stations.forward(stations.location(100))
    assert (start.station_m, start.equation_side) == (0, None)
    assert (end.station_m, end.equation_side) == (150, None)
    assert stations.inverse(150) == (end,)
    with pytest.raises(StationError) as exc:
        stations.forward(stations.location(100), back=True)
    assert exc.value.code == StationErrorCode.STATION_NOT_FOUND


def test_backward_jump_requires_branch_for_single_match() -> None:
    """Preserve two physical occurrences of the same display station."""
    stations = StationMap(LINE, FRAME, (StationBranch("first", 0, 50, 0), StationBranch("next", 50, 100, 40)))
    matches = stations.inverse(45)
    assert [(match.branch_id, match.location.s_m, match.equation_side) for match in matches] == [
        ("first", 45, None),
        ("next", 55, None),
    ]
    assert stations.inverse_one(45, branch_id="next") == matches[1]
    with pytest.raises(StationError) as exc:
        stations.inverse_one(45)
    assert exc.value.code == StationErrorCode.AMBIGUOUS_STATION


def test_shared_equation_label_preserves_both_sides() -> None:
    """Report both branch occurrences even when they share a physical point."""
    stations = StationMap(LINE, FRAME, (StationBranch("first", 0, 50, 0), StationBranch("next", 50, 100, 50)))
    back, ahead = stations.inverse(50)
    assert back.location == ahead.location == stations.location(50)
    assert (back.equation_side, ahead.equation_side) == (EquationSide.BACK, EquationSide.AHEAD)
    assert stations.forward(back.location, back=True) == back
    assert stations.forward(ahead.location) == ahead


def test_negative_origin_and_exact_domain_checks() -> None:
    """Permit negative display stations and reject out-of-range canonical distances."""
    stations = StationMap(LINE, FRAME, (StationBranch("first", 0, 100, -20),))
    assert stations.inverse_one(-19.5).location.s_m == 0.5
    with pytest.raises(StationError) as exc:
        stations.location(nextafter(100.0, inf))
    assert exc.value.code == StationErrorCode.OUTSIDE_DOMAIN
    with pytest.raises(StationError) as exc:
        stations.location(-0.1)
    assert exc.value.code == StationErrorCode.OUTSIDE_DOMAIN
    with pytest.raises(StationError) as exc:
        stations.forward(EngineeringLocation(LINE, FRAME, 101))
    assert exc.value.code == StationErrorCode.OUTSIDE_DOMAIN


@pytest.mark.parametrize(
    ("line", "frame"),
    [
        (RevisionRef("project", "alignment", "2"), FRAME),
        (LINE, RevisionRef("project", "frame", "2")),
        (RevisionRef("other", "alignment", "1"), RevisionRef("other", "frame", "1")),
    ],
)
def test_forward_rejects_incompatible_context(line: RevisionRef, frame: RevisionRef) -> None:
    """Bind forward queries to the exact alignment and spatial context."""
    stations = StationMap(LINE, FRAME, (StationBranch("first", 0, 10, 0),))
    with pytest.raises(StationError) as exc:
        stations.forward(EngineeringLocation(line, frame, 2))
    assert exc.value.code == StationErrorCode.INCOMPATIBLE_CONTEXT


@pytest.mark.parametrize(
    "branches",
    [
        (),
        (StationBranch("a", 1, 10, 0),),
        (StationBranch("a", 0, 4, 0), StationBranch("b", 5, 10, 0)),
        (StationBranch("a", 0, 6, 0), StationBranch("b", 5, 10, 0)),
        (StationBranch("a", 0, 5, 0), StationBranch("a", 5, 10, 0)),
    ],
)
def test_rejects_invalid_canonical_partition(branches: tuple[StationBranch, ...]) -> None:
    """Reject empty, gapped, overlapping and duplicate-ID branches."""
    with pytest.raises(ValueError, match=r"branch|Branch"):
        StationMap(LINE, FRAME, branches)


@pytest.mark.parametrize("value", [nan, inf, -inf, 2**53 + 1])
def test_rejects_invalid_station_numbers(value: float) -> None:
    """Reject nonfinite and lossy numeric input for definitions and queries."""
    with pytest.raises(ValueError, match="finite"):
        StationBranch("a", 0, 5, value)
    with pytest.raises(ValueError, match="finite"):
        StationBranch("a", 0, value, 0)
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, 5, 0),))
    with pytest.raises(ValueError, match="finite"):
        stations.inverse(value)
    with pytest.raises(ValueError, match="finite"):
        stations.location(value)


def test_reports_rounding_into_equation_boundary() -> None:
    """Keep interior values distinct from exact equation endpoints."""
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, 50, 0), StationBranch("b", 50, 100, 1000)))
    with pytest.raises(StationError) as exc:
        stations.forward(stations.location(nextafter(50.0, inf)))
    assert exc.value.code == StationErrorCode.UNREPRESENTABLE_STATION
    assert stations.forward(stations.location(50)).equation_side == EquationSide.AHEAD

    large = StationMap(LINE, FRAME, (StationBranch("a", 0, 1e16, 0), StationBranch("b", 1e16, 1e16 + 10, 0)))
    with pytest.raises(StationError) as exc:
        large.inverse_one(0.5, branch_id="b")
    assert exc.value.code == StationErrorCode.UNREPRESENTABLE_STATION


def test_station_map_and_branch_are_immutable() -> None:
    """Treat station definitions as immutable revision inputs."""
    branch = StationBranch("a", 0, 5, 0)
    stations = StationMap(LINE, FRAME, (branch,))
    with pytest.raises(FrozenInstanceError):
        setattr(branch, "s_end_m", 10)  # noqa: B010
    with pytest.raises(FrozenInstanceError):
        setattr(stations, "branches", ())  # noqa: B010


def test_rejects_malformed_query_options() -> None:
    """Prevent truthy values and malformed branch IDs from changing a query."""
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, 5, 0),))
    with pytest.raises(TypeError, match="back must be a bool"):
        stations.forward(stations.location(0), back=cast("bool", "false"))
    with pytest.raises(TypeError, match="Identifiers must be strings"):
        stations.inverse(1, branch_id=cast("str", 1))
    with pytest.raises(ValueError, match="trimmed"):
        stations.inverse_one(1, branch_id=" ")


def test_rejects_malformed_station_match() -> None:
    """Validate direct construction without implying membership in a station map."""
    location = EngineeringLocation(LINE, FRAME, 1)
    assert type(StationMatch("a", 1, location).station_m) is float
    with pytest.raises(ValueError, match="trimmed"):
        StationMatch(" ", 1, location)
    with pytest.raises(ValueError, match="finite"):
        StationMatch("a", nan, location)
    with pytest.raises(TypeError, match="EngineeringLocation"):
        StationMatch("a", 1, cast("EngineeringLocation", None))
    with pytest.raises(TypeError, match="EquationSide"):
        StationMatch("a", 1, location, cast("EquationSide", "back"))


def test_rejects_interior_alias_from_display_station() -> None:
    """Reject an interior display station whose canonical target rounds elsewhere."""
    large = 2**53
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, large, -large), StationBranch("b", large, large + 8, 0)))
    with pytest.raises(StationError) as exc:
        stations.inverse_one(3, branch_id="b")
    assert exc.value.code == StationErrorCode.UNREPRESENTABLE_STATION
    match = stations.inverse_one(4, branch_id="b")
    assert match.location.s_m == large + 4
    assert stations.forward(match.location) == match


def test_rejects_interior_alias_from_canonical_location() -> None:
    """Reject an interior canonical distance whose display label rounds elsewhere."""
    large = 2**53
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, 8, large),))
    with pytest.raises(StationError) as exc:
        stations.forward(stations.location(3))
    assert exc.value.code == StationErrorCode.UNREPRESENTABLE_STATION
    match = stations.forward(stations.location(4))
    assert match.station_m == large + 4
    assert stations.inverse_one(match.station_m) == match


@pytest.mark.parametrize(("location_m", "station_m"), [(0.1, 100.1), (0.3, 100.3), (2.45, 102.45)])
def test_ordinary_decimal_stations_round_trip(location_m: float, station_m: float) -> None:
    """Preserve authored decimal locations and labels despite unequal float spacing."""
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, 10, 100),))
    location = stations.location(location_m)
    match = stations.forward(location)
    assert match.station_m == station_m
    assert stations.inverse_one(station_m).location == location
    assert stations.forward(stations.location(10)).station_m == 110.0


def test_roundoff_neighbour_cannot_alias_an_authored_decimal() -> None:
    """Fail an unrepresentable coordinate even if its neighbour round trips."""
    stations = StationMap(LINE, FRAME, (StationBranch("a", 0, 10, 100),))
    with pytest.raises(StationError) as exc:
        stations.forward(stations.location(0.1 + 0.2))
    assert exc.value.code == StationErrorCode.UNREPRESENTABLE_STATION
    assert stations.inverse_one(100.3).location.s_m == 0.3


def test_decimal_equation_end_uses_the_interior_translation_policy() -> None:
    """Keep the authored decimal back label distinct from nearby floats."""
    branch = StationBranch("a", 0, 0.2, 0.1)
    stations = StationMap(LINE, FRAME, (branch, StationBranch("b", 0.2, 0.5, 0.5)))
    assert branch.station_end_m == 0.3
    back = stations.forward(stations.location(0.2), back=True)
    assert back.station_m == 0.3
    assert stations.inverse_one(0.3, branch_id="a") == back
    assert stations.inverse(nextafter(0.3, inf), branch_id="a") == ()


def test_rejects_unrepresentable_branch_end() -> None:
    """Do not construct an equation label that aliases another endpoint."""
    with pytest.raises(ValueError, match="Display interval end must be representable"):
        StationBranch("a", 0, 3, 2**53)


@pytest.mark.parametrize(
    ("origin", "s_m", "display"),
    [(0.1, 0.3, 0.4), (0.01, 0.05, 0.06), (-0.1, 0.4, 0.3), (0.1, 0.2, 0.3)],
)
def test_decimal_translation_is_direction_independent(origin: float, s_m: float, display: float) -> None:
    """Equal binary spacing does not imply decimal addition is reversible."""
    stations = StationMap(LINE, FRAME, (StationBranch("A", 0, 1, origin),))
    location = stations.location(s_m)
    forward = stations.forward(location)
    assert forward.station_m == display
    assert stations.inverse_one(display) == forward
