"""Analytic earthworks and selective reassessment controls."""

from dataclasses import replace

import pytest
from corridor_control import DEM, model_for, ref, round_trip, section_at

from alignment_checker import incremental
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor import CorridorAssessment, SectionInput, assess_reach
from alignment_checker.earthworks import EarthworksReach, total_partition
from alignment_checker.formation import HeightCondition, SectionPoint
from alignment_checker.geometry import Approach
from alignment_checker.incremental import Consumer, ReachInput, recalculate, terrain_sources
from alignment_checker.interchange import EditableAlignment
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Patch, Terrain
from alignment_checker.review_demo import terrain
from alignment_checker.sections import SectionModel, ZoneBinding


def _reach(record: EditableAlignment, start: float, end: float, name: str) -> ReachInput:
    first = section_at(record, start, Approach.FROM_HIGHER_S)
    last = section_at(record, end, Approach.FROM_LOWER_S)
    sections = (
        replace(first, trace_ref=ref(f"{name}-start")),
        replace(last, trace_ref=ref(f"{name}-end")),
    )
    return ReachInput(model_for(), sections, (), ref(name), ref(f"{name}-envelope"), 4, 1e-12)


def _refine(reach: ReachInput, revision: RevisionRef, ground_m: float | None) -> ReachInput:
    runs = () if ground_m is None else ((SectionPoint(-8, ground_m), SectionPoint(8, ground_m)),)
    return replace(
        reach,
        sections=tuple(
            replace(
                item,
                request=replace(item.request, terrain=revision),
                terrain=replace(item.terrain, ref=revision, runs=runs),
                trace_ref=replace(item.trace_ref, revision_id=revision.revision_id),
            )
            for item in reach.sections
        ),
        envelope=replace(reach.envelope, revision_id=revision.revision_id),
    )


