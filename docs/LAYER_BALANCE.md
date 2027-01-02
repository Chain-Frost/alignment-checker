# Reconcile formation layers with gross fill

Use `reconcile_layers` before treating gross formation and placed layer
volumes as exclusive work quantities. It consumes the existing
[earthworks volume keys](EARTHWORKS.md) and keeps their item, state,
cut/fill condition and layer flag. Volumes use geometric cubic metres
at the reviewed installed dimensions.

1. Issue a complete gross formation takeoff for the current construction
   stage and scenario. Pin the takeoff revision to the source geometry,
   terrain, formation, frame and station extent. Use one distinct item
   owner per cut, compacted fill or installed layer. Identify the approved
   compacted fill state by revision. Keep bank or loose material measures
   in their own ledgers.
2. Have the reviewer measure the intersection of each installed layer and
   gross fill owner in a common geometry and volume basis. Supply a
   `LayerOverlap` for each intersecting pair, combining any disjoint
   pieces of that pair into one volume. Give a wholly disjoint layer one
   explicit zero row with `fill=None`. Include the overlap source
   geometry, extent, method and ownership in the evidence. Verify that
   gross fill owners are mutually exclusive, layer owners are mutually
   exclusive, and every intersecting piece is included once.
3. Create `LayerOverlapApproval` with the evidence revision, takeoff,
   stage, scenario, compacted state, and exact ordered gross and overlap
   inventories reviewed. Pass the current identities and inventories to
   `reconcile_layers`. Reissue the approval if the geometry, bases, scope
   or quantities change. Choose an absolute rounding residual tolerance
   in m³ for the relevant volume scale.
4. Use `LayerBalance.volumes` as the exclusive replacement ledger for this
   takeoff. It keeps each full layer and original cut row and reduces
   each gross fill row by its intersection. A fully displaced fill item
   retains a zero row. `LayerBalance.displaced` reports the debit on the
   original fill key. Keep gross quantities and debits available for
   checking the source measurement. Price only the exclusive rows when
   the applicable rates cover those separate scopes.

For each fill owner, exclusive fill plus its displacement equals gross
fill within the declared rounding tolerance. Each layer's total
intersection stays within its installed volume. The aggregate intersection
assigned to a fill item stays within its gross volume. The calculation uses
the exact rational values of the supplied binary64 inputs for the bounds
and differences and rounds the reported results once. No tolerance is
applied to physical bounds. Review and resolve any mismatch at source.

## Independent synthetic controls

[The widening control](../tests/test_formation_capital.py) has a platform
plan area of 48 × 4 + 5 × (4 + 6) / 2 + 47 × 6 = 499 m². At 1 m fill
height, two triangular batters add 200 m³ to the 499 m³ platform prism.
The gross fill is 699 m³. A 0.25 m layer over the platform measures
124.75 m³. The evaluated layer is above subgrade, so the approved
intersection is zero and both source quantities are retained.

A separate synthetic takeoff represents an envelope with the same gross
totals but includes the 0.25 m layer within gross fill. Where the assessed
intersection covers all 499 m², the exclusive fill is 574.25 m³ and the
layer remains 124.75 m³. Where the intersection covers 100 m², the debit
is 25 m³, the exclusive fill is 674 m³ and the remaining 99.75 m³ of layer
is outside gross fill. Each control uses absolute 1e-9 m³ for numerical
comparison and exact ownership and state identities.

Run `python -m pytest -q tests/test_layer_balance.py` with the development
installation. The controls also cover multiple owners, full displacement,
missing declarations, repeated claims, changed takeoff scope or amounts,
incompatible states, and intersections over either owner volume.

## Other construction ledgers

Use [stripping and unsuitable replacement](STRIPPING.md) to classify
additional excavation below the applicable ground or design surface and
its compacted replacement. Use [trench reconciliation](TRENCH_BALANCE.md)
for separately reviewed culvert strips. Those scopes need mutually
exclusive ownership wherever they intersect formation layers. Resolve
cross-ledger overlap with the project takeoff reviewer before combining
work. This function performs no spatial intersection, eligibility
assessment, rate-inclusion review or conversion between bank, loose and
compacted volumes. Use approved density and state evidence for the
[material and haul calculation](MATERIALS.md).

This reconciliation relies on independently measured overlap and complete
ownership evidence. The scalar controls cannot verify geometric coverage
or detect double-claimed space hidden behind distinct keys and compatible
totals. Representative geometry and native 12d comparison remain under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
