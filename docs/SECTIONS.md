# Transverse formation screening

[Issue #8](https://github.com/Chain-Frost/alignment-checker/issues/8) implements the
section-scale portion of [ADR 0008](adr/0008-conditional-formation.md). Install the
GIS extra for the polygon predicates. Use a project-approved resolved template,
rules, controls and surface evidence.

## Inputs and reference

Call `sections.evaluate_section` with a `ProjectSnapshot`, `SectionRequest`,
`TerrainProfile` and `SectionModel`. Supply the plan trace's revision, zone
bindings and an explicit treatment-enumeration budget. The terrain profile binds
the one-sided `AlignmentSample` from the resolved alignment and a compatible
ground-distance spatial context. Distances and elevations are metres. Positive
offset is left in increasing canonical station direction. The crossfall is rise
per horizontal metre toward left, relative to the specified pivot. The sample's
level at the centreline must equal the formed subgrade or track formation
design there. The resolver must use the correct physical reference and supply
a section profile from the appropriate supported terrain. It owns
datum/coordinate conversion and raster/TIN-to-piecewise-linear fidelity.

A terrain run provides linear interpolation between consecutive points. The
evaluator preserves gaps between runs and does not extend beyond coverage.
Each side follows the request's crossfall across its platform half-width,
then traverses authored legs representing the shoulder, berm, drain, bench
and batter geometry. Positive outward length and signed rise define each leg.
The template resolver binds operator-specific parameters and attachments into
these typed legs and binds the stage, case, rule set, criteria and selected
treatment revisions. The kernel validates supported slots against the template
and checks the resulting resolved geometry. The final leg must carry explicit
daylight authorisation. The sum of the leg runs defines the authorised search
extent beyond that platform edge. Earlier authorised batter and bench legs can
also daylight. Incompatible or unsupported wall geometry remains unverified.

## Selection and transitions

This implementation evaluates one whole-side selection slot per asset and
side. A versioned probe binds a fixed signed offset and a vertical shift from
the design plane. Terrain minus that reference selects cut, fill or exact
zero. Magnitude bands include their lower limit and use their authored
upper-limit policy. Chainage uses exact canonical station and each rule's
terminal inclusion. Rules with no zone explicitly apply throughout their
other declared predicates.

A geographic condition uses a pinned polygon and declared survey coverage.
Its support is the centreline point, the side-probe point, or the
transverse envelope of the named component slot up to first daylight. An
envelope runs from the smallest to largest offset across instances of that
slot on the side. Contact at the slot entrance can produce a point-sized
envelope. The condition distinguishes any intersection, interior
intersection, coverage and strict containment. A negative decision requires
affirmative survey support. An omitted binding or a swept-footprint condition
leaves the predicate unresolved.

The evaluator enumerates potential side treatments within the explicit budget.
For each treatment it computes geometry, evaluates the rules against that
geometry, and checks whether the declared highest priority selects that
same treatment. A unique self-consistent result can win only when no
unresolved alternative can tie or outrank it. A result preserves diagnostics
on unresolved lower-priority alternatives. Competing treatments with
incompatible tied priority, cyclic eligibility and budget exhaustion are
unverified. Rule identifiers order reporting only. A missing rule does not
supply a default.

Continuous transitions interpolate platform width and leg dimensions along
canonical station when the source and target have the same supported slot
and daylight sequence and the declared method and endpoint policy match.
The endpoints must independently select their stated endpoint treatments.
For an abrupt transition, the exact station is evaluated from the sample's
lower or higher side. The lower-side rule range uses the limit from the
left, and the selected treatment must match the transition source. The
higher-side evaluation uses station membership and must select the target.
For other rule seams the corridor checks both the exact station and the
inward limit. A change of rule ID alone retains the inward rule evidence
when both select the same treatment. An undeclared change of treatment
withholds quantities. Continuous endpoints keep the declared blend policy.
`SectionModel.station_boundaries()` supplies authored rule and transition
stations. Longitudinal consumers still need a verified event inventory for
plan and profile joins, geometric zone changes, ownership changes, coverage
changes and endogenous height thresholds.

## Quantities, evidence and plan trace

Within each authored leg, ground and formation breakpoints split the signed
difference into affine panels. Each sign change splits a panel at its exact
linear crossing. The resulting closed section polygons measure disjoint gross
cut and fill to the formed surface. Their owned item and measured material
state remain attached. `gross_area` sums either condition for a passing
section. A layer is a separate disjoint polygon above the platform, with
explicit vertical thickness and its own item and material state. It overlaps
the gross subgrade envelope where there is excavation, so adding its area to
gross cut or fill would change the quantity basis.

The evaluator retains observed candidate contacts in travel order along each
side. On a coincident segment the candidate inventory records panel endpoints.
It uses the first authorised contact only when covered support proves that
there could be no earlier contact. A terrain gap before contact leaves that
side unverified. A gap after an established first contact is reported as an
incomplete later intersection inventory. Full support over the authorised
extent with no intersection fails the mandatory daylight check. Numerical
dimensions that collapse in the working representation reject the input.

A passing section returns the actual transverse endpoints in the resolved
ground-metre frame. The `SectionResult.footprint` binds their trace revision
to the exact request and selected rules. The trace supports downstream sweep
construction. Continuous plan coverage, exclusions, clearance, geologic
volume partitioning, structure displacement, haul and material conversion
require their corresponding data and assessment. A section pass concerns
only local formation geometry and rule evidence.

## Verification basis

The synthetic checks use predeclared absolute roundoff limits of 1e-9 m
and 1e-9 m², with exact categorical and boundary outcomes. ADR 0008's
4 m mixed platform yields platform cut 8/3 m² and platform fill 2/3 m²,
plus a 2 m² left cut wedge and 0.5 m² right fill wedge. The tests compare
closed polygon area and disjointness using independent GEOS operations,
verify a drain-and-bench cut section, and exercise boundaries, alternative
selection, convergence failure, transitions and missing support.

Representative project sections, native 12d comparison, broad treatment
schema resolution and 100,000-station performance qualification remain
separate work. The synthetic checks set no engineering design limits.
