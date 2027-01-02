# Bounded material event scheduling

Use `optimise_schedule(graph, plan, facilities, policy, tolerance_t=..., prefix_budget=...)`
to order prescribed flows and conversions. This implements a finite scheduling
control for [#13](https://github.com/Chain-Frost/alignment-checker/issues/13),
using the [conversion sequence audit](CONVERSIONS.md) and
[ADRs 0011](adr/0011-materials-haul-and-cost.md) and [0012](adr/0012-independent-assessor.md).

| Project input | Interpretation |
| --- | --- |
| `HaulGraphRevision`, `HaulPlan`, and `ConversionFacility` records | Pin chronological stages, quantities in dry tonnes, material and state, production, consumption, opening and closing balances, paths, access, recipe approvals and capacities. |
| `SchedulePolicy` revision, tick unit and `ScheduleEvent` entries | Provide one timing record for each exact event revision. Supply a positive whole duration in a common project-defined unit and a nonnegative whole completion weight. Use zero for an event with no direct objective contribution. |
| `SchedulePolicy.precedence` | Each pair gives a required earlier event followed by a required later one. The plan's stage order is fixed. Encode required portions of any existing event order as precedence here. The solver replaces the plan's submitted event order. |
| `tolerance_t`, `prefix_budget`, optional cancellation | Supply an absolute dry-tonne audit tolerance and positive prefix cap. Cancellation is polled between prefixes. |

The project supplies the approval and source for times, weights, precedence
and all physical inputs. The model treats events as serial and
nonpreemptive, with no idle time inside each stage. It minimises the sum
of each event's stage-relative completion time multiplied by its weight.
Scores are evaluated exactly in weighted ticks. If scores tie, the first
sequence in stage order and lexicographic event ID order wins. The
physical audit still credits production before the first event and debits
consumption after the last event of each stage. Event times affect ranking
within the approved stage availability model.

The search visits precedence-respecting prefixes depth-first and stores
one search path. Each visited prefix, including the empty prefix and each
complete schedule, counts toward the budget. A probe for one additional
prefix distinguishes exhaustion at the exact cap from an incomplete search.
Every complete schedule is submitted to the independent conversion audit
with its own derived plan revision and explicit event order. That sequence
record supplies the submitted order. Facility approvals and all physical
evidence remain project inputs. The audit checks causal availability,
intermediate stockpile capacity, routes, stage and cumulative limits,
recipe approvals and dry-mass conservation. A hard failure excludes the
whole schedule even when its completion score is lower.

Read `result.best` for the eligible incumbent and its full audit and
`result.first_failure` or `result.first_unverified` for representative
diagnostics. The counters report the number of prefixes and complete
schedules visited and their outcome counts. `optimal` requires exhausted
search and zero unresolved schedules. `infeasible` requires exhausted
search with no eligible or unresolved schedules. Contradictory precedence
can exhaust the domain without reaching a complete schedule. A cap or
cancellation retains any assessed incumbent and establishes neither
optimality nor infeasibility.

## Synthetic controls

The [independent integer inventory oracle](../tests/test_scheduling.py)
starts a stockpile with 8 dry t of graded product. It can hold 10 dry t.
One receipt adds 6 t of bank rock. Processing converts it into 4 t of
product and 2 t of residual. Two product deliveries withdraw 8 t and 4 t.
Disposal withdraws 2 t. The oracle enumerates all 120 orders and accepts
four, with zero closing mass and no negative material inventory.

The best order is the 4 t delivery, 6 t receipt, conversion, 8 t delivery
and residual disposal. Completion times of 1, 3, 4, 7 and 11 hours at
weights 4, 1, 1, 1 and 1 total 29 weighted hours. Peak storage reaches
10 dry t after receipt and after conversion. Requiring disposal before
the 4 t delivery raises the best score to 68. The controls compare integer
objectives and statuses exactly and use an absolute tolerance of 1e-9 dry t
for physical checks. A two-stage case independently checks a 10 t carryover.

Run `python -m pytest tests/test_scheduling.py tests/test_conversions.py`.
Factorial worst-case search work remains possible. This scope covers small
fixed-event controls and leaves representative project runtime, general
conversion quantity optimisation, times and resources with concurrent
work, and native 12d quantity and schedule checks open.
