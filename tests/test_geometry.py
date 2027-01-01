"""Check sample binding independently of any future geometry kernel."""

from dataclasses import replace
from math import inf, nan
from typing import cast

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery, sample_at

LINE = RevisionRef("P", "alignment", "1")
FRAME = RevisionRef("P", "engineering", "1")
LOCATION = EngineeringLocation(LINE, FRAME, 40)
MODEL = RevisionRef("P", "levels", "1")
QUERY = SampleQuery(LOCATION, MODEL, ReferenceKind.FINISHED_SURFACE, "centre", "local", Approach.FROM_LOWER_S)
POINT = AlignmentSample(QUERY, "tangent", "grade", 40, 0, 10.8, 0, 0, 0.02)


def test_sample_binding() -> None:
    """Accept an equivalent query and preserve the provider's record."""
    assert sample_at(lambda _: POINT, replace(QUERY)) is POINT


@pytest.mark.parametrize(
    "query",
    [
        replace(QUERY, location=replace(LOCATION, s_m=41)),
        replace(QUERY, location=replace(LOCATION, alignment=replace(LINE, revision_id="2"))),
        replace(QUERY, location=replace(LOCATION, spatial_context=replace(FRAME, revision_id="2"))),
        replace(QUERY, approach=Approach.FROM_HIGHER_S),
        replace(QUERY, kind=ReferenceKind.SUBGRADE),
        replace(QUERY, level_model=replace(MODEL, revision_id="2")),
        replace(QUERY, component_id="shoulder"),
        replace(QUERY, vertical_datum="other"),
    ],
)
def test_wrong_response(query: SampleQuery) -> None:
    """Reject stale or mismatched results even when coordinates coincide."""
    with pytest.raises(ValueError, match="requested query"):
        sample_at(lambda _: POINT, query)


def test_unavailable_mapping() -> None:
    """An unavailable reference cannot silently become a sampled elevation."""

    def unavailable(_: SampleQuery) -> AlignmentSample:
        raise LookupError("missing mapping")

    with pytest.raises(LookupError, match="missing mapping"):
        sample_at(unavailable, QUERY)


def test_invalid_records() -> None:
    """Dynamic callers cannot bypass project or type requirements."""
    with pytest.raises(ValueError, match="share a project"):
        replace(QUERY, level_model=replace(MODEL, project_id="Q"))
    with pytest.raises(ValueError, match="trimmed"):
        replace(POINT, profile_element_id=" ")
    with pytest.raises(TypeError):
        replace(QUERY, location=cast("EngineeringLocation", None))
    with pytest.raises(TypeError):
        replace(QUERY, kind=cast("ReferenceKind", "subgrade"))
    bad_query = cast("SampleQuery", None)
    with pytest.raises(TypeError):
        replace(POINT, query=bad_query)
    with pytest.raises(TypeError):
        sample_at(lambda _: POINT, bad_query)
    with pytest.raises(TypeError):
        sample_at(lambda _: cast("AlignmentSample", None), QUERY)
    with pytest.raises(TypeError):
        replace(POINT, grade_dz_ds=True)


@pytest.mark.parametrize("value", [inf, -inf, nan, 2**53 + 1, 10**400])
def test_invalid_ordinate(value: float) -> None:
    """Reject unavailable data and unrepresentable magnitudes."""
    with pytest.raises(ValueError, match="finite"):
        replace(POINT, elevation_m=value)
