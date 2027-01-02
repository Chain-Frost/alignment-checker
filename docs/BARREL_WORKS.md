# Culvert cover and construction quantities

`screen_barrel_works` under #105 uses a matching
[`CulvertGeometry`](CULVERT_GEOMETRY.md) and catalogue
[`Installation`](CULVERT_CATALOGUE.md). It checks one parallel group of
identical concrete pipes or boxes with common inverts and horizontal length.
Supply a `WorksGeometry` revision for the exact site, option, stock, frame,
stage and vertical datum. The revisions identify the complete input snapshots.
Reissue the works evidence when the alignment, stock, levels or works change.
The function uses the optional catalogue dependencies and performs no hydraulic
solve.

## Geometry and cover

Distances run from the inlet at zero to the outlet at the plan length in
ground metres. Cross sections are vertical and perpendicular to the plan
axis. A uniform wall thickness applies around each internal section. The
internal invert is the flow-line elevation. For internal rise `h` and wall
thickness `t`, the exterior crown plane is `invert + h + t`. The exterior
base is `invert − t`. For internal span `b`, unit count `n` and clear gap
`g`, the arrangement is centred on the site axis and is
`n(b + 2t) + (n − 1)g` metres wide. Supply external dimensions from the
chosen product's evidence. The catalogue gives internal dimensions.

Declare the longitudinal interval over which cover is required. End zones
may be omitted only when the project has resolved their applicability.
For each distance, the cover profile gives the minimum relevant design
surface RL across the complete arrangement strip. Values must describe the
whole strip and the exact piecewise-affine profile on that interval. A
centreline sample, a profile along the barrel centre, or a single road RL does
not establish the strip profile. The check measures vertical clearance to the
external crown **plane**, which lies at the crown elevation across the strip
and includes any gap between barrels. Use a criterion applicable to that
plane. A project requiring clearance to the actual curved shell or the
individual crowns on a cross-sloping surface needs separate evidence.

Each surface segment declares its two ends in plan distance and RL. Both
one-sided values at a seam take part in the minimum. No interpolation
bridges a gap. Interior minima on affine segments occur at an endpoint.
An independently resolved, approved hard road criterion with metric
`barrel.cover`, minimum direction and unit `m` supplies the inclusive
threshold. Missing approval or incomplete domain coverage yields
`UNVERIFIED`. Exact rational arithmetic uses the supplied binary input
coordinates and the catalogue's integer millimetres. No tolerance is added
to the project limit.

## Quantities and ownership

The barrel is a translation of the same cross section along the sloping
invert. Concrete volume is shell area times horizontal length times unit
count. The area uses the concentric annulus for a pipe and the difference of
outer and inner rectangular areas for a box. This basis excludes joints and
product protrusions. It also excludes reinforcement.

Each headwall is a separate rectangular slab with horizontal thickness.
The slab starts at the barrel end and projects outward. The headwall retains
one through-opening of the internal shape and size for each barrel. Its
bottom and width must contain the complete external end section, using the
supplied depth below invert and a centred slab. The two end slabs and
the barrel concrete meet at their faces and have disjoint interiors.
Footings, aprons, wingwalls and transition pieces need separate quantities.

Gross trench excavation is for one centred, vertical-sided trench over the
full barrel length, with the supplied constant width and floor recess below
the invert. The existing ground must be transversely level throughout each
trench section for this model. Its along-barrel RL is piecewise affine.
The calculation clips the ground-to-floor depth at zero, splits any
sign-changing segment at its zero, and integrates width times depth. Gross
excavation includes all excavated material within that trench, including
space occupied by the installed barrel. It excludes end-wall excavation,
bedding, backfill, temporary works and material conversion.

These outputs are physical screening quantities. The function creates no
ledger charges and leaves the catalogue's installed-metre and fixed-work
charges in place. For a priced work breakdown, use the catalogue allowance
or replace its matching included components with an independently resolved
detailed plan. Adding the headwall quantity price to a fixed rate that covers
the same headwall duplicates the work. Gross trench volume is separately
reported and needs a spatial and stage-specific ownership partition before
it can enter a road earthworks balance. A trench cut overlapping a previously
counted road cut cannot be booked again. See [structural quantity
ownership](adr/0008-conditional-formation.md) and [construction
pricing](PRICING.md).

## Reproduction

Run with Python 3.14 and development extras.

```sh
python -m pytest -q tests/test_barrel_works.py
```

The 8 m synthetic arrangement uses two 1.5 m × 1.0 m boxes, 0.125 m walls
and a 0.25 m gap. The exterior width is 3.75 m and total barrel concrete is
(2 × 8 × (1.75 × 1.25 − 1.5)) = 11 m³. At 4 m, the invert is 9.8125 m
and the exterior crown RL is 10.9375 m. The lower side of a surface seam at
RL 11.4375 m gives exactly 0.5 m of cover. The 4 m × 2 m headwall face has
two 1.5 m² openings, yielding 2.5 m³ and 1.25 m³ of concrete at thicknesses
0.5 m and 0.25 m. A trench depth changing linearly from −1 m to +1 m over
8 m gives a 2 m² positive longitudinal area, or 8 m³ at 4 m width. A single
circular pipe exercises the annulus and round opening to an absolute
comparison tolerance of 1e−12 m³, for floating-point π evaluation only.

Scope is limited to synthetic geometry and quantity screening. Structural
capacity, reinforcement, loading, scour, geotechnical stability, supplier
conformity and representative native validation require separate evidence.
Representative and native comparisons remain under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
