# Review one section of a longer road

A new survey can change quantities on a road where the route is already fixed.
Start with an unchanged design. Then test any design alternatives against the
same finer ground. This separates the effect of better information from the
effect of moving the road.

Use Python 3.14 and install `python -m pip install ".[review,mcp,plan]"`.
The core package remains independent of the optional interfaces.

## Inspect the reproducible 60 km control

```python
from alignment_checker.review_demo import demo

corridor = demo(whole=True)
survey_only = demo(fixed=True)
combined = demo()
missing = demo(fixed=True, gap=True)
print(survey_only.at(25_500))
print(combined.critical(3))
assert missing.at(25_500).delta_m is None
```

The parent is an eastbound tangent in a synthetic local metre frame. The
review covers 24,000–27,000 m and shows 500 m of context on each side.
At 25,500 m the synthetic regional surface is at 94 m and the survey at
96 m. A 105 m subgrade gives 11 m then 9 m of fill depth. Four parabolas
lower the central subgrade to 102 m, giving 6 m of fill depth. The 5 m
combined reduction contains 2 m from the survey and 3 m from the design.
These are centreline differences, with no volume or cost inference.

- [Plot and interrogate the results offline](REVIEW_PLOTS.md)
- [Export paired locations and styles to QGIS](REVIEW_GIS.md)
- [Query a supplied review from an MCP client](REVIEW_MCP.md)

## Repeat a stage or unlock part of the road

```python
from alignment_checker.review import Dependency, Patch, Terrain, Window, compare, reassess
from alignment_checker.review_demo import road, terrain

parent = road()
coarse = Terrain(terrain())
survey = terrain(detailed=True)
first = coarse.refine(Patch(24_000, 25_500, survey))
second = first.refine(Patch(25_500, 27_000, survey))
window = Window(24_000, 27_000, context_m=500)
pairs = tuple((s, s) for s in range(23_500, 27_501, 100))
offsets = tuple(range(-50, 51, 10))
fixed = compare("Survey update", window, parent, parent, coarse, second, pairs, offsets)

editable = Window(24_000, 27_000, 500, ((24_000, 27_000),))
alternative = compare("Profile only", editable, parent, road(lowered=True),
                      second, second, pairs, offsets)
assert alternative.at(25_500).delta_m == -3
consumers = (
    Dependency("west cut", ((1000, 1800),)),
    Dependency("creek", ((25_400, 25_700),)),
    Dependency("project haul"),
)
assert reassess(window, first, second, consumers) == ("creek", "project haul")
```

Use a new immutable assignment for each stage. Retain source revisions,
acquisition evidence and checksums in the parent project. Use the same
materialised surface object when possible. Conflicting copies of one
terrain revision are rejected. Replacing an exact patch extent is supported.
Interior overlaps are rejected. At a shared endpoint the downstream patch
owns the sample. Explicitly include every relevant boundary in the sample
pairs. A survey applies to the whole native section at the assigned baseline
distance. Coverage beyond the survey or across a missing cell stays unknown.
There is no feathering, extrapolation or fallback to coarse ground.
Resolution is grid spacing, not accuracy. Check survey differences and
vertical control at seams before adopting a revision.

Window limits, context and edit permission are independent. Context is
clipped to the parent domain and excluded from ranking. An empty editable
tuple locks the full alignment. Supply multiple separated open intervals to
protect an intervening fixed reach. Each changed partition must be split at
editable boundaries. Unchanged elements outside those intervals are checked
by exact definitions including IDs, allowing downstream distance translation.
Changed geometry needs a separate alignment revision. Tie-in position, bearing,
level and grade must match exactly, with no implicit engineering tolerance.
Equivalent geometry with different segmentation or round-off can be rejected.
This is a conservative comparison gate. It never edits the parent, chooses
an alternative, or certifies curvature, formation or other engineering rules.

Supply strictly increasing pairs of canonical horizontal ground distances.
Identical plans require identity pairs. For different paths, use reviewed
feature matches or `projected_pairs` with explicit tolerances and a maximum
separation. Ties and non-monotone projections require manual resolution.
Inspect both XY positions. Native left-positive sections sample each path
independently. The comparison does not assume the same physical transect.
Use the existing station map to resolve repeated display labels first.

Select the sampling density independently of raster spacing. Include geometry
events and local extrema explicitly. Critical rows rank absolute changes at
known pairs only. Inspect missing data separately. Supply every local and
transitive influence interval to `reassess`, including off-site consequences,
or leave a consumer global. Recompute affected earthworks, drainage,
constraints, haul and rankings with their respective assessors before adoption.
The returned names are a work list, not a cache or automatic requalification.

## Acceptance

Run `python -m pytest -q tests/test_review*.py` in a shell with glob expansion
or `python -m pytest -q -k review`. The synthetic control compares all 41
local rows with the corresponding rows of the 601-point corridor, checks
locked and missing-data cases and uses exact centreline witnesses. Target
desktop and representative survey checks are tracked in issue #111.
