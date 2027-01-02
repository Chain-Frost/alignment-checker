"""Integrated workspace rollback, dependency continuity, export and replay."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from alignment_checker import workspace
from alignment_checker.incremental import Consumer
from alignment_checker.review import Patch, Terrain, Window
from alignment_checker.review_demo import road
from alignment_checker.terrain_formation import resolve_reaches
from alignment_checker.workspace import ProjectWorkspace
from alignment_checker.workspace_demo import _formation, _surface  # pyright: ignore[reportPrivateUsage]


def _create(tmp_path: Path) -> ProjectWorkspace:
    geometry = road()
    t = Terrain(_surface())
    plan = replace(
        _formation(geometry.profile.level_model),
        start_m=24000,
        end_m=27000,
        sample_stations_m=tuple(range(24000, 27001, 250)),
        split_stations_m=(),
    )
    (old,) = resolve_reaches(geometry, t, plan)
    ws = ProjectWorkspace(tmp_path / "review.sqlite")
    ws.initialise(
        "base",
        geometry,
        t,
        plan,
        author="A",
        reason="fixed route",
        consumers=(
            Consumer("link", (old.owner,)),
            Consumer("cost", ("link",)),
            Consumer("road", (geometry.profile.alignment,)),
        ),
    )
    return ws


def test_survive_split_and_restart(tmp_path: Path) -> None:
    """A revised owner must still trigger the same downstream tasks in the following stage."""
    ws = _create(tmp_path)
    initial = ws.read()
    t = initial.terrain.refine(Patch(24250, 26750, _surface(detailed=True)))
    w = Window(24000, 27000)
    survey = ws.update("survey", base_revision="base", terrain=t, window=w, author="B", reason="replacement")
    assert len(survey.result.entries) == 3
    assert len(survey.result.removed) == 1
    assert survey.result.affected == ("link", "cost")
    reopened = ProjectWorkspace(ws.book.path)
    assert reopened.read().result.consumers == survey.result.consumers
    grade = reopened.update(
        "grade",
        base_revision="survey",
        geometry=road(lowered=True),
        window=replace(w, editable=((24000, 27000),)),
        author="C",
        reason="local grade",
    )
    assert set(grade.result.affected) == {"link", "cost", "road"}
    assert grade.result.affected.index("link") < grade.result.affected.index("cost")
    assert ws.read().revision == "grade"
    assert ws.read("base").result.volumes == initial.result.volumes
    assert ws.read("survey").result.volumes == survey.result.volumes
    with closing(sqlite3.connect(ws.book.path)) as db:
        assert db.execute("SELECT count(*) FROM workspace_tiles").fetchone() == (2,)


def test_incomplete_and_stale_inputs(tmp_path: Path) -> None:
    """No alternate writer may bypass the formation gate, including on a reopened file."""
    ws = _create(tmp_path)
    stage = ws.read()
    w = Window(24000, 27000)
    bad = stage.terrain.refine(Patch(24000, 27000, _surface(detailed=True, gap=True)))
    preview = ws.preview(base_revision="base", window=w, terrain=bad)
    assert preview.unresolved
    assert preview.result.volumes is None
    with pytest.raises(ValueError, match="Unresolved formation"):
        ws.update("bad", base_revision="base", terrain=bad, window=w, author="A", reason="gap")
    with pytest.raises(ValueError, match="Use ProjectWorkspace"):
        ws.book.adopt(
            "bypass",
            base_revision="base",
            proposal=stage.geometry,
            before=stage.terrain,
            after=stage.terrain,
            window=w,
            pairs=((24000, 24000), (27000, 27000)),
            offsets=(0,),
            author="B",
            reason="invalid",
        )
    assert ws.book.history() == ("base",)
    with closing(sqlite3.connect(ws.book.path)) as db, db:
        assert db.execute("SELECT count(*) FROM workspace_tiles").fetchone() == (1,)
        db.execute("UPDATE workspace_tiles SET z=zeroblob(length(z))")
    with pytest.raises(ValueError, match="terrain evidence mismatch"):
        ProjectWorkspace(ws.book.path).read()


def test_export_is_complete_or_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed GIS write leaves no partial review and a retry preserves earlier output."""
    ws = _create(tmp_path)
    target = tmp_path / "export"

    def fail(*args: object) -> None:
        raise OSError("fixture disk full")

    with monkeypatch.context() as patch:
        patch.setattr(workspace, "write_review_gis", fail)
        with pytest.raises(OSError, match="fixture disk"):
            ws.export(target)
        assert not target.exists()
    ws.export(target)
    assert (target / "gis" / "review.gpkg").is_file()
    assert "base" in (target / "review.html").read_text(encoding="utf-8")
    payload = json.loads((target / "quantities.json").read_text(encoding="utf-8"))
    assert payload["reaches"][0]["start_m"] == 24000
    assert payload["reaches"][0]["end_m"] == 27000
    with pytest.raises(FileExistsError):
        ws.export(target)


def test_metadata_integrity(tmp_path: Path) -> None:
    """Detect a valid JSON decision edit on cached, standalone and export reads."""
    ws = _create(tmp_path)
    with closing(sqlite3.connect(ws.book.path)) as db, db:
        data = json.loads(db.execute("SELECT payload FROM revisions").fetchone()[0])
        data["reason"] = "revised without adoption"
        db.execute("UPDATE revisions SET payload=?", (json.dumps(data),))
    with pytest.raises(ValueError, match="decision record"):
        ws.book.read()
    with pytest.raises(ValueError, match="decision record"):
        ws.read()
    with pytest.raises(ValueError, match="decision record"):
        ws.export(tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_reach_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Swapping two reach measurements cannot pass on identical aggregate totals."""
    ws = _create(tmp_path)
    terrain = ws.read().terrain.refine(Patch(24250, 26750, _surface(detailed=True)))
    stage = ws.update(
        "survey", base_revision="base", terrain=terrain, window=Window(24000, 27000), author="B", reason="survey"
    )
    first, middle, last = stage.result.entries
    entries = (
        replace(first, assessment=middle.assessment),
        replace(middle, assessment=first.assessment),
        last,
    )

    def drift(*args: object) -> workspace.Stage:
        return replace(stage, result=replace(stage.result, entries=entries))

    monkeypatch.setattr(workspace, "_assess", drift)
    with pytest.raises(ValueError, match="Replayed quantities"):
        ProjectWorkspace(ws.book.path).read()


def test_equal_volume_does_not_authorise_relocated_alignment(tmp_path: Path) -> None:
    """Reject a 1 m translation over flat ground even though all quantities would match."""
    ws = _create(tmp_path)
    with closing(sqlite3.connect(ws.book.path)) as db, db:
        data = json.loads(db.execute("SELECT payload FROM revisions").fetchone()[0])
        data["geometry"]["plan"]["elements"][0]["north_m"] = 1
        db.execute("UPDATE revisions SET payload=?", (json.dumps(data),))
    with pytest.raises(ValueError, match="alignment identity"):
        ProjectWorkspace(ws.book.path).read()
