# Adopt a road section and retain the review evidence

Use a local SQLite revision book on a filesystem supporting hard links.
Only one designer writes at a time. Designers can prepare independent
proposals concurrently against the same immutable starting road.

## Hold the design fixed as better survey arrives

Install `python -m pip install ".[review,plan,mcp]"` with Python 3.14.
Run in a fresh directory. The [synthetic control](REVIEW.md) uses canonical
horizontal ground metres, a 60 km parent and a 3 km survey update.

```python
from dataclasses import replace
from pathlib import Path

from alignment_checker.review import Patch, Terrain, Window
from alignment_checker.review_demo import road, terrain
from alignment_checker.review_html import review_html
from alignment_checker.revision_book import RevisionBook
from alignment_checker.survey_review import Maturity, investigate, maturity_map, priority

parent = road()
regional = Terrain(terrain())
updated = regional.refine(Patch(24000, 27000, terrain(detailed=True)))
book = RevisionBook(Path("road.sqlite"))
book.initialise("original", parent, regional, "Designer", "Preferred route")
window = Window(24000, 27000, 500)
pairs = tuple((s, s) for s in range(23500, 27501, 100))
offsets = tuple(range(-50, 51, 10))
survey = book.adopt(
    "survey-1",
    base_revision="original",
    proposal=parent,
    before=regional,
    after=updated,
    window=window,
    pairs=pairs,
    offsets=offsets,
    author="Survey lead",
    reason="Replace regional ground within survey limits",
)
view_id = book.bookmark("survey-1", 25500, "Reviewer", "Check creek level before releasing profile")
```

The survey-only stage retains the original geometry. Before adopting any design,
compare ground at the same physical XY. The two thresholds below are synthetic
examples. Supply project-approved investigation thresholds and maturity labels.

```python
observations = investigate(
    parent,
    updated,
    Window(0, 60000),
    tuple(range(0, 60001, 100)),
    offsets,
    (Maturity(0, 24000, "Fixed"), Maturity(24000, 27000, "Under review"), Maturity(27000, 60000, "Fixed")),
    max_difference_m=1,
    max_spacing_m=20,
)
print(priority(observations)[:1])
maturity_map(observations).savefig("survey-status.svg")
```

The scan inserts stage limits and survey seams into the supplied sample set.
Adjacent patches are compared with each other and with regional terrain
at their common boundary. The downstream patch owns the point. At each
station the comparison covers the requested native offsets. Retain signed
deltas, missing support and the source accuracy declaration independently.
Priority puts missing support first, then orders by the largest available
absolute discrepancy. A flag requests investigation. An absence of flags
cannot establish continuous coverage or engineering compliance.

## Adopt a reviewed profile and reopen an earlier decision

```python
design = book.adopt(
    "profile-1",
    base_revision="survey-1",
    proposal=road(lowered=True),
    before=updated,
    after=updated,
    window=replace(window, editable=((24000, 27000),)),
    pairs=pairs,
    offsets=offsets,
    author="Designer",
    reason="Lower profile between retained tie-ins",
)
view = book.reopen(view_id)
assert view.review.at(view.s_m).delta_m == -2
assert design.review.at(25500).delta_m == -3
with Path("saved-view.html").open("x", encoding="utf-8") as output:
    output.write(review_html(view.review, initial_s_m=view.s_m, comment=view.comment))
```

Adoption creates a screening revision. Geometry and sampled evidence are
persisted with the parent, proposal origin, author, time and reason. Keep the
external survey files and the review basis. The database records tile and
source identities and content digests, including invalid cells. Reusing a
historical identity with different content is rejected. Use `book.history()`
and `book.read("survey-1")` to retrieve earlier decisions. Back up a closed
book. Use a trusted local workspace. The file is not a multi-host service.

Changes to assigned survey intervals must be reviewed across their complete
extent. Regional replacement requires whole-corridor review. Reassign survey
limits separately before allowing station remapping. For concurrent designs
the book can combine separated intervals on unchanged distance axes and
terrain. It rechecks the combined proposal against the current parent.
Overlapping or touching edits, changed survey assignments and station
remapping since the proposal started require a fresh comparison. A failed
write rolls back. Retry a busy database after checking the latest revision.
Preserve plan and profile element IDs outside edits and split changed
partitions at edit limits.

## Continue the assessment

- [Recalculate affected earthworks and identify downstream work](INCREMENTAL.md).
  Supply current resolved sections and dependencies. Run affected drainage,
  haul, costing and ranking checks before engineering acceptance.
- [Inspect matched locations in QGIS and via MCP](DESKTOP.md).
- [Export and inspect formation and ground meshes](REVIEW_MESH.md).

For regression checks run `python -m pytest -qs tests/test_review_scale.py`
and the complete development suite. The timed control verifies all local rows
against the full corridor and checks that the local HTML payload is smaller.
The runtime is observational. Native desktop acceptance is tracked in #111.

New books pin each complete decision record. Reads reject missing or changed
records, including legacy entries without a decision digest. Preserve legacy
files and reconstruct from the reviewed source inputs in a new book. A local
digest provides an integrity check only. See [workspace replay](WORKSPACE.md).
