# Compare coupled crossing configurations

Use `select_coupled_crossings` for a finite catalogue of road alignment and
profile alternatives under [ADR 0009](adr/0009-hydraulic-interfaces.md),
[#105](https://github.com/Chain-Frost/alignment-checker/issues/105) and
[#13](https://github.com/Chain-Frost/alignment-checker/issues/13). An assignment
chooses one installed option per registered occurrence. An installed option
may include one or several culverts, a floodway, or culverts with a relief
floodway. Each assignment gets its own event assessment. Locally screened
options from [single crossing selection](CROSSING_SELECTION.md) and
[hydraulic search](HYDRAULIC_SEARCH.md) can inform the catalogue. Their local
hydraulic dispositions provide no whole-assignment gate or pruning bound.

## Prepare the comparison

1. Supply one project comparison, stage, scenario, financial rate-book revision,
   CAPEX scope and applicable hard-rule register. Declare the common mandatory
   flood events and cases once. Their boundary revisions resolve sourced design
   discharges in m³/s or timed hydrographs, downstream conditions and any
   case-specific blockage. The model basis resolves applicable method, solver
   and version, model extent, diagnostics and quality checks. Use a common
   vertical datum for all alternatives. Use separate, approved quantities for
   freeboard and paired existing/proposed property afflux. Label metrics by
   component or receptor as needed. **Each mandatory case requires applicable
   road hard criteria** in the existing [criteria register](CRITERIA.md).
   A departure applies across the installed assignments for the alternative
   and case named in its approved scope.
2. Resolve each alignment, profile, terrain and formation revision in the
   project snapshot. Supply the independently reviewed occurrence register and
   one matching catalogue per required occurrence. Resolve each option revision
   to the exact installed combination and geometry, including shape, size,
   barrel count, inverts, length, inlet, roughness and relief crest, as applicable.
   Project revision records also resolve the spatial frame and approved
   geometry, datum and stationing. The selector checks coverage against the
   declared occurrence register. The resolver is responsible for a complete
   geographic inventory and physically meaningful options.
3. Resolve one independently reviewed model result for each exact installed
   assignment and mandatory case. Model interactions across crossings,
   including tailwater/backwater, bypass, overtopping and property effects where
   applicable. Capture the complete configuration, event, model and result
   revisions and their QA and coverage. Bind observations to the result
   revision and to the criterion scope for the alignment **alternative**,
   common scenario, stage entity, case entity and road asset. Keep the
   independent approval and its exact approved output together in a
   `CoupledReview`. If a changed model, layout or boundary cannot be rechecked
   on that scope, return missing or stale evidence. Retain the model files and
   underlying records with the project resolver. Use distinct result revisions
   for distinct whole-configuration event outputs and distinct audit revisions
   for each assessed configuration.
4. Return `ConfigurationEvidence` with the independently assessed hard checks
   for the whole assignment, including applicable geometry, formation,
   footprint, structural installation and other non-hydraulic gates. Use
   `CapitalEvidence` with the independently approved charge inventory and a
   CAPEX-only `FixedPlan` for the current configuration. Include all changed
   structure and road work in the common cost scope. If charges occur in other
   stages, declare permitted stage revisions in `capital_stages`. An empty tuple
   restricts charges to the hydraulic assessment stage. The CAPEX plan and hard
   checks use the independently audited configuration's revision. The selector
   prices all declared charges together with [fixed-plan pricing](PRICING.md),
   including its physical ownership and rate-inclusion checks.

```python
from alignment_checker.coupled_crossings import select_coupled_crossings

result = select_coupled_crossings(
    study_scope,
    alternatives,
    independently_assess_configuration,
    rate_book,
    assessment_date,
    budget=configuration_budget,
)
```

The assessor callback can resolve project-stored evidence or run approved
external modelling and independently assess the output. The selector needs no
optional hydraulic solver. Event evidence with changed bindings, missing
approval, incomplete model coverage or failed QA withholds a pass. Approved
observations use inclusive, zero-slack criteria. An interval straddling a limit
or a conflicting hard criterion remains unverified. A valid hard failure
controls even where other evidence or costs are missing. Structural inventory
conflicts such as duplicate cases, conflicting design bases, criteria or
departures at one revision, mismatched crossings or conflicting option definitions are input errors.
An installed structure identity belongs to a single registered occurrence
within an alignment alternative.

CAPEX contenders have a verified pass and a lower cost bound no higher than
the lowest verified upper bound. A winner requires a single contender after
every declared assignment has a decisive outcome. Unresolved candidates,
touching price intervals and ties withhold selection. `Stop.CAPPED` leaves
attempted results provisional. `all_failed` requires complete enumeration and
a hard failure on every assignment.

## Worked synthetic control

Run `python -m pytest -q tests/test_coupled_crossings.py`. Each of two
alignments has upstream choices of a small and large culvert and downstream
choices of a floodway alone and a culvert with a relief floodway. The synthetic
base flood passes. For the blocked case the floodway alone with the small
upstream culvert pushes the property afflux to the next representable value
above 0.25 m. The relief combinations meet the exact 0.25 m limit. The
west large-culvert and standalone-floodway option is excluded by an independent
footprint gate.

| Alignment | Upstream culvert | Downstream option | CAPEX (AUD) | Hard outcome |
| --- | --- | --- | ---: | --- |
| West | Small | Floodway | 1,500 | Blocked-event afflux failure |
| West | Small | Culvert and relief floodway | 1,800 | Pass |
| West | Large | Floodway | 1,900 | Footprint failure |
| West | Large | Culvert and relief floodway | 2,200 | Pass |
| East | Small | Floodway | 1,700 | Blocked-event afflux failure |
| East | Small | Culvert and relief floodway | 2,000 | Pass |
| East | Large | Floodway | 2,100 | Pass |
| East | Large | Culvert and relief floodway | 2,400 | Pass |

The independent cost check multiplies synthetic work lengths by AUD 100/m.
The west winner uses 10 + 8 = 18 m. East adds 2 m of changed road works.
The tests compare exact decimal amounts rounded once to AUD cents, and use
exact binary floating-point values at and immediately above the test hydraulic
limit. They also exercise price ranges that touch, whole-layout and boundary
substitutions, stale approvals and profile evidence, missing or incomplete
records, and a two-attempt budget.

## Applicability

The total assignment count is the sum, over alternatives, of the product of
their per-site option counts. Assignments stream in declaration order and the
budget caps assessor calls. Evaluated trials remain in memory for audit.
Runtime also depends on case replay, pricing and the external assessor. This is
a finite discrete screening comparison for road corridors with a registered
crossing inventory, a common stage and a comparable CAPEX basis. Continuous
design, discovery of structures and hazard pathways, native solver equivalence
and representative hydraulic qualification require separate project work.
Track HY-8 and TUFLOW qualification under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
