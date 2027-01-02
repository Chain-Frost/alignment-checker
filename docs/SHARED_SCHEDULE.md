# Shared multi-material haul schedule

`allocate_shared_schedule` in `alignment_checker.shared_schedule` proposes
minimum variable arc haul cost for a supplied stage sequence. It extends the
[single-material staged allocation](STAGED_HAUL.md) with the
[shared haul](SHARED_HAUL.md) principle that different commodities draw on a
common physical resource. The existing single-material entry point retains its
scope. Install the `plan` extra to run SciPy HiGHS.

Declare a versioned graph, a scenario-bound empty plan template, the ordered
stages and one rate set per stage on a common financial basis. The caller owns
the inventory of work, access, suitability, timing and capacity evidence.
Each terminal account admits a specific material revision, class and state
at that node and stage. Give every declared stockpile/material/state
combination an account in every stage, including zero accounts. The plan fixes
excavation production, fill and disposal demand, first-stage opening stock
and last-stage closing stock. Set borrow production and intermediate
inventory to zero in the template for the solver to determine. Transport
preserves the dry mass and identity of each material/state.

## Capacity and timing

Each stage dispatches available opening stock to sinks before accepting
stockpile receipts from excavation or borrow. Supply a revision that
authorises this order for stages with potential stockpile movements.
A stockpile may retain its inventory through a closure with evidenced
storage capacity. Stage-specific arc and operation access govern movements.
Known zero capacity precludes the corresponding use. The allocator reports
potential movements with unresolved access, path, capacity, accounts or rate
evidence as missing evidence.

A single sparse programme balances each material/state at each stage and
node. Shared inequalities limit arc and node throughput across all
materials and both phases. The combined stock carried to the next stage fits
both stages' storage limits. Within the stage it decreases monotonically as
loads are dispatched and increases monotonically as deliveries are received.
The opening and closing bounds therefore also bound the peak for this
ordering. Borrow and disposal rights apply once per terminal across the
supplied horizon. These rights should reflect available authorisations after
earlier commitments.

The solver recovers stage-bound paths and an explicit inventory event order.
The [material audit](MATERIALS.md) replays the submitted plan to check routes,
access, dry-mass balances, inventory and shared capacities, including
cumulative rights. The allocator separately checks the authorised phase
order and prices the audited paths against the stage rate sets. Compare that
amount with both the dot product of the proposed loads and the HiGHS
objective. Mass tolerance is absolute in dry tonnes and cost tolerance is
absolute in currency units. Synthetic tests use 10⁻⁸ dry t and AUD 10⁻⁶.

## Worked controls

Excavate 6 dry t of stone and 4 dry t of clay in stage 1. Haul each material
1 km into the same 10 dry t stockpile, then dispatch to its own fill account
in stage 2. A 2 km route for both fills with a 10 dry t bottleneck gives
`10 × 1 + 10 × 2 = 30 dry t·km`, or AUD 30 at AUD 1 per dry t·km.
The stage-1 closing and stage-2 opening balances are 6 dry t stone and
4 dry t clay.

With an 8 dry t bottleneck and detours of 5 km for stone and 4 km for clay,
send exactly 2 dry t of clay by the detour. Using the bottleneck avoids the
greater extra cost of the stone detour. The independent lower bound and
attainable cost are `10 × 1 + 8 × 2 + 2 × 4 = AUD 34`. With the detours
removed, a 9 dry t limit on stock, the common arc or the junction separately
makes the combined plan infeasible although either material can move alone.

A second control starts with 6 dry t of stockpiled stone. It dispatches
stone and receives 4 dry t of clay via the same junction in stage 1. The
stock fits a 6 dry t pile only when dispatched before receipt, and the
junction needs capacity for all 10 dry t. Another control consumes 5 dry t
of terminal rights per stage across two materials. A 9 dry t horizon right
excludes the schedule and a 10 dry t right admits it. Reversing the stages or
changing one fill account to another material/state breaks feasibility
despite unchanged horizon totals.

Run `python -m pytest -q tests/test_shared_schedule.py tests/test_staged_haul.py`.

## Scope limits

Stage order, route distances, eligible terminal accounts and throughput limits
are supplied by the caller. The model assumes continuous divisible dry tonnes,
fixed excavation and demand, no transformation, no stockpile-to-stockpile
movements and no movement in transit across stage boundaries. A stockpile
receipt becomes available for dispatch in the following stage. Arbitrary
within-stage dispatch or equipment scheduling, calendar authorisation,
processing yields and moisture changes require separate assessment. Use
evidenced arc rates for included charges. The objective covers variable arc
costs and excludes financial rounding, project CAPEX and other commercial
charges. An audited plan is screening evidence for its declared inputs.
Representative construction evidence and native comparison remain under #14.
