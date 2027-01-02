# Continuous daylight with moving breaklines

Use `moving_daylight.discover_moving_daylight` with the [formation event
scope](EVENTS.md). The scope pins geometry, the section model, asset, terrain
and zone catalogue. Each `MovingDaylightWitness` identifies an affirmative
source and a canonical ground station span. Establish the model's treatment
applicability for each side before supplying a witness. Endpoint observations
alone provide insufficient evidence for the intervening support.

Supply each side independently. A `MovingKnot` gives two inward limits
for the outward offset from the centreline, and two for the signed height
of terrain minus the design path. Both quantities use metres. Each track
is affine in station. Between adjacent knots of a covered run, signed height
is linear in offset at every station. Include the centreline and full search
extent where covered, and split each run at every terrain kink and design
vertex. Separate runs declare gaps. Left and right offsets increase outward.
Convert a right-side contact to section coordinates by reversing its sign.

A side supplies the fixed treatment revision or the source revision inside a
continuous transition. The kernel obtains the exact platform and leg endpoint
tracks from the resolved model. It supports explicitly bound linear transitions
where both treatments use the same slots and daylight authorisations. Split
witnesses at transition limits and provide each inward limit at a seam.
An abrupt transition requires the corresponding treatment and bound endpoint
policy on each side of the seam. Wall geometry and unsupported transitions
leave the corresponding side unverified.

## Moving order and contact

Two tracks preserve their outward order throughout the open witness when
both station limits preserve that order. Tracks may meet at one inward
limit if their signed heights there agree. For a terrain kink crossing a
design vertex, split at the crossing and independently establish the panel
inventory on each side. A crossing inside a witness or a panel straddling a
covered design vertex invalidates that witness. Supply fractions for rational
track ordinates when needed. A supplied float defines its exact binary64
value. The model dimension sums and linear blends use exact rationals.

The partition includes witness limits and exact roots of the affine signed
height tracks. Between roots, each track has constant sign or persistent
zero. With fixed panel order, traversing authorised legs from the inside
therefore identifies the same first-contact panel throughout each open
cell. At a contact knot shared by authorised legs, the earlier leg owns
the hit. Coincidence starts at the earliest authorised offset.

For a cell with a crossing, `offset_at(s)` evaluates the two current offsets
\(u_i, u_o\) and signed heights \(h_i, h_o\). The exact result is
\(u_i+(u_o-u_i)h_i/(h_i-h_o)\). This can be nonlinear in station even when
all four tracks are affine. At a witness seam, select the intended inward
point cell. A gap before the first contact prevents selection. A known first
contact before a tail gap remains available with incomplete inventory. A gap
that closes at a witness limit leaves no missing width in that point cell.

Check the result status and cells before giving `split_stations_m` to
[formation event discovery](EVENTS.md). An exact split that binary64 cannot
represent remains in `exact_stations_m` and prevents float handoff. The
kernel introduces no rounding rule or engineering tolerance. Use the
scheduled section, quantity and full footprint checks for corridor
assessment. First-contact tracks supply no swept geometry or volume bound.

## Synthetic controls

A left fill platform widens from 2 to 4 m over a 100 m tangent. A ridge
one metre outside its edge drops through the fill batter at 50 m and
outward offset 4 m. The first contact is at 2.5 m at the start and at
7 m at the end. At 25 and 75 m the exact outward offsets are 19/6 m and
13/2 m. A right cut batter independently holds a 3 m outward offset.
The tests compare exact calculations with separately constructed absolute
ground sections and check changing panel order, missing and stale evidence,
unsupported transitions and an exact event at 100/3 m.

Run `python -m pytest tests/test_moving_daylight.py`. See [survey triangles](SURVEY_DAYLIGHT.md) for tangent supports. General terrain
interpolation and track derivation, representative terrain, convergence,
continuous quantities and footprints, and native 12d comparison remain
open under [earthworks #8](https://github.com/Chain-Frost/alignment-checker/issues/8)
and [qualification #14](https://github.com/Chain-Frost/alignment-checker/issues/14).
