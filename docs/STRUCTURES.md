# Structural replacement accounting

## Synthetic verification basis

Before implementation, adopt the local ADR 0008 round-off control of
`1e-9 m³` for compacted fill, layers and separately measured structural
volumes. Use exact assertions for coverage endpoints, identity, ownership
and event membership. A 10 m reach with constant 10 m² embankment fill
has 100 m³ baseline fill. A bridge over [4, 8) m displaces 40 m³ and
retains 60 m³. Independently measured abutment concrete adds 6 m³ in
its separate structural item. These controls carry no project authority.

## Apply declared replacement scopes

Pass an ordered `EarthworksReach` partition from `integrate_reach`
or `assess_reach` into `account_replacements`. Resolve baseline quantities
under one alignment revision, ground frame, reference level, stage,
operating case and assessment policy. Split before integration at both
ends of every ownership event and retain the inside approach of each
reach endpoint. The accounting extent is the supplied [start, end]
in canonical metres. Ownership intervals include their start and
exclude their end, with the inventory's terminal station explicitly
included when a construction event reaches it. Shared endpoints
contribute zero volume. The kernel requires exact boundary identity
and carries no snap, missing-data or proration policy.

Supply each bridge or retaining wall as a `ConstructionEvent` with its
event and work owner revisions, canonical span, stage, case, precise
set of displaced `QuantityKey` values and independently measured
`StructuralVolume` records in m³. Authored keys carry their existing
item, state, cut/fill condition and placed-layer identity. The bridge
is the sole primary bridge on its support. An auxiliary wall may
occupy the same station range when its displaced and new item scopes
are disjoint. Assign left/right, layer and component scopes distinct
baseline item keys before integration if they can be displaced
independently. Every key named by an event must be present in every
baseline reach it covers. Where an item begins or ends, author
separate event scopes on the corresponding boundaries. An omitted
item scope retains its independently measured baseline volumes.

`ConstructionOwnership` returns detailed retained and displaced
entries by reach, their totals by baseline quantity key, and a
separate, deterministic construction event inventory. To carry
independent structural items into valuation, use the event's owner,
stage and event reference together with each item's measurement and
material-state revisions. Structural quantities belong to their whole
event once, even when it spans several baseline reaches. Reject
duplicate events or measurement identities, competing ownership of
the same item and support, partition gaps/overlaps, and missing
displacement evidence before returning a ledger. Use the retained
ledger for existing formation quantities and separately priced
structural items for replacement. The displaced baseline entries
document reconciliation and are excluded from chargeable formation.

The synthetic auxiliary wall control owns only a separate placed
layer over [6, 8) m while the bridge owns fill over [4, 8) m. The
layer reconciles 20 m³ baseline into 16 m³ retained and 4 m³
displaced; its wall stem adds an independent 3 m³. Reversing the input
event order preserves the result.

This ledger assumes independently assessed input volumes and explicit
scenario and work provenance. It does not construct walls, infer which
work displaces which quantities, combine lifecycle stages, change the
sampled baseline footprint or assess actual structure and approach
footprints. Clearance, treatment/footprint modelling, representative
comparison and native 12d acceptance require separate evidence.
