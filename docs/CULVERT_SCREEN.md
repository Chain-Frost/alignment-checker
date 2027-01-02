# Known-flow culvert comparison

Install `python -m pip install -e ".[culverts]"` for the optional adapter.
Use `.[dev]` and run `python -m pytest -q tests/test_culvert_screen.py`
to reproduce the [complete two-event example](../tests/test_culvert_screen.py).
The base installation does not need a hydraulic solver.

1. Use the [drainage inventory](WATERWAYS.md) to identify the crossing.
   Record the occurrence, fixed profile and formation in `CrossingLevels`.
   Supply surveyed or designed minimum RLs at each applicable reference,
   including the lowest potential overflow crest (`overflow_crest`). Do
   not substitute a centreline grade for a verge, traffic lane or subgrade.
2. Supply all required `DesignFlow` cases. Each revision must identify the
   event, hydrology and boundary assumptions including any climate or
   blockage scenario. Supply Q in m³/s and downstream **water elevation**
   in metres on the invert datum. Catchment area alone cannot supply Q.
   Use approved regional methods within their limits or import hydrological
   model results. Check coverage and event completeness independently.
3. Resolve applicable authority and client criteria for each case before
   calculation. Each hard minimum names `<reference>.headwater_freeboard`
   in metres and identifies its source, edition, clause and approval.
   Supply multiple minima where appropriate. A missing approval or named
   level cannot grant a pass. Reusing one rule revision with a different
   threshold is invalid.
4. Provide a revisioned `CulvertOption` per arrangement. Use
   [Ryan Crossings](https://github.com/Chain-Frost/ryan-crossings)
   definitions, with barrel dimensions in mm, lengths and invert RLs in m.
   Confirm inlet, material, roughness, quantity and outlet assumptions.
   `screen_culverts(levels, flows, options)` uses its adapter to call
   [Ryan Culverts](https://github.com/Chain-Frost/ryan-culverts)
   via `culvert_solver.solve_crossing_hydraulics` for every combination.
5. Inspect every option and event. Inspect `result.hydraulic_result` for
   headwater RL, individual barrel control, velocities and warnings.
   Actual freeboard = reference RL − headwater RL. Residual margin =
   actual freeboard − required minimum. An exact zero margin passes
   an inclusive limit on the supplied values. Round only for display.
   The comparison does not bound solver or input uncertainty.

## Reproducible synthetic comparison

One concrete pipe, square-edge headwall, length 40 m, invert RLs 10.0
and 9.5 m, Manning n 0.013, tailwater RL 9.9 m, overflow crest RL 12 m.
The fictitious edge RL 11.75 m and subgrade RL 11.50 m require respectively
0.50 m and 0.25 m of clearance in both events. Each gives a maximum
headwater RL of 11.25 m. Values below are rounded to millimetres.

| Diameter (mm) | Headwater at 1 m³/s | Headwater at 2 m³/s | Both events |
|---:|---:|---:|---|
|900|10.925|11.887|Fail|
|1200|10.767|11.210|Pass|
|1500|10.693|11.042|Pass|

Changing the second event's subgrade minimum to 0.40 m lowers the governing
RL to 11.10 m. Only the 1500 mm option remains eligible in this catalogue.
These values illustrate client rules and do not prescribe design limits.

## Boundaries

All options share one fixed road and survey. Reissue inputs when either
changes. The caller owns the event list and rule applicability. An omitted
event cannot be discovered from flows alone. Solver notices, warnings,
unresolved status, missing crest or reaching the crest prevent acceptance.
An upstream result at the culvert is not the water level over an entire
floodplain. Check afflux against a matched baseline, structural cover,
debris, erosion, independent relief paths, upstream storage and overtopping
separately. Use a coupled model where necessary. No automatic conversion to
reviewed [peak evidence](HYDRAULIC_SCREEN.md) or cost ranking is authorised
by this screen. Keep #14 open for representative and native checks.

For example, assign the three options fictitious installed costs of
AUD 1,000, 2,000 and 3,000. Filtering for passes before comparing price
selects the 1200 mm option in the first case and the 1500 mm option
in the second. The cheapest option fails in both cases.

The fixture uses the solver's square-edge headwall inlet selection.
Check the actual inlet coefficient selection in the barrel results.
A case name alone does not model physical blockage. The example uses
unobstructed barrels. Supply separately justified effective geometry
within solver applicability or seek a separate hydraulic assessment.
Do not reduce the design discharge to simulate obstruction.
