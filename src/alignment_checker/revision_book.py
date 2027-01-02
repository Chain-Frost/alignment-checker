"""Local section revision history, immutable review snapshots and optimistic adoption."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from ._validation import validate_identifier
from .contracts import EngineeringLocation
from .provider import AlignmentGeometry
from .review import Pair, Review, Terrain, Window, _check_sources, compare  # pyright: ignore[reportPrivateUsage]
from .scenario import _decode, _encode  # pyright: ignore[reportPrivateUsage]
from .terrain import RasterSurface


@dataclass(frozen=True, slots=True)
class Entry:
    """One adopted screening revision and the reviewed proposal that produced it."""

    revision: str
    parent: str | None
    proposed_from: str | None
    author: str
    reason: str
    created_utc: str
    geometry: AlignmentGeometry
    survey_manifest: str
    review: Review | None
    remapped: bool


@dataclass(frozen=True, slots=True)
class Bookmark:
    """Reopen a saved review at one exact baseline distance with a dated comment."""

    revision: str
    author: str
    comment: str
    created_utc: str
    s_m: float
    review: Review


def _json(value: object) -> str:
    return json.dumps(_encode(value), allow_nan=False, separators=(",", ":"), sort_keys=True)


def _surface(s: RasterSurface) -> tuple[object, ...]:
    tiles: list[tuple[object, ...]] = []
    for tile in s.tiles:
        # Both immutable buffers are contiguous. Preserve invalid-cell bytes too
        # so support edits or substituted artefacts cannot retain a parent pin.
        valid = tile._valid  # pyright: ignore[reportPrivateUsage]
        values = tile._values_m  # pyright: ignore[reportPrivateUsage]
        tiles.append(
            (
                tile.ref,
                tile.row,
                tile.column,
                tile.shape,
                sha256(memoryview(valid)).hexdigest(),
                sha256(memoryview(values.astype("<f8", copy=False))).hexdigest(),
            )
        )
    return s.source, s.grid, tuple(tiles)


def _manifest(t: Terrain) -> str:
    _check_sources(t, t)
    return _json((_surface(t.regional), tuple((p.start_m, p.end_m, _surface(p.surface)) for p in t.patches)))


def _survey_scope(before: Terrain, after: Terrain, window: Window, length: float) -> None:
    if before.regional.source.ref != after.regional.source.ref and (window.start_m != 0 or window.end_m != length):
        raise ValueError("Regional change requires whole-corridor review")
    old = {(p.start_m, p.end_m, p.surface.source.ref) for p in before.patches}
    new = {(p.start_m, p.end_m, p.surface.source.ref) for p in after.patches}
    if any(a < window.start_m or b > window.end_m for a, b, _ in old ^ new):
        raise ValueError("Survey change outside review window")


def _read(db: sqlite3.Connection, revision: str | None) -> Entry:
    row = (
        db.execute("SELECT payload,revision FROM revisions ORDER BY seq DESC LIMIT 1").fetchone()
        if revision is None
        else db.execute("SELECT payload,revision FROM revisions WHERE revision=?", (revision,)).fetchone()
    )
    if row is None:
        raise ValueError("Unknown revision")
    entry = cast(Entry, _decode(json.loads(row[0]), Entry))
    if entry.revision != row[1]:
        raise ValueError("Stored revision label mismatch")
    geometry = entry.geometry
    for role, ref, data in (
        ("alignment", geometry.profile.alignment, (geometry.plan, geometry.profile)),
        ("snapshot", geometry.project.ref, geometry.project),
    ):
        pin = db.execute("SELECT digest FROM pins WHERE role=? AND ref=?", (role, _json(ref))).fetchone()
        if pin is None or pin[0] != sha256(_json(data).encode()).hexdigest():
            raise ValueError(f"Stored {role} identity mismatch")
    decision = db.execute("SELECT digest FROM pins WHERE role='entry' AND ref=?", (_json(entry.revision),)).fetchone()
    if decision is None or decision[0] != sha256(row[0].encode()).hexdigest():
        raise ValueError("Missing or altered decision record")
    return entry


def _pin(db: sqlite3.Connection, role: str, ref: object, value: object) -> None:
    key = _json(ref)
    digest = sha256(_json(value).encode()).hexdigest()
    existing = db.execute("SELECT digest FROM pins WHERE role=? AND ref=?", (role, key)).fetchone()
    if existing is None:
        db.execute("INSERT INTO pins VALUES(?,?,?)", (role, key, digest))
    elif existing[0] != digest:
        raise ValueError(f"Conflicting historical {role} revision")


def _insert(db: sqlite3.Connection, entry: Entry, terrain: Terrain) -> None:
    geometry = entry.geometry
    _pin(db, "alignment", geometry.profile.alignment, (geometry.plan, geometry.profile))
    _pin(db, "snapshot", geometry.project.ref, geometry.project)
    for surface in (terrain.regional, *(p.surface for p in terrain.patches)):
        evidence = _surface(surface)
        _pin(db, "surface", surface.source.ref, evidence)
        for tile, identity in zip(surface.tiles, cast(tuple[object, ...], evidence[2]), strict=True):
            _pin(db, "tile", tile.ref, identity)
    for field in (entry.revision, entry.author, entry.reason):
        validate_identifier(field)
    _pin(db, "entry", entry.revision, entry)
    db.execute("INSERT INTO revisions(revision,payload) VALUES(?,?)", (entry.revision, _json(entry)))


def _check_metadata(base: AlignmentGeometry, other: AlignmentGeometry) -> None:
    # Adopting a section must not rewrite conversion policy, frame catalogue or other roads.
    a, b = base.profile, other.profile
    if (a.alignment.project_id, a.alignment.entity_id) != (b.alignment.project_id, b.alignment.entity_id) or (
        base.project.spatial_contexts != other.project.spatial_contexts
        or tuple(x for x in base.project.alignments if x != base.plan.domain)
        != tuple(x for x in other.project.alignments if x != other.plan.domain)
        or (base.plan.position_tolerance_m, base.plan.heading_tolerance_rad)
        != (other.plan.position_tolerance_m, other.plan.heading_tolerance_rad)
        or replace(a, alignment=b.alignment, elements=b.elements, plan_length_m=b.plan_length_m) != b
    ):
        raise ValueError("Changes outside the geometry partition require separate review")


def _compose(
    current: AlignmentGeometry,
    base: AlignmentGeometry,
    proposal: AlignmentGeometry,
    ranges: tuple[Pair, ...],
    revision: str,
) -> AlignmentGeometry:
    def inside(x: float, y: float) -> bool:
        if any(a <= x and y <= b for a, b in ranges):
            return True
        if any(x < b and y > a for a, b in ranges):
            raise ValueError("Split concurrent elements at the edit limits")
        return False

    plan = current.plan.elements
    if proposal.plan.elements != base.plan.elements:
        plan = tuple(
            sorted(
                (
                    e
                    for g in (current, proposal)
                    for e in g.plan.elements
                    if inside(e.start_s_m, e.start_s_m + e.length_m) == (g is proposal)
                ),
                key=lambda e: e.start_s_m,
            )
        )
    vertical = current.profile.elements
    if proposal.profile.elements != base.profile.elements:
        vertical = tuple(
            sorted(
                (
                    v
                    for g in (current, proposal)
                    for v in g.profile.elements
                    if inside(v.s_start_m, v.s_end_m) == (g is proposal)
                ),
                key=lambda v: v.s_start_m,
            )
        )
    ref = replace(current.profile.alignment, revision_id=revision)
    domain = replace(current.plan.domain, ref=ref)
    project = replace(
        current.project,
        ref=replace(current.project.ref, revision_id=revision),
        alignments=tuple(domain if x == current.plan.domain else x for x in current.project.alignments),
    )
    return AlignmentGeometry(
        project,
        replace(current.plan, domain=domain, elements=plan),
        replace(current.profile, alignment=ref, elements=vertical),
    )


@dataclass(frozen=True, slots=True)
class RevisionBook:
    """Store append-only screening decisions in one local SQLite file.

    The project supplies authoritative immutable survey revisions. Raster cells
    remain in the source catalogue. Every adopted review retains sampled evidence.
    """

    path: Path
    _on_insert: Callable[[sqlite3.Connection, Entry, Terrain], None] | None = None

    def _commit_stage(self, db: sqlite3.Connection, entry: Entry, terrain: Terrain) -> None:
        if (
            self._on_insert is None
            and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace_stages'").fetchone()
        ):
            raise ValueError("Use ProjectWorkspace to update an integrated book")
        _insert(db, entry, terrain)
        if self._on_insert is not None:
            self._on_insert(db, entry, terrain)

    def _open(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True)

    def initialise(
        self, revision: str, geometry: AlignmentGeometry, terrain: Terrain, author: str, reason: str
    ) -> None:
        """Register the parent once without overwriting an existing file."""
        root = Entry(
            revision,
            None,
            None,
            author,
            reason,
            datetime.now(UTC).isoformat(),
            geometry,
            _manifest(terrain),
            None,
            False,
        )
        for field in (revision, author, reason):
            validate_identifier(field)
        if geometry.project.resolve(
            EngineeringLocation(geometry.profile.alignment, geometry.profile.spatial_context, 0)
        )[1] != terrain.regional.frame or any(p.end_m > geometry.profile.plan_length_m for p in terrain.patches):
            raise ValueError("Parent frame or coverage mismatch")
        # Reserve the destination only once a complete, closed database exists.
        with TemporaryDirectory(dir=self.path.parent) as folder:
            pending = Path(folder) / "root.sqlite"
            with closing(sqlite3.connect(pending)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE pins(role TEXT,ref TEXT,digest TEXT,PRIMARY KEY(role,ref))")
                db.execute(
                    "CREATE TABLE revisions(seq INTEGER PRIMARY KEY, revision TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE notes(seq INTEGER PRIMARY KEY,revision TEXT,author TEXT,comment TEXT,created TEXT,s REAL)"
                )
                self._commit_stage(db, root, terrain)
            self.path.hardlink_to(pending)

    def read(self, revision: str | None = None) -> Entry:
        """Read a named revision or the latest complete commit."""
        with closing(self._open()) as db:
            return _read(db, revision)

    def history(self) -> tuple[str, ...]:
        """List adopted revisions in transaction order."""
        with closing(self._open()) as db:
            return tuple(row[0] for row in db.execute("SELECT revision FROM revisions ORDER BY seq"))

    def adopt(
        self,
        revision: str,
        *,
        base_revision: str,
        proposal: AlignmentGeometry,
        before: Terrain,
        after: Terrain,
        window: Window,
        pairs: tuple[Pair, ...],
        offsets: tuple[float, ...],
        author: str,
        reason: str,
    ) -> Entry:
        """Record one explicit design decision, guarding locked intervals and stale proposals.

        Recompare against the latest geometry under a write lock. Automatic
        composition is limited to disjoint, unchanged-stationing edits under
        identical terrain assignments. Reassess engineering dependencies separately.
        """
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            base, current = _read(db, base_revision), _read(db, None)
            if base.survey_manifest != _manifest(before):
                raise ValueError("Parent survey revision mismatch")
            _survey_scope(before, after, window, base.geometry.profile.plan_length_m)
            _check_metadata(base.geometry, proposal)
            evidence = compare(revision, window, base.geometry, proposal, before, after, pairs, offsets)
            remapped = (
                any(s != t for s, t in pairs) or base.geometry.profile.plan_length_m != proposal.profile.plan_length_m
            )
            if remapped and after.patches:
                raise ValueError("Explicitly remap survey patches before changing stationing")
            manifest = _manifest(after)
            if current.revision != base_revision:
                if remapped or manifest != base.survey_manifest or not window.editable:
                    raise ValueError("Stale survey or stationing requires fresh review")
                prior = current
                while prior.revision != base_revision:
                    if (
                        prior.review is None
                        or prior.parent is None
                        or prior.remapped
                        or prior.survey_manifest != manifest
                        or any(a <= y and b >= x for a, b in prior.review.window.editable for x, y in window.editable)
                    ):
                        raise ValueError("Concurrent change requires fresh review")
                    prior = _read(db, prior.parent)
                proposal = _compose(current.geometry, base.geometry, proposal, window.editable, revision)
                evidence = compare(revision, window, current.geometry, proposal, before, after, pairs, offsets)
            entry = Entry(
                revision,
                current.revision,
                base_revision,
                author,
                reason,
                datetime.now(UTC).isoformat(),
                proposal,
                manifest,
                evidence,
                remapped,
            )
            self._commit_stage(db, entry, after)
            return entry

    def bookmark(self, revision: str, s_m: float, author: str, comment: str) -> int:
        """Pin a comment to a reviewed location and return the immutable view ID."""
        validate_identifier(author)
        validate_identifier(comment)
        with closing(self._open()) as db, db:
            review = _read(db, revision).review
            if review is None:
                raise ValueError("Parent has no sampled view")
            review.at(s_m)
            result = db.execute(
                "INSERT INTO notes(revision,author,comment,created,s) VALUES(?,?,?,?,?)",
                (revision, author, comment, datetime.now(UTC).isoformat(), s_m),
            )
            if result.lastrowid is None:
                raise RuntimeError("No bookmark ID")
            return result.lastrowid

    def reopen(self, view_id: int) -> Bookmark:
        """Return the original evidence and selection independently of the latest revision."""
        with closing(self._open()) as db:
            data = db.execute("SELECT revision,author,comment,created,s FROM notes WHERE seq=?", (view_id,)).fetchone()
            if data is None:
                raise ValueError("Unknown bookmark")
            review = _read(db, data[0]).review
            if review is None:
                raise ValueError("Missing review")
            review.at(data[4])
            return Bookmark(data[0], data[1], data[2], data[3], data[4], review)