def test_local_survey_matches_independent_full_assessment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A local survey reruns one actual section solver and its reach integration."""
    road = round_trip()
    west, centre, east = (
        _reach(road, a, b, name) for a, b, name in ((30, 40, "west"), (40, 50, "centre"), (50, 60, "east"))
    )
    baseline = (west, centre, east)
    dependencies = (
        Consumer("ranking", ("haul",)),
        Consumer("unchanged clearance", (west.owner,)),
        Consumer("off-site drainage", ("crossings",)),
        Consumer("crossings", (centre.owner,)),
        Consumer("haul", (west.owner, centre.owner, east.owner)),
        Consumer("whole corridor"),
    )
    before = recalculate(road.geometry, baseline, start_m=30, end_m=60, consumers=dependencies)
    surveyed = _refine(centre, RevisionRef(DEM.project_id, "survey", "2"), 10.5)
    calls: list[RevisionRef] = []

    def tracked(
        geometry: AlignmentGeometry,
        model: SectionModel,
        inputs: tuple[SectionInput, ...],
        *,
        zones: tuple[ZoneBinding, ...],
        owner: RevisionRef,
        envelope: RevisionRef,
        max_candidates: int,
        area_tolerance_m2: float,
    ) -> CorridorAssessment:
        calls.append(owner)
        return assess_reach(
            geometry,
            model,
            inputs,
            zones=zones,
            owner=owner,
            envelope=envelope,
            max_candidates=max_candidates,
            area_tolerance_m2=area_tolerance_m2,
        )

    monkeypatch.setattr(incremental, "assess_reach", tracked)
    revised = (west, surveyed, east)
    after = recalculate(road.geometry, revised, start_m=30, end_m=60, previous=before, consumers=dependencies)
    assert calls == [centre.owner]
    assert after.recomputed == (centre.owner,)
    assert after.reused == (west.owner, east.owner)
    assert after.assessments[0] is before.assessments[0]
    assert after.assessments[-1] is before.assessments[-1]
    assert set(after.affected) == {"crossings", "off-site drainage", "haul", "ranking", "whole corridor"}
    assert after.affected.index("crossings") < after.affected.index("off-site drainage")
    assert after.affected.index("haul") < after.affected.index("ranking")
    calls.clear()
    full = recalculate(road.geometry, revised, start_m=30, end_m=60, consumers=dependencies)
    assert calls == [west.owner, centre.owner, east.owner]
    assert after.assessments == full.assessments
    assert after.volumes == full.volumes
    assert after.volumes is not None
    totals = {
        volume.key.layer: volume.volume_m3 for volume in after.volumes if volume.key.condition is HeightCondition.FILL
    }
    # Gross prism area h(4 + 2h) m² with h = 1 m outside and h = 0.5 m inside.
    assert totals == pytest.approx({False: 145, True: 30}, abs=1e-9, rel=0)
    quantities = tuple(entry.quantities for entry in before.assessments if entry.quantities is not None)
    assert before.volumes == total_partition(quantities, start_m=30, end_m=60)
    calls.clear()
    unchanged = recalculate(road.geometry, revised, start_m=30, end_m=60, previous=after, consumers=dependencies)
    assert not calls
    assert unchanged.reused == (west.owner, centre.owner, east.owner)
    assert unchanged.recomputed == unchanged.removed == unchanged.affected == ()


def test_incomplete_replacement_withholds_totals_and_can_recover() -> None:
    """A missing survey invalidates previously quantified ground without fallback."""
    road = round_trip()
    first = _reach(road, 30, 40, "first")
    next_reach = _reach(road, 40, 50, "next")
    before = recalculate(road.geometry, (first, next_reach), start_m=30, end_m=50)
    incomplete = _refine(first, RevisionRef(DEM.project_id, "survey", "2"), None)
    missing = recalculate(road.geometry, (incomplete, next_reach), start_m=30, end_m=50, previous=before)
    assert missing.recomputed == (first.owner,)
    assert missing.volumes is None
    assert missing.assessments[0].quantities is None
    assert missing.assessments[1] is before.assessments[1]
    assert missing.assessments[0].evaluations[0].result.status is RuleStatus.UNVERIFIED
    corrected = _refine(first, RevisionRef(DEM.project_id, "survey", "3"), 10.5)
    restored = recalculate(road.geometry, (corrected, next_reach), start_m=30, end_m=50, previous=missing)
    assert restored.recomputed == (first.owner,)
    assert restored.volumes is not None
    assert isinstance(restored.assessments[0].quantities, EarthworksReach)


def test_revision_pins_and_changed_bound_values_invalidate() -> None:
    """Compare source identities and resolved values, and conservatively invalidate on geometry changes."""
    road = round_trip()
    west = _reach(road, 30, 40, "west")
    east = _reach(road, 40, 50, "east")
    before = recalculate(road.geometry, (west, east), start_m=30, end_m=50)
    pinned = replace(west, source_revisions=(ref("coverage"),))
    revised = recalculate(road.geometry, (pinned, east), start_m=30, end_m=50, previous=before)
    assert revised.recomputed == (west.owner,)
    assert revised.volumes == before.volumes
    revised_again = recalculate(
        road.geometry, (replace(pinned, area_tolerance_m2=1e-13), east), start_m=30, end_m=50, previous=revised
    )
    assert revised_again.recomputed == (west.owner,)
    # Materialised ground values participate in equality independently of revision IDs.
    shifted_runs = ((SectionPoint(-8, 10.5), SectionPoint(8, 10.5)),)
    shifted_sections = tuple(
        replace(item, terrain=replace(item.terrain, runs=shifted_runs)) for item in pinned.sections
    )
    shifted = recalculate(
        road.geometry, (replace(pinned, sections=shifted_sections), east), start_m=30, end_m=50, previous=revised
    )
    assert shifted.recomputed == (west.owner,)
    assert shifted.volumes != revised.volumes
    geometry = replace(road.geometry, project=replace(road.geometry.project, ref=ref("new-snapshot")))
    new_snapshot = recalculate(geometry, (pinned, east), start_m=30, end_m=50, previous=revised)
    assert new_snapshot.recomputed == (west.owner, east.owner)


def test_partition_replacement_invalidates_removed_owner() -> None:
    """Replace a reach with two disjoint owners while preserving its untouched neighbour."""
    road = round_trip()
    west = _reach(road, 30, 40, "west")
    east = _reach(road, 40, 50, "east")
    graph = (Consumer("old crossing", (east.owner,)), Consumer("ranking", ("old crossing",)))
    before = recalculate(road.geometry, (west, east), start_m=30, end_m=50, consumers=graph)
    one = _reach(road, 40, 45, "east first")
    two = _reach(road, 45, 50, "east second")
    after = recalculate(road.geometry, (west, one, two), start_m=30, end_m=50, previous=before, consumers=graph)
    assert after.removed == (east.owner,)
    assert after.recomputed == (one.owner, two.owner)
    assert after.reused == (west.owner,)
    assert after.affected == ("old crossing", "ranking")
    assert after.volumes == before.volumes
    for partition in ((west, two), (one, east), (west, replace(east, owner=west.owner))):
        with pytest.raises(ValueError, match=r"gap|overlap|extent|distinct"):
            recalculate(road.geometry, partition, start_m=30, end_m=50, previous=before)


def test_external_dependency_change_and_invalid_graph() -> None:
    """Propagate supplied external revisions and reject open or cyclic consumer edges."""
    road = round_trip()
    reaches = (_reach(road, 30, 40, "west"),)
    graph = (Consumer("ranking", ("drainage",)), Consumer("drainage", (ref("catchment"),)))
    previous = recalculate(road.geometry, reaches, start_m=30, end_m=40, consumers=graph)
    after = recalculate(
        road.geometry,
        reaches,
        start_m=30,
        end_m=40,
        previous=previous,
        consumers=graph,
        changed_inputs=(ref("catchment"),),
    )
    assert after.recomputed == ()
    assert after.affected == ("drainage", "ranking")
    with pytest.raises(ValueError, match="Unknown upstream"):
        recalculate(road.geometry, reaches, start_m=30, end_m=40, consumers=(Consumer("A", ("missing",)),))
    with pytest.raises(ValueError, match="Cyclic"):
        recalculate(
            road.geometry, reaches, start_m=30, end_m=40, consumers=(Consumer("A", ("B",)), Consumer("B", ("A",)))
        )


def test_terrain_source_bindings_include_closed_seams_and_regional() -> None:
    """Pin both sides of a patch seam and omit a disjoint survey."""
    regional = terrain()
    survey = terrain(detailed=True)
    assignment = Terrain(regional, (Patch(24_000, 25_500, survey), Patch(25_500, 27_000, survey)))
    assert terrain_sources(assignment, 23_000, 24_000) == (regional.source.ref, survey.source.ref)
    assert terrain_sources(assignment, 24_500, 26_000) == (regional.source.ref, survey.source.ref)
    assert terrain_sources(assignment, 27_001, 28_000) == (regional.source.ref,)
    with pytest.raises(ValueError, match="increasing"):
        terrain_sources(assignment, 1, 1)
