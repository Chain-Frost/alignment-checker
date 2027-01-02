"""Controls for exact reach invalidation across alignment revisions."""

from dataclasses import replace
from unittest.mock import patch

import pytest
from corridor_control import model_for, ref, round_trip, section_at

from alignment_checker import incremental
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.incremental import Consumer, ReachInput, recalculate
from alignment_checker.interchange import EditableAlignment
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, ParabolicCurve


def _road() -> EditableAlignment:
    road = round_trip()
    geometry = road.geometry
    plan = replace(
        geometry.plan,
        elements=tuple(
            HorizontalElement(name, HorizontalKind.TANGENT, start, end - start, start, 0, 0)
            for name, start, end in (("west", 0, 40), ("centre", 40, 60), ("east", 60, 100))
        ),
    )
    profile = replace(
        geometry.profile,
        elements=(
            GradeLine("west", 0, 40, 11, 0),
            GradeLine("centre", 40, 60, 11, 0),
            GradeLine("east", 60, 100, 11, 0),
        ),
        grade_breaks_m=(40, 60),
    )
    return replace(road, geometry=AlignmentGeometry(geometry.project, plan, profile))


def _revised(road: EditableAlignment, edit: str) -> EditableAlignment:
    geometry = road.geometry
    domain = replace(geometry.plan.domain, ref=replace(geometry.plan.domain.ref, revision_id="2"))
    project = replace(geometry.project, ref=replace(geometry.project.ref, revision_id="2"), alignments=(domain,))
    elements = geometry.plan.elements
    grades = geometry.profile.elements
    if edit == "plan":
        elements = (*elements[:-1], HorizontalElement("east", HorizontalKind.ARC, 60, 40, 60, 0, 0, 0.02, 0.02))
    if edit == "profile":
        grades = (grades[0], ParabolicCurve("centre", 40, 60, 11, 0.0625, -0.0625), grades[2])
    plan = replace(geometry.plan, domain=domain, elements=elements)
    profile = replace(
        geometry.profile,
        alignment=domain.ref,
        level_model=replace(geometry.profile.level_model, revision_id="2"),
        elements=grades,
    )
    return EditableAlignment(AlignmentGeometry(project, plan, profile), replace(road.stations, alignment=domain.ref))


def _partition(road: EditableAlignment) -> tuple[ReachInput, ...]:
    revision = road.geometry.project.ref.revision_id
    return tuple(
        ReachInput(
            model_for(),
            tuple(
                replace(section_at(road, s, approach), trace_ref=replace(ref(f"{name}-{s}"), revision_id=revision))
                for s, approach in (
                    (a, Approach.FROM_HIGHER_S),
                    ((a + b) / 2, Approach.FROM_HIGHER_S),
                    (b, Approach.FROM_LOWER_S),
                )
            ),
            (),
            ref(name),
            replace(ref(f"{name}-envelope"), revision_id=revision),
            4,
            1e-12,
        )
        for name, a, b in (("west", 20, 40), ("centre", 40, 60), ("east", 60, 80))
    )


@pytest.mark.parametrize(("edit", "changed_index"), [("profile", 1), ("plan", 2)])
def test_local_geometry_change_matches_full_assessment(edit: str, changed_index: int) -> None:
    """A physical geometry edit reruns only its reach, with all current output pins."""
    road = _road()
    old = _partition(road)
    revised = _revised(road, edit)
    current = _partition(revised)
    changed_reach = current[changed_index]
    graph = (
        Consumer("west clearance", (old[0].owner,)),
        Consumer("downstream", ("crossings",)),
        Consumer("crossings", (changed_reach.owner,)),
        Consumer("old geometry", (road.geometry.profile.alignment,)),
        Consumer("new snapshot", (revised.geometry.project.ref,)),
        Consumer("old trace", (old[0].sections[0].trace_ref,)),
        Consumer("global"),
    )
    before = recalculate(road.geometry, old, start_m=20, end_m=80, consumers=graph)
    with patch.object(incremental, "assess_reach", wraps=incremental.assess_reach) as tracked:
        after = recalculate(revised.geometry, current, start_m=20, end_m=80, previous=before, consumers=graph)
        assert [call.kwargs["owner"] for call in tracked.call_args_list] == [changed_reach.owner]

        tracked.reset_mock()
        full = recalculate(revised.geometry, current, start_m=20, end_m=80, consumers=graph)
        assert tracked.call_count == 3

    assert after.recomputed == (changed_reach.owner,)
    assert after.reused == tuple(reach.owner for reach in current if reach != changed_reach)
    assert after.removed == ()
    assert after.affected == ("crossings", "old geometry", "new snapshot", "old trace", "global", "downstream")
    assert after.assessments == full.assessments
    assert after.volumes == full.volumes
    assert after.volumes is not None
    for reach, assessment in zip(current, after.assessments, strict=True):
        assert assessment.quantities is not None
        assert assessment.quantities.sampled_envelope.ref == reach.envelope
        for section, evaluation, sliced in zip(
            reach.sections, assessment.evaluations, assessment.quantities.sections, strict=True
        ):
            assert evaluation.result.request == section.request
            assert evaluation.sample == sliced.sample == section.terrain.sample
            assert evaluation.result.evidence.sources[0] == revised.geometry.project.ref
            assert evaluation.trace is not None
            assert evaluation.trace.geometry == section.trace_ref
            assert evaluation.result.footprint is not None
            assert evaluation.result.footprint.geometry == section.trace_ref
            for side in evaluation.result.sides:
                assert side.evidence.sources[0] == revised.geometry.project.ref
                assert side.daylight_selected is not None
                assert side.daylight_selected.revision_id == section.trace_ref.revision_id


