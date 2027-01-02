# Schedule concurrent haul resources

Use `optimise_resource_schedule` to screen nonpreemptive execution of a fixed
haul and conversion plan under [#13](https://github.com/Chain-Frost/alignment-checker/issues/13).
The quantities, recipes, stage order and routes come from the supplied plan.
This extends the timing basis used by [serial scheduling](SCHEDULING.md)
and the fixed alternatives in [joint haul screening](JOINT_HAUL.md).
The [material and conversion audit](CONVERSIONS.md) checks the resulting order.

| Input | Required project basis |
| --- | --- |
| Haul graph, plan and facilities | Pin the scenario, graph, material account coverage, stage access, paths, dry tonnes, recipe approvals and processing capacities. |
| `ResourcePolicy.plan` and `ResourcePolicy.timing` | Pin the plan and the policy revision resolving durations, weights, precedence, deadlines and claims in project evidence. Provide a positive whole duration per event and one project tick unit. |
| `stage_deadlines` and `claims` | Supply one nonnegative integer deadline per exact stage and one claim list per exact event. Each claim requests a positive whole number of named resource units. An empty list explicitly declares no requirement for the scoped resources. |
| `ResourceCapacity` records | Provide an evidenced whole count for each used pool and stage. A documented zero blocks its use. Omitted capacity for a claimed pool leaves its use unresolved. Use consistent units within each pool, such as a count of interchangeable trucks or processing units. |
| `tolerance_t` and `schedule_budget` | Supply an absolute dry-tonne tolerance and positive maximum number of complete start assignments assessed. Tick, resource and objective comparisons are exact. |

Each stage uses its own clock starting at tick zero. Stages execute in the
plan's fixed order and cannot overlap. Finishing at the declared deadline
is allowed. Each event holds its claimed equipment for the half-open interval
from start to finish. A finish at tick 3 makes the equipment available to
starts at tick 3. Precedence means the predecessor must finish before or at
the successor's start. Across stages it follows plan order. Specify any
mandatory part of the existing plan order as timing precedence.

Local production is available from stage start. Events reserve withdrawn
material at start and credit their outputs at completion. Simultaneous starts
share one pool of unreserved material. All completions precede new draws at
the same tick. The material audit applies ledger debits and credits atomically
at completion, in lexicographic event ID order for simultaneous completions.
That accounting retains reserved material in the source stockpile until
completion and can reject schedules that would fit storage using actual
departures or a different ordering of simultaneous movements. Stage
consumption occurs at stage end. The existing audit checks intermediate stock,
dry-mass balance and carryover, categories and scoped route and facility limits
using the replayed completion order. The timed result preserves the submitted
starts as well as the derived order, findings and physical audit.

The objective adds each event's stage-relative completion tick multiplied
by its declared weight. Use zero for activities without an objective
contribution. The search enumerates integer start assignments in plan stage
and event ID order, retaining the earliest assignment on a tie. It does not
materialise the Cartesian product. One extra assignment can be probed at the
cap to distinguish complete search. Cancellation is polled before each
candidate audit. `audit_resource_schedule` checks an independently submitted
assignment against the same pinned inputs, without running search. The
reported optimum or infeasibility requires complete coverage of the declared
domain with zero unresolved candidates. A budget or cancellation retains any
verified incumbent and leaves search completeness open.

## Synthetic control

The fixture withdraws 10 dry t from the cut. A 6 t receipt takes two hours,
followed by one hour of processing yielding 6 t, then two hours for the
processed fill delivery. An independent 4 t direct delivery takes two hours.
Each haul needs one truck and processing needs one plant unit. The delivery
weights are 3 for processed fill and 1 for direct fill. The stage deadline is
7 hours. Durations, capacities and priorities are synthetic control inputs.

| Trucks | Receipt, plant, processed delivery and direct delivery starts (h) | Weighted completion (h) |
| --- | --- | ---: |
| 2 | 0, 2, 3, 0 | 17 |
| 1 | 0, 2, 3, 5 | 22 |

The independent oracle evaluates tick occupancy and causal availability over
all 1,512 assignments for each capacity. The tests also cover false eligibility
from completion-only material checks, precedence, storage carryover, missing
capacity, exact deadline and handoff boundaries, very large horizons,
cancellation and budget exhaustion. Physical checks use an absolute
1e-9 dry t tolerance for synthetic round-off.

Run `python -m pytest tests/test_resource_schedule.py tests/test_scheduling.py tests/test_joint_haul.py tests/test_conversions.py`.
This exhaustive baseline grows with the start domain and is intended for
small screening instances. Modelling variable equipment rates or calendars,
resource routing, inventories that change continuously in transit,
preemption, or priced time and fleet decisions requires additional project
evidence and models. Joint haul reporting still uses its serial solver.
Representative calibration and native qualification remain under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
