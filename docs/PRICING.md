# Fixed-plan pricing

The [pricing kernel](../src/alignment_checker/pricing.py) implements the
valuation boundary in [ADR 0011](adr/0011-materials-haul-and-cost.md) and uses
the rule vocabulary and revision references from [ADR 0013](adr/0013-shared-contracts.md).
It consumes an already assessed physical plan and produces itemised capital
expenditure, operating expenditure and carbon ledgers.

## Input boundary

| Input | Required basis |
|---|---|
| `FixedPlan` | Immutable plan and scenario revisions. Scope evidence identifies the approved inventory of applicable ledgers, required charges and required hard rules. |
| `Charge` | One event quantity with an owner, stage, event ID, rate scope, ledger, denominator, evidence revision and coverage status. Material volume, dry mass and dry haul also require a material revision and exact state label. |
| `ChargeSupport` | Canonical ground-station point or half-open interval in one alignment/frame. Omit support for an entire owned event such as a route leg. A displayed station label cannot supply this identity. |
| `RateBook` and `Rate` | Book and source revisions. An exact match on ledger, stage, charge scope, material and state selects a rate. Its denominator must match the quantity. Declare every included accounting component on each rate. |
| `FinancialBasis` | Currency code, price base date, price convention, already-normalised cash-flow basis and final rounding. Record the supplied horizon and any discount or escalation assumptions in the cash-flow basis. |
| `CarbonBasis` | Versioned CO₂e method, boundary, accounting period and final rounding. Carbon factors produce kg CO₂e. |
| `HardCheck` | Required rule revision, assessed plan revision, evidence and status. The inclusive upper-limit helper accepts compatible units and returns an excess in the supplied unit. |

Use the single authoritative owner and lifecycle event agreed upstream.
Pin one revision per event, stage and material in each fixed plan.
Reports for multiple tracks can reference the same charge. A permanent
placement visible in several installed snapshots enters the input once at
its construction event. For the [corridor control](../tests/test_corridor.py),
adapt 60 compacted m³ and 10 placed m³ to different material scopes and
retain the source owner, stage, canonical reach and assessment evidence.
Neither volume can be converted to bank supply for pricing without a
separate approved material assessment. A crossing adapter preserves
canonical stations 45 m and 55 m even when both display the label 45.
A crossing with unverified upstream evidence contributes an unpriced line
when its required charge depends on that evidence.

Adapt haul legs from the audited plan; dry t·km represents dry solids mass
times approved path distance in kilometres. The caller must establish that
a volume, payload or distance matches the contract basis. This kernel
performs no automatic conversions, geometry sampling, allocation, joint
scenario generation, currency conversion, discounting or escalation. Price
credits, contract splits, time series and inclusive packages spanning more
than one owned event or material need an explicit allocation upstream.

## Accounting and eligibility

The kernel rejects repeated scopes and intersecting accounting components in
the same event, material and support. Financial overlap is checked across
CAPEX and OPEX. Independent carbon factors can apply to the same physical
quantity. Different materials, disjoint accounting components or disjoint
canonical partitions can receive separate charges. The pricing kernel relies
on the upstream owner and material register to establish physical identity
across source reports.

`ValueRange` uses finite nonnegative `Decimal` values. Convert measured floats
at the boundary using the documented evidence resolution. Lower and upper
products use the corresponding endpoints to give marginal bounds before
rounding. The central value uses the declared central quantity and rate.
Summing endpoints gives a ledger envelope without a correlation or percentile
claim. Keep exact intermediates within a 50-digit decimal context, with
decimal exponent limits of ±9999 and a validation error if computation
exceeds those bounds. Round each total endpoint once to the declared number
of decimal places. Itemised values retain the unrounded products.

Missing quantity, quantity verification or rate leaves the line unpriced,
with explicit reasons. A required ledger with missing lines or inputs emits
no total. A ledger outside the supplied scope has status `NOT_APPLICABLE`.
A fully priced ledger can coexist with a physical failure or an unresolved
rule. `eligible` requires complete applicable ledgers, at least one passing
hard rule and affirmative evidence for any rules marked inapplicable, with
no hard failure or unresolved required rule. Keep results for individual
checks and missing rules even when another hard rule fails.

## Repricing and controls

Call `price_plan(plan, book)` with the same immutable plan and a new rate-book
revision to reprice. `fixed_plan_delta` compares complete central ledger
totals for the same fixed plan, valuation basis and accounting inclusions. The caller
reruns an allocation or ranking recipe that consumed the changed rate.
Detailed project manifest and cache integration follow
[ADR 0004](adr/0004-project-manifest.md).

The synthetic [pricing tests](../tests/test_pricing.py) use exact decimals
and exact identity/status assertions. The ADR control prices 400 + 100 dry
t·km and 110 compacted m³ at AUD 2.00/t·km and AUD 6.00/m³ for AUD 1,660.00.
AUD 2.50/t·km gives AUD 1,910.00 on the same plan. The corridor example
assigns synthetic rates of AUD 6/m³, AUD 20/m³ and AUD 3/crossing to the two
volumes and two canonical occurrences, giving AUD 566.00. Capacity tests
use the exact inclusive boundary and retain failure and missing evidence
alongside zero charges. The rates, factors and limits are synthetic
verification data. Project rates and engineering limits require their own
approved sources and representative validation.
