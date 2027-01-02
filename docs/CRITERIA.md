# Project scalar criteria

Issue #3 implements the inclusive comparison family of [ADR 0003](adr/0003-rule-contract.md).
An engineer supplies the complete versioned DesignBasis and validates approvals
against the project authority register. The TOML loader and Python constructors
use the same validation. Identifiers link to external evidence and do not authenticate signatures.
The source edition includes applicable amendments. No standards ship with the package.

## Edit a project file

Copy [criteria.toml](../examples/criteria.toml) and edit it in a text editor.
The example is synthetic. Replace the limits, source records and approvals
before project use. Keep the UTF-8 file under version control. Change the
basis revision when any rule, selector, weight, approval or departure changes.
Also revise each changed rule and review departures targeting earlier revisions.

Run this single command from the repository root after installation. It works
in PowerShell and Bash without writing a Python script.

```text
python -m alignment_checker.criteria_check examples/criteria.toml --subject axis --subject-revision 1 --scenario demo --scenario-revision 1 --asset road --stage concept --case normal --as-of 2027-01-01 --chainage-m 120 --design-speed-kmh 80 --height-m 6 --earthwork fill --side left --geology soil --zone floodplain --authority client --require-metric profile.grade.maximum --require-metric batter.fill.minimum
```

The JSON output gives the applicable rules, source approvals, weights,
departures and intersected hard bounds. A null endpoint is open. This command
resolves one context without evaluating a design. Exit code 2 means invalid
arguments or criteria and 3 means file access failed.

| Change to the example request | Signed grade range | Minimum fill H:V |
| --- | --- | --- |
| As written | −6% to +5% | 4 |
| Change station to 200 m | −6% to +8% | 4 |
| Change side to right | −6% to +5% | 2 |
| Change height to 5 m | −6% to +5% | 2 |

### Rules and conditions

Set integer `schema = 1` and string `project`, `id` and `revision`. Each
`[[rules]]` record has its own ID, revision, asset, metric, unit, direction
(`minimum` or `maximum`), numeric limit, severity and source. A source requires
authority, document, edition, clause and derivation. Governing rules require
an approval identifier. Use `hard` for a mandatory bound, `soft` with a
positive weight for a preference, or `soft` without a weight for an advisory.
Use canonical units throughout. Enter 5% as 0.05 in m/m and 4H:1V as 4 in H:V.
Unknown keys are errors. Do not put executable expressions in the file.

Omit `[rules.when]` for a rule applying to the whole asset. Otherwise all
conditions in that table must match. Every matching rule applies independently.
File order never overrides a mandatory restriction.

| Selector | Interpretation |
| --- | --- |
| `min_chainage_m`, `max_chainage_m` | Canonical distance from the alignment origin, before display station equations |
| `min_height_m`, `max_height_m` | Nonnegative height from the approved cut or fill probe |
| `min_design_speed_kmh`, `max_design_speed_kmh` | Project design speed in km/h |
| `side`, `earthwork` | `left` or `right` in increasing station direction, and `cut` or `fill` |
| `geology`, `zone`, `authority` | Exact, case-sensitive project identifiers. The active authority is separate from the rule's source authority. |

Selector bands include the lower endpoint and exclude the upper endpoint.
Hard design limits include both endpoints. Missing data blocks resolution
unless a known mismatch already excludes the rule. This preflight requires
resolved applicability even for preferences and advisory rules. Verify category names
against the project inventory. Supply one resolved classification per field.
For simultaneous authorities or overlapping zones, retain common requirements
as unconditional rules or evaluate each applicable context and require all to
pass. Repeat `--require-metric` for every mandatory metric to catch gaps
where unrelated hard rules still match.

### Scoped departures

Append a separate block for each approved change. This synthetic example
changes only the approach cap to 7% on one day. It cannot relax the independent
8% maximum. Dates are TOML local dates with inclusive endpoints.

