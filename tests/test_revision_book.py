"""Revision adoption, rollback, persistence and independent concurrent control sections."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Patch, Terrain, Window
from alignment_checker.review_demo import road, terrain
from alignment_checker.revision_book import RevisionBook
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalElement


def _road(key: str) -> AlignmentGeometry:
    parent = road()
    ref = replace(parent.profile.alignment, revision_id=key)
    domain = replace(parent.plan.domain, ref=ref)
    snapshot = replace(parent.project, ref=replace(parent.project.ref, revision_id=key), alignments=(domain,))
    parts: list[VerticalElement] = []
    for name, s in (("west", 0), ("east", 24000)):
        if key == name:
            parts.extend(
                (
                    ParabolicCurve(name + "1", s, s + 750, 105, 0, -0.004),
                    ParabolicCurve(name + "2", s + 750, s + 1500, 103.5, -0.004, 0),
                    ParabolicCurve(name + "3", s + 1500, s + 2250, 102, 0, 0.004),
                    ParabolicCurve(name + "4", s + 2250, s + 3000, 103.5, 0.004, 0),
                )
            )
        else:
            parts.append(GradeLine(name, s, s + 3000, 105, 0))
        parts.append(GradeLine(name + "-fixed", s + 3000, 24000 if s == 0 else 60000, 105, 0))
    return AlignmentGeometry(
        snapshot, replace(parent.plan, domain=domain), replace(parent.profile, alignment=ref, elements=tuple(parts))
    )


def test_concurrent_adoption(tmp_path: Path) -> None:
    """Two designers start at the same revision and lower different reaches by 3 m."""
    book = RevisionBook(tmp_path / "road.sqlite")
    t = Terrain(terrain())
    book.initialise("start", _road("start"), t, "lead", "initial")

    def change(name: str) -> str:
        x = 0 if name == "west" else 24000
        r = book.adopt(
            name + "-adopted",
            base_revision="start",
            proposal=_road(name),
            before=t,
            after=t,
            window=Window(x, x + 3000, 0, ((x, x + 3000),)),
            pairs=tuple((s, s) for s in (x, x + 1500, x + 3000)),
            offsets=(0,),
            author=name,
            reason="reduce fill",
        )
        return r.revision

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(change, ("west", "east"))) == {"east-adopted", "west-adopted"}
    final = book.read()
    assert final.proposed_from == "start"
    assert final.parent == book.history()[1]
    assert len(final.geometry.profile.elements) == 10
    assert len(book.read("start").geometry.profile.elements) == 4
    assert [e.z_start_m for e in final.geometry.profile.elements].count(102) == 2
    with pytest.raises(ValueError, match="Concurrent"):
        change("east")
    assert len(book.history()) == 3
    assert book.read() == final


def test_survey_stage_and_bookmark(tmp_path: Path) -> None:
    """Reopen review notes on an unchanged profile after a later design decision."""
    book = RevisionBook(tmp_path / "road.sqlite")
    t = Terrain(terrain())
    u = t.refine(Patch(24000, 27000, terrain(detailed=True)))
    g = road()
    book.initialise("start", g, t, "lead", "baseline")
    with pytest.raises(FileExistsError):
        book.initialise("again", g, t, "lead", "baseline")
    pairs = ((24000, 24000), (25500, 25500), (27000, 27000))
    w = Window(24000, 27000)
    book.adopt(
        "survey",
        base_revision="start",
        proposal=g,
        before=t,
        after=u,
        window=w,
        pairs=pairs,
        offsets=(0,),
        author="a",
        reason="survey only",
    )
    note = book.bookmark("survey", 25500, "a", "check crossing")
    with pytest.raises(ValueError, match="No sample"):
        book.bookmark("survey", 25001, "a", "wrong location")
    with pytest.raises(ValueError, match="Parent survey"):
        book.adopt(
            "invalid",
            base_revision="survey",
            proposal=g,
            before=t,
            after=t,
            window=w,
            pairs=pairs,
            offsets=(0,),
            author="a",
            reason="wrong source",
        )
    book.adopt(
        "design",
        base_revision="survey",
        proposal=road(lowered=True),
        before=u,
        after=u,
        window=replace(w, editable=((24000, 27000),)),
        pairs=pairs,
        offsets=(0,),
        author="b",
        reason="profile",
    )
    reopened = RevisionBook(book.path)
    assert reopened.history() == ("start", "survey", "design")
    view = reopened.reopen(note)
    assert view.review.at(view.s_m).delta_m == -2
    assert view.comment == "check crossing"
    r = reopened.read().review
    assert r is not None
    assert r.at(25500).delta_m == -3


def test_source_substitution_and_scope(tmp_path: Path) -> None:
    """A replacement tile, hidden patch or corridor-wide revision cannot pass a local review."""
    book = RevisionBook(tmp_path / "road.sqlite")
    g = road()
    t = Terrain(terrain())
    book.initialise("root", g, t, "lead", "test")

    def change(old: Terrain, new: Terrain) -> None:
        book.adopt(
            "next",
            base_revision="root",
            proposal=g,
            before=old,
            after=new,
            window=Window(0, 100),
            pairs=((0, 0), (100, 100)),
            offsets=(0,),
            author="engineer",
            reason="test",
        )

    other = Terrain(replace(t.regional, tiles=terrain(gap=True).tiles))
    with pytest.raises(ValueError, match="Parent survey"):
        change(other, other)
    with pytest.raises(ValueError, match="outside review"):
        change(t, t.refine(Patch(24000, 27000, terrain(detailed=True))))
    with pytest.raises(ValueError, match="whole-corridor"):
        change(t, Terrain(terrain(gap=True)))
    assert book.history() == ("root",)


def test_reusing_old_alignment_identity(tmp_path: Path) -> None:
    """Reject a different design registered under the original identity after an intervening change."""
    book = RevisionBook(tmp_path / "identity.sqlite")
    t = Terrain(terrain())
    g = _road("start")
    book.initialise("start", g, t, "lead", "test")
    w = Window(0, 27000, 0, ((0, 3000), (24000, 27000)))
    samples = tuple((s, s) for s in (0, 1500, 3000, 24000, 25500, 27000))
    book.adopt(
        "east",
        base_revision="start",
        proposal=_road("east"),
        before=t,
        after=t,
        window=w,
        pairs=samples,
        offsets=(0,),
        author="lead",
        reason="first",
    )
    spoof = replace(g, profile=replace(g.profile, elements=_road("west").profile.elements))
    with pytest.raises(ValueError, match="historical alignment"):
        book.adopt(
            "west",
            base_revision="east",
            proposal=spoof,
            before=t,
            after=t,
            window=w,
            pairs=samples,
            offsets=(0,),
            author="lead",
            reason="reused",
        )
    assert book.history() == ("start", "east")


def test_bookmarked_html() -> None:
    """Use the original exact selection and escape a reviewer's text in offline output."""
    from alignment_checker.review_demo import demo
    from alignment_checker.review_html import review_html

    r = demo(fixed=True)
    page = review_html(r, initial_s_m=24000, comment="check <outlet>")
    assert '"initial":5' in page
    assert "check &lt;outlet&gt;" in page
    with pytest.raises(ValueError, match="No sample"):
        review_html(r, initial_s_m=24001)
