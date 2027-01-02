# Compare culverts and floodways at a crossing

HYD-13 compares the configured culvert catalogue and floodway designs on
one fixed grade and one registered road crossing. It computes the culvert
geometry, quantities, cover screening and mandatory hydraulic checks through
the [crossing search](CROSSING_SEARCH.md). It applies the
[floodway limits](FLOODWAY_PARAMETERS.md) to reviewed external model
outputs for the exact road geometry, terrain, formation and operating stage.

1. Start with the complete single-site crossing inventory, the supplied
   [culvert parameters](CULVERT_PARAMETERS.md) and a current `GradeChoice`.
   Retain the independent culvert event and case register. Supply every
   applicable design discharge and tailwater level with the existing provenance.
2. Supply an independent `FloodwayEvent` for each mandatory culvert case.
   Use the culvert case revision as the floodway event reference. Supply the
   same design discharge (m³/s) and downstream RL (m on the declared datum).
   Include every approved floodway limit in that inventory. Each configured
   floodway must carry those same cases and limits and cover the recorded
   crossing. Each design needs current `FloodwayResult` and `FloodwayReview`
   records. When recording the approval, bind each review to the site
   and resolved formation supplied to the reviewer, the full stage revision
   and the modelled road crossfall. The external review covers the exact
   modelled design, boundary conditions, datum, event and spatial coverage,
   and any scenario-specific conditions attached to the case revision.
3. Issue one comparable CAPEX scope. The culvert costs cover installed
   barrel length, fixed work and bulk fill. Define the floodway's approved
   road and crossing cost quantities in a `FixedPlan` with the current
   floodway option as the plan revision, the current profile as its scenario
   and the common CAPEX scope as its scope evidence. Include every changed
   road work within that scope. Supply all required rates in the shared
   rate book and check the project-issued quantity inventories for equivalent
   coverage. The selector values the declared charges and relies on this
   scope evidence for completeness.

```python
from alignment_checker.crossing_selection import (
    BoundFloodwayReview,
    FloodwayCandidate,
    FloodwayReviewBasis,
    select_crossing,
)

# Capture these inputs at independent review.
review_basis = FloodwayReviewBasis(reviewed_scope, reviewed_crossing, reviewed_stage, reviewed_crossfall)
bound_reviews = tuple(BoundFloodwayReview(review, review_basis) for review in reviews)
floodways = (FloodwayCandidate(design, results, bound_reviews, floodway_cost_plan),)
decision = select_crossing(
    study,
    grade,
    floodway_events,
    floodways,
    assessment_date,
    cost_scope=capex_scope,
    models=reviewed_culvert_cases,
)
```

Inspect `alternatives` for hard failures, missing checks, unresolved site
geometry and unpriced work. `contenders` contains the passing, priced rows
whose low cost is at or below the lowest high cost. A single contender
becomes `selected` only after every listed row is decided. Review all
contenders when cost ranges touch or overlap, including exact ties. An
unverified alternative leaves the selection open even when other
alternatives have complete evidence. A proven hard failure remains a failure
when another check on that option is missing.

Run `python -m pytest -q tests/test_crossing_selection.py` from the
development environment. The synthetic two-case control fixes a 100 m
flat grade with a 50 m crossing. The box has 8 m of barrel at AUD 150/m,
AUD 500 fixed works and 600 m³ of bulk fill at AUD 1/m³, for AUD 2,300.
The lower-priced pipe fails the freeboard check. Reviewed floodway results
meet the exact 0.25 m depth and 1.5 m/s speed limits. The tests compare
floodway costs above, below and equal to the box, overlapping CAPEX bounds,
missing evidence and a reviewed limit breach one representable value above
the specified depth. The crossing search fixture supplies the geometry
consistency tolerances of 1e-9 m and 1e-12 rad.

This is a finite screening comparison for one current grade. Changing the
alignment, formation, terrain, case boundary conditions, design or hydraulic
model requires updated applicable evidence. The selected result is a CAPEX
minimum within the supplied evidence. Use separate assessment for coupled
crossings, alternative profiles, lifecycle costs and native HY-8 or TUFLOW
qualification under #14.
