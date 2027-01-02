"""Persist the input recipe and immutable raster tiles within the revision transaction."""

import json
import sqlite3
from dataclasses import dataclass
from hashlib import sha256
from typing import cast

import numpy as np

from .contracts import RevisionRef
from .incremental import Consumer, CorridorRevision
from .review import Patch, Terrain
from .revision_book import Entry, _json, _manifest  # pyright: ignore[reportPrivateUsage]
from .scenario import _decode  # pyright: ignore[reportPrivateUsage]
from .terrain import RasterGrid, RasterSource, RasterSurface, RasterTile
from .terrain_formation import FormationPlan


@dataclass(frozen=True, slots=True)
class _Surface:
    source: RasterSource
    grid: RasterGrid
    tiles: tuple[RevisionRef, ...]


@dataclass(frozen=True, slots=True)
class _Recipe:
    plan: FormationPlan
    regional: _Surface
    patches: tuple[tuple[float, float, _Surface], ...]
    edges: tuple[tuple[str, tuple[tuple[str | None, RevisionRef | None], ...]], ...]
    affected: tuple[str, ...]
    recomputed: tuple[RevisionRef, ...]
    reused: tuple[RevisionRef, ...]
    removed: tuple[RevisionRef, ...]
    quantities: str


def _surface(db: sqlite3.Connection, surface: RasterSurface) -> _Surface:
    for tile in surface.tiles:
        # RevisionBook enforces historical tile identity before this callback.
        key = _json(tile.ref)
        if not db.execute("SELECT 1 FROM workspace_tiles WHERE ref=?", (key,)).fetchone():
            values = tile._values_m.astype("<f8", copy=False)  # pyright: ignore[reportPrivateUsage]
            mask = tile._valid  # pyright: ignore[reportPrivateUsage]
            db.execute(
                "INSERT INTO workspace_tiles VALUES(?,?,?,?,?,?,?)",
                (key, tile.row, tile.column, *tile.shape, memoryview(values), memoryview(mask)),
            )
    return _Surface(surface.source, surface.grid, tuple(t.ref for t in surface.tiles))


def quantity_receipt(result: CorridorRevision) -> str:
    """Bind both totals and every ordered reach represented in the export."""
    reaches = tuple(
        (
            row.inputs.owner,
            row.inputs.sections[0].request.location.s_m,
            row.inputs.sections[-1].request.location.s_m,
            row.inputs.sections[0].request.terrain,
            row.assessment.quantities.volumes if row.assessment.quantities else None,
        )
        for row in result.entries
    )
    return _json((result.volumes, reaches))


def save_stage(
    db: sqlite3.Connection, entry: Entry, terrain: Terrain, plan: FormationPlan, result: CorridorRevision
) -> None:
    """Store the inputs and original invalidation receipt without pickling executable objects."""
    if entry.parent is None:
        db.execute(
            "CREATE TABLE workspace_tiles(ref TEXT PRIMARY KEY,r INTEGER,c INTEGER,nr INTEGER,nc INTEGER,z BLOB,mask BLOB)"
        )
        db.execute(
            "CREATE TABLE workspace_stages(revision TEXT PRIMARY KEY, schema_version INTEGER, payload TEXT, digest TEXT)"
        )
    recipe = _Recipe(
        plan,
        _surface(db, terrain.regional),
        tuple((p.start_m, p.end_m, _surface(db, p.surface)) for p in terrain.patches),
        tuple(
            (c.name, tuple((i, None) if isinstance(i, str) else (None, i) for i in c.inputs)) for c in result.consumers
        ),
        result.affected,
        result.recomputed,
        result.reused,
        result.removed,
        quantity_receipt(result),
    )
    data = _json(recipe)
    # Exercise the same typed decoder before committing a possibly unreplayable plan.
    if _json(_decode(json.loads(data), _Recipe)) != data:
        raise ValueError("Formation recipe did not round-trip")
    db.execute(
        "INSERT INTO workspace_stages VALUES(?,2,?,?)",
        (entry.revision, data, sha256((_json(entry) + data).encode()).hexdigest()),
    )


def load_stage(db: sqlite3.Connection, entry: Entry) -> tuple[Terrain, _Recipe, tuple[Consumer, ...]]:
    """Restore the pinned sources, rejecting missing or altered sampling evidence."""
    record = db.execute(
        "SELECT schema_version,payload,digest FROM workspace_stages WHERE revision=?", (entry.revision,)
    ).fetchone()
    if record is None or record[0] != 2 or sha256((_json(entry) + record[1]).encode()).hexdigest() != record[2]:
        raise ValueError("Missing, unsupported or altered workspace recipe")
    recipe = cast(_Recipe, _decode(json.loads(record[1]), _Recipe))

    def tile(ref: RevisionRef) -> RasterTile:
        item = db.execute("SELECT r,c,nr,nc,z,mask FROM workspace_tiles WHERE ref=?", (_json(ref),)).fetchone()
        if item is None:
            raise ValueError("Missing workspace tile")
        row, col, nr, nc, z, mask = item
        return RasterTile(
            ref,
            row,
            col,
            np.frombuffer(z, dtype="<f8").reshape(nr, nc).astype(np.float64, copy=False),
            np.frombuffer(mask, dtype=np.bool_).reshape(nr, nc),
        )

    frame = next(f for f in entry.geometry.project.spatial_contexts if f.ref == entry.geometry.profile.spatial_context)

    def restore(s: _Surface) -> RasterSurface:
        return RasterSurface(s.source, frame, s.grid, tuple(tile(ref) for ref in s.tiles))

    terrain = Terrain(restore(recipe.regional), tuple(Patch(a, b, restore(s)) for a, b, s in recipe.patches))
    if _manifest(terrain) != entry.survey_manifest:
        raise ValueError("Workspace terrain evidence mismatch")

    def edge(name: str | None, ref: RevisionRef | None) -> str | RevisionRef:
        if name is not None and ref is None:
            return name
        if ref is not None and name is None:
            return ref
        raise ValueError("Invalid dependency binding")

    consumers = tuple(Consumer(name, tuple(edge(*i) for i in inputs)) for name, inputs in recipe.edges)
    return terrain, recipe, consumers
