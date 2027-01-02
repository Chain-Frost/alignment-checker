# Edit culvert inputs for a crossing search

Use the [synthetic culvert parameters file](../examples/culverts.toml)
with a [crossing study](CROSSING_SEARCH.md). Install the development
extras to run the worked verification. The file applies to the
existing straight-road, toe-to-toe culvert screen.

```python
from pathlib import Path

from alignment_checker.crossing_search import search_crossings
from alignment_checker.culvert_parameters import load_culvert_parameters

study = load_culvert_parameters(Path("project/culverts.toml"), base_study)
results = search_crossings(study, grade_choices)
```

Pin `project`, `base_id` and `base_revision` to the study you are
modifying. Issue a new destination study ID or revision for each input
set. Supply layouts and supplementary site levels issued for that
design basis. Reissue layout revisions when geometry or catalogue
inputs change, and match each supplementary level to the revised
layout. For an external hydraulic case, supply the reviewed evidence
for the exact generated alternative and boundary case. The search
validates those bindings when it uses the evidence. The study retains
its original survey, inventory, formation, stage and profile limits.

| Section | Editable inputs |
|---|---|
| `geometry` | Inlet side, downward toe recesses in metres, signed station change per metre of left offset, signed crossfall in rise/run, and absolute position/angle tolerances in metres/radians. |
| `items` | Versioned pipe or box arrangements, whole internal span/rise in millimetres, Manning roughness, identical barrel count, two rate scopes and the crown criterion ID. For pipes use the diameter for both dimensions. |
| `crown_rules` | Hard minimum from the internal crown to subgrade in metres, including the approved wall or roof thickness and required cover. Supply the authority, document, edition, clause, derivation and approval for each rule. |
| `rates` | CAPEX rates in the base book's currency and price basis for the study's construction stage. Use `m` for length per barrel and `count` for one fixed charge per arrangement. List the accounting inclusions and versioned source for each scope. |

Each item’s installation and fixed scopes need matching rates. Enter a
single nonnegative TOML number for an exact rate or a table of ordered
bounds such as `{ low = 90.5, central = 100, high = 110.5 }`.
Rate amounts are read as decimals. The bulk fill rate and any unrelated
rates remain in the base book. Issue a new book reference and a new
source reference for each changed rate. Keep culvert and fill accounting
inclusions consistent to avoid double counting.

To update an approved minimum headwater freeboard, optionally add
`[hydraulics]` with its new `id` and `revision`, then add one or more
`[[hydraulics.freeboard_rules]]` entries. Identify each existing rule by
`event_id`, `event_revision`, `case_id`, `case_revision`, `target_id`
and `target_revision`. Supply the amended criterion's `id`,
`revision`, `minimum_freeboard_m` and `source`. The loader applies
the criterion to the exact event and case and its matching flow
requirements. Discharge, tailwater, their evidence and external model
requirements retain their existing basis.

Use new item or invert policy revisions for changed inputs, and new rule
revisions and approval references when limits change. The source fields
record project-issued evidence for the supplied values. The loader
checks consistency against the base study. Project governance controls
the values and approval records. The catalogue and screening methods
retain their existing applicability and validation requirements.

Run the synthetic controls with
`python -m pytest -q tests/test_culvert_parameters.py`.