def test_local_reuse_requires_resolved_inputs_and_geometry_metadata() -> None:
    """Treat changed ground as unverified and fall back on changed plan tolerance."""
    road = _road()
    old = _partition(road)
    before = recalculate(road.geometry, old, start_m=20, end_m=80)
    revised = _revised(road, "profile")
    west, centre, east = _partition(revised)
    west = replace(
        west, sections=tuple(replace(section, terrain=replace(section.terrain, runs=())) for section in west.sections)
    )
    current = (west, centre, east)
    partial = recalculate(revised.geometry, current, start_m=20, end_m=80, previous=before)
    full = recalculate(revised.geometry, current, start_m=20, end_m=80)
    assert partial.recomputed == (west.owner, centre.owner)
    assert partial.reused == (east.owner,)
    assert partial.assessments == full.assessments
    assert partial.volumes is full.volumes is None

    # Also retain a known coverage gap when its own complete inputs match.
    new_snapshot = replace(revised.geometry.project, ref=replace(revised.geometry.project.ref, revision_id="3"))
    retained_geometry = replace(revised.geometry, project=new_snapshot)
    retained = recalculate(retained_geometry, current, start_m=20, end_m=80, previous=partial)
    assert retained.recomputed == ()
    assert retained.assessments == recalculate(retained_geometry, current, start_m=20, end_m=80).assessments
    assert retained.volumes is None

    metadata = replace(revised.geometry, plan=replace(revised.geometry.plan, position_tolerance_m=1e-12))
    fallback = recalculate(metadata, current, start_m=20, end_m=80, previous=partial)
    assert fallback.reused == ()
    assert fallback.recomputed == tuple(reach.owner for reach in current)


def test_local_reuse_falls_back_even_when_sampled_ordinates_match() -> None:
    """An unsampled element boundary change requires the normal assessment kernel."""
    road = _road()
    old = _partition(road)
    before = recalculate(road.geometry, old, start_m=20, end_m=80)
    west, centre, east = road.geometry.plan.elements
    extended = replace(east, length_m=30)
    tail = HorizontalElement("tail", HorizontalKind.TANGENT, 90, 10, 90, 0, 0)
    geometry = replace(road.geometry, plan=replace(road.geometry.plan, elements=(west, centre, extended, tail)))
    current = _partition(replace(road, geometry=geometry))
    assert old == current
    selective = recalculate(geometry, current, start_m=20, end_m=80, previous=before)
    assert selective.recomputed == (current[2].owner,)
    assert selective.reused == (current[0].owner, current[1].owner)
    assert selective.assessments == before.assessments


def test_snapshot_also_used_as_a_source_requires_evidence_recalculation() -> None:
    """Recreate distinct evidence pins when the previous snapshot was also a source."""
    road = _road()
    west, centre, east = _partition(road)
    old_snapshot = road.geometry.project.ref
    west = replace(
        west,
        sections=tuple(
            replace(section, request=replace(section.request, zone_context=old_snapshot)) for section in west.sections
        ),
    )
    reaches = (west, centre, east)
    before = recalculate(road.geometry, reaches, start_m=20, end_m=80)
    project = replace(road.geometry.project, ref=replace(old_snapshot, revision_id="2"))
    geometry = replace(road.geometry, project=project)
    selective = recalculate(geometry, reaches, start_m=20, end_m=80, previous=before)
    full = recalculate(geometry, reaches, start_m=20, end_m=80)
    assert selective.recomputed == (west.owner,)
    assert selective.reused == (centre.owner, east.owner)
    assert selective.assessments == full.assessments
    assert selective.volumes == full.volumes
    assert selective.assessments[0].evaluations[0].result.evidence.sources[0] == project.ref
    assert old_snapshot in selective.assessments[0].evaluations[0].result.evidence.sources