```toml
[[departures]]
id = "exception"
revision = "1"
target_id = "approach"
target_revision = "1"
authority = "client"
approval = "fixture"
rationale = "control"
start = 2027-01-01
end = 2027-01-01
replacement = 0.07
revoked = false

[departures.scope]
subject_id = "axis"
subject_revision = "1"
scenario_id = "demo"
scenario_revision = "1"
stage = "concept"
case = "normal"
asset = "road"
```

### Using the resolved register

Call `criteria_io.load_criteria(path)` with a Path, then
`config.resolve(scope, as_of, context, required_metrics=...)` with a
`conditions.Context`. Keep the full file and resolved context with the run.
Pin the station interval, side, probe and classification evidence in the
scenario revision. Recompute applicability for every candidate whose height,
position or other relevant evidence changes.

`criteria_section.assess_batter_side` uses the actual section station, filters
measured segments to the selected side and checks the template criteria
revision. Pass mandatory batter metrics for one orientation at a time.
Check cut and fill separately on a mixed side. The measured segments must
match both the side and the requested orientation. Supply other non-batter
evidence in a revision-bound batch through `additional`. A local grade limit must only be used within its own
domain. Split checks at changes of applicability before evaluating a profile.
Station bands use the exact station. Check both approaches at seams separately.
The existing whole-profile grade search expects uniform limits. The file
reader does not infer ground conditions or establish corridor-wide coverage.

## Evidence and approval

Use one Scope per subject revision, scenario revision, stage, operating case and
asset. The subject must identify the full evaluation domain, including frame,
datum, interval and reference level when relevant. Change its revision when any
of those inputs change. A metric names one physical quantity and method in a
single canonical unit. Supply independently checked, current bounds for that
scope. Resolve conversions and evidence freshness before constructing Observation.
Omit unsupported evidence. Missing evidence or an unknown asset blocks a required
pass. A different known asset excludes the rule. Approval must cover the full rule.

Call DesignBasis.assess with the scope, explicit date and tuple of observations.
Hard bounds intersect. Only an explicitly approved departure by the same
authority can override its target revision, in the same unit and direction.
Both dates are inclusive. Multiple active replacements are invalid. Record the
basis revision with the returned report to reconstruct the complete decision.
Changing rules or approvals requires a new basis revision. Results follow rule
order. Each conflicted metric reports one tightest pair, first in register order
on ties. Assessment takes linear time and storage in rules, departures and observations.

The [synthetic controls](../tests/test_criteria.py) use exact comparisons.
At 90 m a minimum of 100 m fails by 10 m. A scoped 85 m departure passes by
5 m but still conflicts with an independent 80 m maximum. An interval spanning
the limit remains unverified. Soft failures remain visible without changing hard
eligibility. Eligibility covers only the supplied scalar inventory at this scope.
Require the project observation manifest independently. Sequential, relational,
lock, footprint and specialist compliance require their own evaluators.

Status is computed directly from the ordered endpoints and limit. Margins are
binary64 diagnostics. If either difference overflows, the finding retains
its status and evidence and records `margin_overflow` without a margin pair.

## Project Design Criteria Register

Use `alignment_checker.register.ProjectRegister` to prepare a search for one
resolved scope. The following synthetic project permits grades from −6% to
+8% and prefers uphill grades of 4% or less. No values are supplied by default.

```pycon
>>> from datetime import date
>>> from dataclasses import replace
>>> from alignment_checker.contracts import RevisionRef
>>> from alignment_checker.criteria import Bound, Criterion, DesignBasis, Scope, Severity, Source
>>> from alignment_checker.register import ProjectRegister
>>> def ref(name):
...     return RevisionRef("demo", name, "1")
>>> scope = Scope(ref("axis"), ref("scenario"), "concept", "normal", "road")
>>> source = Source("fixture", "synthetic criteria", "1", "A", "example", "test only")
>>> low = Criterion(ref("down"), source, "road", "profile.grade.minimum", "m/m", Bound.MINIMUM, -0.06, Severity.HARD)
>>> high = Criterion(ref("up"), source, "road", "profile.grade.maximum", "m/m", Bound.MAXIMUM, 0.08, Severity.HARD)
>>> target = replace(high, ref=ref("preferred"), severity=Severity.SOFT, limit=0.04)
>>> basis = DesignBasis(ref("basis"), (low, high, target))
>>> register = ProjectRegister(basis, scope, date(2027, 1, 1), ((target.ref, 100.0),))
>>> register.extrema_bounds("profile.grade", "m/m")
(-0.06, 0.08)

```

