"""Structural controls for pinned engineering location resolution."""

from dataclasses import FrozenInstanceError, replace
from math import inf, nan, nextafter

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext

FRAME = SpatialContext(
    RevisionRef("P", "local", "2"), "local-horizontal", "local-vertical", "m", "m", DistanceBasis.GROUND
)
OTHER_FRAME = replace(FRAME, ref=RevisionRef("P", "other", "1"))
DOMAIN = AlignmentDomain(RevisionRef("P", "road", "1"), FRAME.ref, 100)
SNAPSHOT_REF = RevisionRef("P", "project-snapshot", "1")
SNAPSHOT = ProjectSnapshot(SNAPSHOT_REF, (FRAME, OTHER_FRAME), (DOMAIN,))


@pytest.mark.parametrize("s_m", [0, 60, 100])
def test_resolves_exact_frame_and_includes_both_bounds(s_m: float) -> None:
    """Use canonical engineering distance and retain both pinned identities."""
    location = EngineeringLocation(DOMAIN.ref, FRAME.ref, s_m)
    domain, frame = SNAPSHOT.resolve(location)
    assert domain is DOMAIN
    assert frame is FRAME


def test_rejects_other_project() -> None:
    """Matching local IDs in a different project cannot resolve."""
    location = EngineeringLocation(replace(DOMAIN.ref, project_id="Q"), replace(FRAME.ref, project_id="Q"), 60)
    with pytest.raises(ValueError, match="different project"):
        SNAPSHOT.resolve(location)


def test_rejects_missing_revisions_and_unassigned_frame() -> None:
    """Resolve exact revisions and enforce the alignment's frame assignment."""
    with pytest.raises(ValueError, match="Alignment revision"):
        SNAPSHOT.resolve(EngineeringLocation(replace(DOMAIN.ref, revision_id="0"), FRAME.ref, 60))
    with pytest.raises(ValueError, match="Spatial context revision"):
        SNAPSHOT.resolve(EngineeringLocation(DOMAIN.ref, replace(FRAME.ref, revision_id="1"), 60))
    with pytest.raises(ValueError, match="not assigned"):
        SNAPSHOT.resolve(EngineeringLocation(DOMAIN.ref, OTHER_FRAME.ref, 60))


def test_rejects_outside_domain() -> None:
    """A representable point just past the terminal endpoint still fails."""
    with pytest.raises(ValueError, match="outside"):
        SNAPSHOT.resolve(EngineeringLocation(DOMAIN.ref, FRAME.ref, nextafter(100, inf)))


@pytest.mark.parametrize("value", [0, -1, nan, inf, 2**53 + 1])
def test_rejects_invalid_alignment_length(value: float) -> None:
    """Require a positive finite length in exact canonical metres."""
    with pytest.raises(ValueError, match="length_m"):
        replace(DOMAIN, length_m=value)


def test_invalid_frame_assignment() -> None:
    """Reject absent, stale, foreign and duplicate assignments."""
    with pytest.raises(ValueError, match="Assigned frame revision is missing"):
        ProjectSnapshot(SNAPSHOT_REF, (replace(FRAME, ref=replace(FRAME.ref, revision_id="1")),), (DOMAIN,))
    with pytest.raises(ValueError, match="same project"):
        replace(DOMAIN, spatial_context=replace(FRAME.ref, project_id="Q"))
    with pytest.raises(ValueError, match="belong to its project"):
        ProjectSnapshot(replace(SNAPSHOT_REF, project_id="Q"), (FRAME,), ())
    with pytest.raises(ValueError, match="Duplicate SpatialContext"):
        ProjectSnapshot(SNAPSHOT_REF, (FRAME, replace(FRAME, ref=replace(FRAME.ref, revision_id="3"))), (DOMAIN,))
    with pytest.raises(ValueError, match="Duplicate AlignmentDomain"):
        ProjectSnapshot(SNAPSHOT_REF, (FRAME,), (DOMAIN, replace(DOMAIN, ref=replace(DOMAIN.ref, revision_id="2"))))


def test_snapshot_identity_and_cross_catalogue_aliases() -> None:
    """Require a distinct revision reference for each snapshot object."""
    assert SNAPSHOT.ref == SNAPSHOT_REF
    assert SNAPSHOT.project_id == SNAPSHOT_REF.project_id
    with pytest.raises(ValueError, match="distinct revision references"):
        ProjectSnapshot(FRAME.ref, (FRAME,), ())
    with pytest.raises(ValueError, match="distinct revision references"):
        ProjectSnapshot(DOMAIN.ref, (FRAME,), (DOMAIN,))
    with pytest.raises(ValueError, match="distinct revision references"):
        ProjectSnapshot(SNAPSHOT_REF, (FRAME,), (replace(DOMAIN, ref=FRAME.ref),))


def test_grid_and_other_units_require_an_engineering_frame() -> None:
    """Catalogue grid and other axis units without treating them as ground metres."""
    grid = replace(OTHER_FRAME, distance_basis=DistanceBasis.GRID, horizontal_crs="grid")
    snapshot = ProjectSnapshot(SNAPSHOT_REF, (FRAME, grid), (DOMAIN,))
    with pytest.raises(ValueError, match="not assigned"):
        snapshot.resolve(EngineeringLocation(DOMAIN.ref, grid.ref, 60))
    with pytest.raises(ValueError, match="ground distance and metre axes"):
        ProjectSnapshot(SNAPSHOT_REF, (grid,), (replace(DOMAIN, spatial_context=grid.ref),))
    with pytest.raises(ValueError, match="ground distance and metre axes"):
        ProjectSnapshot(SNAPSHOT_REF, (replace(FRAME, vertical_unit="ft"),), (DOMAIN,))


def test_validates_declared_metadata_and_epoch() -> None:
    """Require explicit CRS and datum and validate required epoch evidence."""
    assert replace(FRAME, coordinate_epoch=2020.5, requires_coordinate_epoch=True).coordinate_epoch == 2020.5
    with pytest.raises(ValueError, match="requires a coordinate epoch"):
        replace(FRAME, requires_coordinate_epoch=True)
    with pytest.raises(ValueError, match="coordinate_epoch"):
        replace(FRAME, coordinate_epoch=inf)
    with pytest.raises(ValueError, match="trimmed"):
        replace(FRAME, vertical_datum=" ")


def test_snapshot_cannot_be_reassigned() -> None:
    """Prevent mutations that could invalidate resolution indexes."""
    with pytest.raises(FrozenInstanceError):
        SNAPSHOT.alignments = ()  # pyright: ignore[reportAttributeAccessIssue]
