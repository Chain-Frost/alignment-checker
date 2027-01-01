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