Pass the returned endpoints to the candidate generator. An absent side is
`None`. Equal endpoints fix the variable. Use `bounds(metric, unit)` for
a single scalar. Use `extrema_bounds(prefix, unit)` for a range applying
everywhere within a domain. Its lower bound applies to the measured minimum
and its upper bound to the measured maximum. This distinguishes a known
violation at one end of a profile from uncertainty in one measurement.

Each weighted soft rule contributes its worst excess in canonical units
times its positive weight. In the example each percentage point above the
target costs one preference point. Unweighted soft rules are advisory.
Record the weights, assessment date, scope and basis in the comparison
revision. Change that revision whenever any of these inputs changes.
A hard failure or missing hard evidence excludes the candidate. A missing
weighted measurement prevents scoring. Inspect `result.report.results` for
the source, observed interval, original and effective margins, and departure.
Preserve these reports with candidate revisions even when no option passes.

### Rechecking the geometry

- [Grade catalogue example](../tests/test_grade_register.py) uses
  `grade_register.search_registered_profiles`. The fixed alignment is the
  subject and each alternative has a distinct level-model revision. Signed
  grades are checked at both ends of every line and parabola, including both
  sides of a grade break. Existing level, absolute grade, rate and lock checks
  still apply. Include all hard rule revisions in the comparison and pass a
  final minimisation objective for preference scoring.
- [Transverse example](../tests/test_batter_register.py) uses
  `batter_register.measure_batters` on the resolved section and template.
  Use `batter.cut` and `batter.fill` with suffixes `.minimum` and `.maximum`
  and unit `H:V`. A ratio of 3 means 3 horizontal to 1 vertical. Increasing
  outward elevation denotes cut orientation and decreasing denotes fill.
  Inspect segment side, slot and endpoints alongside the section station.
  Missing daylight or an unresolved required orientation cannot yield a pass.

Resolve applicability using the approved [section rules](SECTIONS.md) for
each chainage, zone, height band and side. Pin that domain in the scenario
and evidence revisions. Recompute evidence when the geometry changes.
A section result covers its own station only. Do not extend it between
stations or assume that a single sample represents an entire corridor.
Other solvers must consume the bounds and independently assess their own
candidates. Exhausting a catalogue proves only that no listed option passed.

For a mixed register, pass `additional_observations` to the grade search.
This callback receives candidate geometry after the grade screen. Bind each
fresh measurement to that geometry, including the applicable template and
criteria revision. For example, return
`batter_register.profile_batter_observations(register, section, template, evidence=evidence)`
for a designated control section. This binds the batch to the section's own
reference level. For other metrics construct `ProfileObservations` with the
level and design basis revisions used to compute the measurements. Never relabel cached data
with the requested revision. A stale batch supplies no evidence.
The callback cannot replace grade measurements. It must supply at most one
observation per metric. Evaluate multiple independent domains separately
and require all mandatory assessments in the downstream comparison.

## Automatic corridor assessment

Use the GIS and plan extras. The [100 m controls](../tests/test_corridor_criteria.py)
exercise the editable file, a survey replacement, geological boundaries and
a joint search. Run them with
`python -m pytest -q tests/test_corridor_criteria.py tests/test_criteria_zones.py`.

Supply a `corridor_criteria.CorridorCriteria` to the `criteria` keyword of
`joint.search_corridors` or `vertical_opt.optimise_vertical`. Existing callers
without this argument retain their original behaviour. Add a distinct aggregate
rule revision to the comparison scope's required checks. The downstream
assessment still supplies independent footprint, haul and other evidence.
The optimiser supplies this aggregate decision and the native geometry checks.

For a project requiring a grade envelope and minimum cut and fill ratios,
construct the policy with the following project inputs.

