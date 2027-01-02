# Project scalar criteria

Issue #3 implements the inclusive comparison family of [ADR 0003](adr/0003-rule-contract.md).
An engineer supplies the complete versioned DesignBasis and validates approvals
against the project authority register. The Python constructor is the ingestion
boundary. Identifiers link to external evidence and do not authenticate signatures.
The source edition includes applicable amendments. No standards ship with the package.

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
