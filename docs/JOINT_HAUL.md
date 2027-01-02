# Compare joint haul alternatives

Use `optimise_joint_haul` to compare a finite catalogue of material sources,
conversion recipes and quantities, haul paths and event timings. The search
optimises serial construction order within each alternative and compares the
resulting costs and weighted delivery times. It is a bounded screening tool
under [#13](https://github.com/Chain-Frost/alignment-checker/issues/13), using
[serial scheduling](SCHEDULING.md) and the [independent conversion audit](CONVERSIONS.md).

| Input | Basis |
| --- | --- |
| Reference haul plan | Pin the scenario, graph, stage order, account coverage revision and evidenced accounts. Fixed quantities include excavation, placed demand by stage, node, material and state, and horizon opening and closing inventory. The reference event lists are unused. |
| Common graph and facilities | Provide directed distances in metres, route access, capacity, facility approvals and authorised yields. The same evidence applies to all alternatives. |
| Alternative plans | Author the full combinations to compare, including dry tonnes, production and consumption, recipes, routing and intermediate stocks. Alternatives may vary borrow, disposal and intermediate stage stock. |
| Timing policies | Provide project-sourced positive integer durations in one tick unit and any hard precedence. Declare the same named weighted fill deliveries in every alternative, including stage, destination, commodity, dry tonnes and weight. Ancillary events have zero weight and still consume time. |
| Shared rates | Supply exact fractional currency units per dry tonne-kilometre of the declared path basis, and per input dry tonne processed, dry tonne borrowed and dry tonne disposed. The rate revision identifies the source, price date and inclusions. Set explicit zero rates for scoped components with zero marginal cost. |
| Audit tolerance and prefix budget | Supply the absolute dry-tonne audit tolerance and one total prefix cap across all alternatives. Fixed comparison inputs match exactly before scheduling. |

Serial timing starts at zero in each stage. For each named delivery the time
objective adds its completion tick multiplied by its weight. Candidate timings
and precedence may differ because the material, route, equipment or process
differs. Select milestone identities and weights before preparing alternatives.
Route prices use the independently audited distances and dry-tonne quantities.
Cost sums the four scoped charges using exact arithmetic on submitted and
audited binary64 values. Results retain fractions and apply no presentation
rounding. The model uses one rate per charge scope for all stages, materials
and facilities. Price scope covers the variable components specified above.
If excluded charges differ materially between alternatives, this cost comparison
requires a wider approved model.

The result includes assessed trials, an eligible Pareto frontier, and the
termination reason. Alternatives run in plan entity and revision order.
Schedules use the existing deterministic order and audits. Identical objective
pairs remain visible. Within a plan, event order changes timing under the
same fixed quantities and rates. Consequently its lowest assessed delivery
score supplies the point for that plan. Each point links to the scheduled
plan and full audit. A cap or cancellation retains eligible incumbents as a
provisional frontier. Exhaustion with any unverified schedule also leaves a
provisional frontier. `frontier_complete` applies only to the supplied
catalogue, common inputs and serial model. `infeasible` requires complete
assessment with no eligible schedule. Neither property estimates the quality
or completeness of the authored catalogue.

## Synthetic control

The [control](../tests/test_joint_haul.py) fixes placement at 6 dry t. A 75%
yield consumes 8 dry t and produces 2 dry t of residual. A 100% yield consumes
6 dry t with zero residual. The audit accepts the sequence only when the
source material reaches the yard before processing, and processing precedes
delivery. The common synthetic rates are AUD 2 per dry t·km, AUD 3 per dry t
processed, AUD 1 per dry t borrowed and AUD 4 per dry t disposed.

| Alternative | Haul (dry t·km) | Cost (AUD) | Delivery (hours, unit weight) | Result |
| --- | ---: | ---: | ---: | --- |
| Lower yield, shorter receipt | 16 | 72 | 6 | Nondominated |
| Higher yield, longer routes | 36 | 96 | 3 | Nondominated |
| Lower yield, receipt detour | 20 | 80 | 6 | Dominated |

The control exhausts 65, 16 and 65 prefixes. A cap of 145 preserves eligible
incumbents and leaves the frontier provisional. Unknown approvals remain
unresolved. Verified route closure excludes the affected alternative. Tests
use exact objectives, categories and counters with an absolute 1e-9 dry t
physical audit tolerance for this synthetic fixture.

Run `python -m pytest tests/test_joint_haul.py tests/test_scheduling.py tests/test_conversions.py`.
Authorised project data, automatic catalogue generation, continuous
quantity search, concurrent fleet scheduling, uncertainty propagation,
representative runtime and convergence, and native validation remain open.
