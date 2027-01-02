"""Exercise the portable boundary without an engine or native adapter."""

from dataclasses import replace
from typing import cast

import pytest

from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.stationing import StationBranch, StationMap

LINE = RevisionRef("P", "road", "1")
FRAME = RevisionRef("P", "local", "2")
CONTEXT = SpatialContext(FRAME, "synthetic EN", "local Z", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(LINE, FRAME, 100)
PROJECT = ProjectSnapshot(RevisionRef("P", "snapshot", "1"), (CONTEXT,), (DOMAIN,))
MAP = StationMap(LINE, FRAME, (StationBranch("A", 0, 50, 0), StationBranch("B", 50, 100, 40)))
QUERY = SampleQuery(
    MAP.location(45), RevisionRef("P", "levels", "1"), ReferenceKind.SUBGRADE, "axis", "local Z", Approach.FROM_LOWER_S
)


def _fixture(query: SampleQuery) -> AlignmentSample:
    """Supply known observations from the synthetic branch-collision example."""
    s = query.location.s_m
    z = {0.0: 10.0, 45.0: 10.9, 55.0: 11.1, 100.0: 12.0}[s]
    return AlignmentSample(query, "plan", "profile", s, 0, z, 0, 0, 0.02)


def test_one_label_two_samples() -> None:
    """Use the branch-qualified position all the way through sampling."""
    PROJECT.validate_station_map(MAP)
    samples = [PROJECT.sample(_fixture, replace(QUERY, location=match.location)) for match in MAP.inverse(45)]
    assert [(point.east_m, point.elevation_m) for point in samples] == [(45, 10.9), (55, 11.1)]


@pytest.mark.parametrize("length", [99, 101])
def test_station_map_length(length: int) -> None:
    """Neither incomplete nor overlong branch coverage may attach."""
    with pytest.raises(ValueError, match="length"):
        PROJECT.validate_station_map(replace(MAP, branches=(StationBranch("A", 0, length, 0),)))


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        (replace(QUERY, location=MAP.location(0)), "approach"),
        (replace(QUERY, location=MAP.location(100), approach=Approach.FROM_HIGHER_S), "approach"),
        (replace(QUERY, vertical_datum="other"), "datum"),
        (replace(QUERY, location=replace(QUERY.location, spatial_context=replace(FRAME, revision_id="3"))), "revision"),
    ],
)
def test_invalid_query_never_dispatched(query: SampleQuery, reason: str) -> None:
    """Reject a request before entering the provider."""

    def forbidden(_: SampleQuery) -> AlignmentSample:
        pytest.fail("Dispatched an invalid request")

    with pytest.raises(ValueError, match=reason):
        PROJECT.sample(forbidden, query)


def test_valid_endpoint_limits() -> None:
    """Permit limits taken from the interior of the alignment."""
    start = replace(QUERY, location=MAP.location(0), approach=Approach.FROM_HIGHER_S)
    assert PROJECT.sample(_fixture, start).elevation_m == 10
    assert PROJECT.sample(_fixture, replace(QUERY, location=MAP.location(100))).elevation_m == 12


def test_malformed_inputs() -> None:
    """Reject dynamically supplied objects before inspecting fields."""
    with pytest.raises(TypeError):
        PROJECT.validate_station_map(cast("StationMap", None))
    with pytest.raises(TypeError):
        PROJECT.sample(_fixture, cast("SampleQuery", None))
