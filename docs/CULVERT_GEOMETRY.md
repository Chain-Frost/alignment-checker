# Culvert geometry for a tangent road embankment

`derive_culvert_geometry` under #105 produces one preliminary straight barrel
axis from a transverse crossing of a road alignment. It uses the pinned
subgrade profile, resolved formation and surveyed terrain. Pass
`result.to_crossing_levels()` to the optional known-flow screen and use
`length_m`, `inlet_invert_m` and `outlet_invert_m` when constructing a barrel
option. The deterministic geometry calculation requires no hydraulic solver.

## Input and geometric basis

- Use a transverse point occurrence from the crossing inventory, the matching
  alignment and ground metre frame, and surveyed triangles in canonical
  station, signed offset and absolute elevation metres. Positive offset is
  left when looking towards increasing canonical station. Display station labels
  do not enter the calculation.
- Supply the authoritative `CrossingInventory` returned by
  `DrainageNetwork.screen(trace)` as the `inventory` argument. The full
  occurrence must match one registered record, belong to the registered
  graph and alignment, and lie inside stream coverage. The graph's stage
  must match the formation stage and its complete spatial frame must match
  the alignment's frame. Geometry retains that stage, scenario and frame.
  The local survey can have its own terrain revision when it represents
  the same physical stage and frame used for this derivation.
- Supply one tangent, one linear native subgrade, and the project-resolved
  constant crossfall. Each side has one fixed, unzoned fill rule with an
  unbounded nonnegative height band evaluated at the subgrade axis, one
  platform and a single descending batter. The left and right dimensions
  are independent. Provide the immutable revision of this formation and a
  distinct revision for the exact geometry derivation.
- Supply signed `skew_ds_du` from the barrel direction, expressed as canonical
  station change per metre of left offset. The magnitude of its arctangent
  must agree with the inventory's unsigned skew from perpendicular. The
  centreline tie and angle checks use the supplied position and angle
  tolerances. The inventory's unsigned angle alone cannot resolve which
  portal lies at higher canonical station.
- The survey kernel discovers first daylight and retains gaps. On each
  skewed half-axis, the surveyed toe must be one continuous affine line in
  station–offset coordinates, with fill up to the contact and a sign change
  at the toe. Each toe must be interior to its authorised batter. Coverage
  must include the affected per-side daylight search cells. A normal axis
  uses the exact station, including both inward limits at a survey seam.
  The skewed solver uses exact rational support before rounding its outputs
  to floats. It never rounds survey event stations back into partition inputs.

For a side with outward offset `v`, the barrel axis runs at
`s = s_crossing + k v`, where `k = skew_ds_du` on the left and
`k = -skew_ds_du` on the right. For affine first daylight `v = a + b s`,
the toe is at `v = (a + b s_crossing)/(1 - b k)`. The calculation requires
a positive, unique toe in the supported direction and rechecks every cell
between the crossing and that toe. Horizontal toe-to-toe length is the
hypotenuse of the station and signed-offset differences. The surveyed
terrain RL equals the resolved batter RL at each contact.

## Invert basis and level evidence

`ToeInvertPolicy` requires a project-supplied revision, upstream side and
separate nonnegative vertical recesses in metres. Each invert is its own
surveyed toe RL minus the corresponding recess. Zero explicitly puts that
invert at the toe RL. The straight barrel requires a positive drop in the
declared downstream direction. The policy requires project evidence for
portal siting, channel tie-ins and recesses. A DEM or crossing angle alone
cannot determine them.

The named `subgrade` level is the native axis RL at the crossing. The named
`road` level is the centreline finished-surface RL from an explicitly
registered same-datum vertical mapping. These names carry that location
basis. Criteria controlling an edge, a low point or affected property need
corresponding spatial evidence under their own name.

Supply `SiteLevel` records for independently established named levels,
including `overflow_crest` when the minimum relevant overflow crest is
known. Every record needs the exact geometry derivation revision, source
revision and common vertical datum. The known-flow screen leaves overflow
unresolved without that crest. A centreline road RL provides no evidence of
a lower crossing elsewhere. Reissue supplementary levels when the crossing
geometry or other relevant inputs change.

The output describes a preliminary barrel axis and named RLs before
allowances for end structures, lengths offered by suppliers, embedment,
cover, scour, constructability and cost. It excludes curved and
transitioning alignments, variable crossfall, walls, changing toe gradients
within either skewed span, nontransverse occurrences, and unresolved terrain
or datum. The checks provide no design criteria or native model qualification.
Representative HY-8, TUFLOW and surveyed corridor comparisons remain under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).

## Reproduce the synthetic controls

Run with Python 3.14 in the repository's development environment.
The optional hydraulic dependencies enable the adapter handoff test.

```sh
python -m pytest -q tests/test_culvert_geometry.py
```

At subgrade RL 11 m, a 2 m half-width and a 1:2 descending batter give
`z = 12 − |u|/2` outside the platforms. Surveyed terrain
`z = 10 + u/8` puts the left and right toes at signed offsets 3.2 m and
−16/3 m, respectively. At skew slope 0.75 and crossing station 50 m, the
portals are at stations 52.4 and 46 m. Ground RLs are 10.4 m and 28/3 m.
With left upstream, the two explicit recesses of 0.125 and 0.25 m give
invert RLs of 10.275 m and 109/12 m. Toe-to-toe horizontal length is
32/3 m. The separate affine-moving-toe control verifies negative signed
skew on a linear grade. The analytic controls use 1e−9 m absolute tolerance
for numerical comparison only.
