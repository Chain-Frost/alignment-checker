"""Stage local terrain and design updates with replayable formation assessment."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from ._validation import validate_identifier
from ._workspace_store import load_stage, quantity_receipt, save_stage
from .contracts import RevisionRef
from .incremental import Consumer, CorridorRevision, ReachInput, recalculate
from .provider import AlignmentGeometry
from .review import Pair, Review, Terrain, Window, compare
from .review_gis import write_review_gis
from .review_html import review_html
from .revision_book import (
    Entry,
    RevisionBook,
    _check_metadata,  # pyright: ignore[reportPrivateUsage]
    _survey_scope,  # pyright: ignore[reportPrivateUsage]
)
from .terrain_formation import FormationPlan, _resolve_reaches  # pyright: ignore[reportPrivateUsage]


@dataclass(frozen=True, slots=True)
class Stage:
    """One assessment, with source surfaces, revision-bound quantities and review evidence."""

    revision: str
    geometry: AlignmentGeometry
    terrain: Terrain
    plan: FormationPlan
    review: Review | None
    result: CorridorRevision

    @property
    def unresolved(self) -> tuple[RevisionRef, ...]:
        """Return owners without supported quantities, including gaps and treatment failures."""
        return tuple(e.inputs.owner for e in self.result.entries if e.assessment.quantities is None)


def _carry_dependencies(
    previous: CorridorRevision, geometry: AlignmentGeometry, reaches: tuple[ReachInput, ...]
) -> tuple[Consumer, ...]:
    """Retain interval ownership after partition splits or joins, including remote consumers."""
    bindings: dict[RevisionRef, dict[RevisionRef, None]] = {}

    def bind(old: RevisionRef, new: RevisionRef) -> None:
        bindings.setdefault(old, {})[new] = None

    bind(previous.geometry.project.ref, geometry.project.ref)
    bind(previous.geometry.profile.alignment, geometry.profile.alignment)
    bind(previous.geometry.profile.level_model, geometry.profile.level_model)
    left = 0
    for entry in previous.entries:
        old = entry.inputs
        start = old.sections[0].request.location.s_m
        end = old.sections[-1].request.location.s_m
        while reaches[left].sections[-1].request.location.s_m <= start:
            left += 1
        index = left
        while index < len(reaches) and reaches[index].sections[0].request.location.s_m < end:
            current = reaches[index]
            bind(old.owner, current.owner)
            bind(old.envelope, current.envelope)
            bind(old.sections[0].request.terrain, current.sections[0].request.terrain)
            # A changed partition can remove a trace altogether. Bind it
            # conservatively to every replacement owner on its original reach.
            if old.owner != current.owner:
                for sample in old.sections:
                    bind(sample.trace_ref, current.owner)
            else:
                for a, b in zip(old.sections, current.sections, strict=True):
                    bind(a.trace_ref, b.trace_ref)
            index += 1
    result: list[Consumer] = []
    for c in previous.consumers:
        targets: dict[RevisionRef | str, None] = {}
        for key in c.inputs:
            if isinstance(key, RevisionRef) and key in bindings:
                for target in bindings[key]:
                    targets[target] = None
            else:
                targets[key] = None
        result.append(Consumer(c.name, tuple(targets)))
    return tuple(result)


def _assess(
    revision: str,
    geometry: AlignmentGeometry,
    terrain: Terrain,
    plan: FormationPlan,
    review: Review | None,
    consumers: tuple[Consumer, ...],
    previous: Stage | None,
) -> Stage:
    prior = previous.result if previous else None
    reaches = _resolve_reaches(geometry, terrain, plan, prior, previous.terrain if previous else None)
    if prior is not None:
        consumers = _carry_dependencies(prior, geometry, reaches)
    result = recalculate(geometry, reaches, start_m=plan.start_m, end_m=plan.end_m, previous=prior, consumers=consumers)
    return Stage(revision, geometry, terrain, plan, review, result)


def _samples(
    base: Stage, window: Window, geometry: AlignmentGeometry, terrain: Terrain, pairs: tuple[Pair, ...] | None
) -> tuple[Pair, ...]:
    plan = base.plan
    if window.start_m < plan.start_m or window.end_m > plan.end_m:
        raise ValueError("Window outside assessed project extent")
    if geometry.profile.plan_length_m != base.geometry.profile.plan_length_m:
        raise ValueError("Changing project length requires a new formation plan and station mapping")
    _check_metadata(base.geometry, geometry)
    _survey_scope(base.terrain, terrain, window, geometry.profile.plan_length_m)
    if pairs is not None:
        if any(s != t for s, t in pairs):
            raise ValueError("Changing stationing requires a new formation plan")
        return pairs
    if geometry.plan.elements != base.geometry.plan.elements:
        raise ValueError("Supply explicit corresponding distances for a changed plan")
    lo = max(0, window.start_m - window.context_m)
    hi = min(geometry.profile.plan_length_m, window.end_m + window.context_m)
    points = {
        lo,
        hi,
        window.start_m,
        window.end_m,
        *plan.sample_stations_m,
        *plan.split_stations_m,
        *plan.model.station_boundaries(),
    }
    for a, b in window.editable:
        points.update((a, b))
    for g in (base.geometry, geometry):
        points.update(v.s_start_m for v in g.profile.elements)
        points.update(e.start_s_m for e in g.plan.elements)
    for patch in (*base.terrain.patches, *terrain.patches):
        points.update((patch.start_m, patch.end_m))
    return tuple((s, s) for s in sorted(points) if lo <= s <= hi)


def _offsets(plan: FormationPlan) -> tuple[float, ...]:
    return tuple(sorted({*plan.offsets_m, 0.0}))


def _persist(db: sqlite3.Connection, entry: Entry, stage: Stage) -> None:
    if stage.result.volumes is None:
        raise ValueError(f"Unresolved formation for {stage.unresolved}. Inspect preview before adoption")
    save_stage(db, entry, stage.terrain, stage.plan, stage.result)


class ProjectWorkspace:
    """Coordinate one fixed assessment extent, formation plan and downstream graph.

    Each update stores inputs and the decision atomically. A cold read rebuilds
    numerical evidence from the archived terrain. Only a successful update
    publishes a revision. No operation edits the caller's input geometry.
    """

    def __init__(self, path: Path) -> None:
        """Bind a local project file. Creating a project requires explicit initialisation."""
        self.book = RevisionBook(path.absolute())
        self._current: Stage | None = None
        self._decision: Entry | None = None

    def initialise(
        self,
        revision: str,
        geometry: AlignmentGeometry,
        terrain: Terrain,
        plan: FormationPlan,
        *,
        author: str,
        reason: str,
        consumers: tuple[Consumer, ...] = (),
    ) -> Stage:
        """Evaluate the original project and publish it only with complete quantities."""
        stage = _assess(revision, geometry, terrain, plan, None, consumers, None)

        def commit(db: sqlite3.Connection, entry: Entry, _terrain: Terrain) -> None:
            _persist(db, entry, stage)

        RevisionBook(self.book.path, commit).initialise(revision, geometry, terrain, author, reason)
        self._decision = self.book.read(revision)
        self._current = stage
        return stage

    def read(self, revision: str | None = None) -> Stage:
        """Recover a saved stage, preserving its original downstream work list."""
        return self._restore(self.book.read(revision))

    def _restore(self, entry: Entry) -> Stage:
        if self._current is not None and entry == self._decision:
            return self._current
        with closing(self.book._open()) as db:  # pyright: ignore[reportPrivateUsage]
            terrain, recipe, consumers = load_stage(db, entry)
        stage = _assess(entry.revision, entry.geometry, terrain, recipe.plan, entry.review, consumers, None)
        if stage.result.volumes is None or quantity_receipt(stage.result) != recipe.quantities:
            raise ValueError("Replayed quantities differ from the original workspace assessment")
        receipt = replace(
            stage.result,
            affected=recipe.affected,
            recomputed=recipe.recomputed,
            reused=recipe.reused,
            removed=recipe.removed,
        )
        self._decision = entry
        self._current = replace(stage, result=receipt)
        return self._current

    def preview(
        self,
        *,
        base_revision: str,
        window: Window,
        geometry: AlignmentGeometry | None = None,
        terrain: Terrain | None = None,
        pairs: tuple[Pair, ...] | None = None,
    ) -> Stage:
        """Inspect changed geometry or survey, including unresolved evidence, without writing."""
        base = self.read(base_revision)
        candidate = geometry or base.geometry
        updated = terrain or base.terrain
        mapping = _samples(base, window, candidate, updated, pairs)
        review = compare(
            "Preview of " + base_revision,
            window,
            base.geometry,
            candidate,
            base.terrain,
            updated,
            mapping,
            _offsets(base.plan),
        )
        return _assess(review.name, candidate, updated, base.plan, review, base.result.consumers, base)

    def update(
        self,
        revision: str,
        *,
        base_revision: str,
        window: Window,
        author: str,
        reason: str,
        geometry: AlignmentGeometry | None = None,
        terrain: Terrain | None = None,
        pairs: tuple[Pair, ...] | None = None,
    ) -> Stage:
        """Reassess the actual proposed or combined geometry under the revision lock."""
        validate_identifier(revision)
        base = self.read(base_revision)
        candidate = geometry or base.geometry
        updated = terrain or base.terrain
        mapping = _samples(base, window, candidate, updated, pairs)
        staged: list[Stage] = []

        def commit(db: sqlite3.Connection, entry: Entry, surfaces: Terrain) -> None:
            previous = base if entry.parent == base_revision else self.read(entry.parent)
            stage = _assess(
                revision,
                entry.geometry,
                surfaces,
                previous.plan,
                entry.review,
                previous.result.consumers,
                previous,
            )
            _persist(db, entry, stage)
            staged.append(stage)

        RevisionBook(self.book.path, commit).adopt(
            revision,
            base_revision=base_revision,
            proposal=candidate,
            before=base.terrain,
            after=updated,
            window=window,
            pairs=mapping,
            offsets=_offsets(base.plan),
            author=author,
            reason=reason,
        )
        self._decision = self.book.read(revision)
        self._current = staged[0]
        return staged[0]

    def export(self, output: Path, revision: str | None = None) -> Path:
        """Publish the linked review and an itemised quantity receipt in a new directory."""
        entry = self.book.read(revision)
        stage = self._restore(entry)
        review = stage.review
        if review is None:
            window = Window(stage.plan.start_m, stage.plan.end_m)
            mapping = _samples(stage, window, stage.geometry, stage.terrain, None)
            review = compare(
                stage.revision,
                window,
                stage.geometry,
                stage.geometry,
                stage.terrain,
                stage.terrain,
                mapping,
                _offsets(stage.plan),
            )
        summary = {
            "revision": stage.revision,
            "parent": entry.parent,
            "author": entry.author,
            "reason": entry.reason,
            "screening_only": True,
            "start_m": stage.plan.start_m,
            "end_m": stage.plan.end_m,
            "volumes": [asdict(v) for v in stage.result.volumes or ()],
            "recomputed": [asdict(ref) for ref in stage.result.recomputed],
            "reused": [asdict(ref) for ref in stage.result.reused],
            "removed": [asdict(ref) for ref in stage.result.removed],
            "affected": stage.result.affected,
            "reaches": [
                {
                    "owner": asdict(e.inputs.owner),
                    "start_m": e.inputs.sections[0].request.location.s_m,
                    "end_m": e.inputs.sections[-1].request.location.s_m,
                    "terrain": asdict(e.inputs.sections[0].request.terrain),
                    "volumes": [asdict(v) for v in e.assessment.quantities.volumes]
                    if e.assessment.quantities
                    else None,
                }
                for e in stage.result.entries
            ],
        }
        payload = json.dumps(summary, indent=2, allow_nan=False, sort_keys=True)
        page = review_html(review, comment=entry.reason)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        with TemporaryDirectory(dir=output.parent) as directory:
            staged = Path(directory) / "bundle"
            staged.mkdir()
            write_review_gis(review, staged / "gis")
            (staged / "review.html").write_text(page, encoding="utf-8")
            (staged / "quantities.json").write_text(payload + "\n", encoding="utf-8")
            if output.exists() or output.is_symlink():
                raise FileExistsError(output)
            staged.rename(output)
        return output
