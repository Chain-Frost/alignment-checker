# Independent finite screening

For [ADR 0012](adr/0012-independent-assessor.md), give
`assessment.reassess` a nonempty set of unique candidate revisions.
The caller supplies an independent resolver that computes fresh effective
rule outcomes and intervals from immutable inputs. It must preserve original
rules, departures, approvals, lock residuals, units and spatial coverage in
the source assessment. The scan is a comparison view over those records.
Do not pass a proxy score or reuse a solver's feasibility flag.

Pin a single basis revision covering scenario, rates, stage, case, required
fidelity, applicable hard rules and objective definitions. A price change
requires a new basis even for identical geometry. Evaluate applicability
before fixing the common rule inventory. Missing, unverified or inapplicable
evidence for a required rule blocks eligibility. Proven failure takes
precedence. Supply all objective intervals in order or omit the whole vector
when valuation is unavailable. Incompatible results raise an error. Objective
bounds use finite binary64 values. Keep exact ledger amounts upstream and
round bounds outward when converting quantities that cannot be represented.

A dominates B only when A's worst value is at least as good as B's best
on every objective and strictly better on at least one. Equal vectors
survive together. This conservative comparison ignores correlation.
Frontier updates take O(n² d) worst-case work for n alternatives and d
objectives. Keep this method for finite shortlists. Record the environment,
basis, seed, actual order, budget and completed evidence. With a seed, sort
project-local candidate identifiers and shuffle via Python 3.14 Random.
Elapsed seconds vary. Calls complete atomically, with cancellation between
calls and budget exhaustion checked first. Evaluator exceptions propagate.

The [six-path control](../tests/test_assessment.py) scores the feasible
offset 2 m, level 1 m path at 4. The cheaper centreline intersects a
0.2 m wide exclusion between integer sampling stations. Exhausting a list
proves a result only for that list. A truncated front describes the assessed
subset. No continuous optimum or representative engineering qualification
follows from this example.
