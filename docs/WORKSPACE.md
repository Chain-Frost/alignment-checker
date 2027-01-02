# Refine one section of a project

Install the review extra with Python 3.14 (`python -m pip install ".[review]"`).
Run this example in an empty working directory. It creates a synthetic 60 km
road, replaces the terrain between 24 and 27 km, then lowers the profile there.

```python
from pathlib import Path

from alignment_checker.workspace import ProjectWorkspace
from alignment_checker.workspace_demo import demo

path = Path("road.sqlite")
example = demo(path)
ws = ProjectWorkspace(path)
for revision in ws.book.history():
    stage = ws.read(revision)
    print(revision, len(stage.result.recomputed), len(stage.result.reused))
    print(stage.result.volumes)
assert example.missing.result.volumes is None
ws.export(Path("grade-review"), "grade")
```

Open `grade-review/review.html` for the edited window or load
`grade-review/gis/review.gpkg` in [QGIS](REVIEW_GIS.md).
Inspect `quantities.json` for the **whole assessed extent**, reach bounds,
source revisions, quantities by material and layer, and downstream tasks.
The grade review compares against the surveyed parent. Export the survey
revision to a different directory to isolate the ground change.

| Revision | Ground at 25+500 (m) | Formation (m) | Gross fill (m³) | Recomputed | Reused |
| --- | ---: | ---: | ---: | ---: | ---: |
| regional | 100 | 105 | 5,850,000.00 | 61 | 0 |
| survey | 101 | 105 | 5,804,534.72 | 4 | 57 |
| grade | 101 | 102 | 5,702,444.44 | 4 | 57 |

The separate 0.25 m layer is 105,000 m³ throughout. The control uses
average end areas at 250 m spacing with a 7 m platform and asymmetric
batters. These are synthetic screening inputs. Choose spacing and verify
convergence for the project. A finer terrain grid alone does not refine
longitudinal integration.

## Use project inputs

1. Prepare the pinned alignment, regional terrain, [formation plan](TERRAIN_FORMATION.md)
   and [downstream dependencies](INCREMENTAL.md). Call
   `ws.initialise("regional", geometry, terrain, plan, author=author, reason=reason, consumers=consumers)`
   in a new database. Store the database with project data. It includes raster
   values and masks. Use a consistent SQLite backup.
2. Read the parent with `base = ws.read("regional")`. Define
   `window = Window(24000, 27000)` and
   `updated = base.terrain.refine(Patch(24000, 27000, survey_raster))`
   using `Window` and `Patch` from `alignment_checker.review`. Use common
   ground metres, coordinates and vertical datum. See [section locks](SECTION_WORKFLOW.md).
3. Inspect `ws.preview(base_revision=base.revision, window=window, terrain=updated)`.
   A missing selected survey value leaves unresolved evidence and withholds
   totals. Inspect `stage.unresolved` before adoption. No regional surface
   silently fills a hole in the selected survey.
4. Save with `ws.update("survey", base_revision=base.revision, window=window, terrain=updated, author=author, reason=reason)`.
   Repeat against the surveyed parent with `geometry=candidate` to evaluate
   a [local profile](LOCAL_VERTICAL.md). A horizontal edit requires explicit
   corresponding station pairs. Changed stationing, length or formation plan
   requires a new baseline.
5. Inspect `stage.result.affected` and rerun those consumers in order.
   Haul, drainage, cost and ranking remain separate calculations.
   Confirm constraints, tie-ins and off-section effects before any design decision.

The workspace reassesses the composed edit inside the adoption transaction.
Unresolved quantities prevent adoption. A cold read replays the saved
calculation and checks totals and ordered reach quantities, including owner,
extent and terrain revision. Each decision is checked against a stored digest.
These checks detect accidental changes. They do not authenticate the database.
Pre-merge prototype books without decision pins and version 1 workspaces
lack this evidence. Keep originals for audit and rebuild from reviewed inputs
in a new workspace. Do not infer historic reach quantities from totals.
Within a session unchanged reaches can reuse evidence. Repartitioning transfers
dependencies to overlapping successors. Run `python -m pytest tests/test_workspace_demo.py`
to compare each update against a full calculation. Track field checks in
[issue #129](https://github.com/Chain-Frost/alignment-checker/issues/129).