```python
policy = CorridorCriteria(
    rule=criteria_check_revision,
    scenario=scenario_revision,
    config=load_criteria(project_file),
    as_of=assessment_date,
    terrain=current_terrain,
    plan_for=resolve_candidate_formation,
    grades=("profile.grade.minimum", "profile.grade.maximum"),
    cut=("batter.cut.minimum",),
    fill=("batter.fill.minimum",),
    design_speed_kmh=design_speed,
    authority=active_authority,
    geology=geology_map,
    zones=planning_map,
)
report = policy.evaluate(candidate_geometry)
```

The formation resolver receives the materialised candidate and returns a
full-length `FormationPlan`. Bind its template to the criteria revision and
each applicable height probe to the candidate level model. The selected
treatment must identify one unambiguous probe on each side. Height is the
magnitude of terrain level minus the crossfall-adjusted reference plane
including the probe's vertical shift. A probe that cannot establish the
measured batter orientation leaves the check unverified. Use the two
orientation inventories for the required extrema. Once the orientation
is established, opposite-orientation batter extrema are inapplicable even
when both sets are unconditional. If either is configured,
an encountered orientation without an inventory blocks eligibility.

Each trial rebuilds sections from the current raster terrain. In addition to
formation, plan, profile and survey boundaries, the checker inserts TOML
chainage boundaries, crest and sag extrema, and centreline polygon contacts.
For a height threshold bracketed by adjacent probe readings, linear interpolation
proposes additional stations at the crossing and within the resulting bands.
The checker samples terrain and resolves the actual section again there.
It never uses an interpolated height as proof of compliance.

At a seam the open reach uses its interior classification and the inward
geometry and survey. The exact point uses `Terrain.at` and the higher-station
geometry, except at the terminal station. A survey owns its closed end unless
another survey begins there. Each `StationCheck` records the measurement
station, approach, source terrain and local rule report. Its context chainage
is the selector station, which can be the open reach's midpoint.

Supply each optional `criteria_zones.CriteriaMap` as a framed coverage polygon
and tuple of named `ZoneClass` polygons. All closed classes at a point must
pass, including combinations of overlapping geology and planning zones.
Missing coverage, unclassified gaps, incompatible frames and
inexact tangent contacts block acceptance. A map describes
the centreline only. Continue to check the actual footprint separately.

A hard failure or unverified trial has no objective score and cannot consume
a final assessment slot. Inspect `VerticalCandidate.criteria_check` for the
findings. The optimiser rebuilds shortlisted candidates independently before
downstream valuation and retains these reports in `VerticalOptimisation.rechecks`.
Weights remain local preference diagnostics. No corridor-wide penalty
aggregation or implicit conversion to cost is assumed.

**Coverage limit.** This is sampled screening. An unbracketed interior
terrain change or a nonlinear threshold crossing can still be missed.
Use project-approved sampling, additional event stations and independent
coverage checks. The optimiser does not prove continuous compliance or
global infeasibility. Revise the comparison basis when the terrain, maps,
formation, criteria, operating inputs or sampling policy changes.

## Configure additional checks

Use [curve refinement](CURVED_CRITERIA.md) for each map that covers arcs
or clothoids. Enable [adaptive sections](ADAPTIVE_CRITERIA.md) on the
corridor policy. Both require project-selected numerical controls.

```python
from dataclasses import replace
from alignment_checker.adaptive_criteria import AdaptiveCriteria
from alignment_checker.criteria_zones import CurveRefinement

curve = CurveRefinement(chord_limit_m, panel_span_m, evaluation_error_m, panel_budget)
adaptive = AdaptiveCriteria(
    max_station_spacing_m=spacing_m,
    interpolation_tolerance_m=tolerance_m,
    max_stations=station_budget,
    max_depth=depth_budget,
)
policy = replace(policy, geology=replace(geology, curve_refinement=curve), adaptive=adaptive)
check = policy.evaluate(geometry)
```

For crossing options, supply [culvert parameters](CULVERT_PARAMETERS.md)
to the crossing search or compare reviewed event results with the
[floodway parameters](FLOODWAY_PARAMETERS.md). Run these checks separately
from the corridor grade and batter assessment.
