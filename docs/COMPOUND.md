# Compound horizontal connectors

Use `compound.scan_compound` to generate editable horizontal plans through
ordered controls whose chainages are unknown. Each control fixes a ground
position and forward heading, including the start and end. Each consecutive
pair defines a leg, so a mandatory interior control occurs at an actual
boundary between legs. This work is part of
[#12](https://github.com/Chain-Frost/alignment-checker/issues/12) and builds
on the [single-arc tie-in solver](TIEINS.md).

| Input | Meaning |
| --- | --- |
| `run`, `frame` | Same-project revision references for the recipe and ground frame. Assign a new run revision when controls, options or policy change. Resolve the actual ground frame in the project snapshot. |
| `controls` | Start, one or more interior controls, and end, in traversal order. Coordinates are in ground metres and headings in radians counterclockwise from east. Consecutive positions must be distinct. |
| `position_tolerance_m`, `heading_tolerance_rad` | Caller-supplied absolute closure tolerances at each control and every element join. The tie-in solver also uses the heading tolerance when checking for near-parallel supports. |
| `max_abs_curvature_per_m` | Caller-supplied hard curvature magnitude limit applied over every element in m⁻¹. |
| `leg_options_m` | One ordered tuple per leg. Enter a distinct positive radius for each circular fillet choice and `None` to try a straight chord explicitly. |
| `budget` | Maximum number of combinations to attempt, counting failures. |

A curved leg uses a principal circular fillet and any forward approach
tangents returned by the tie-in solver. A straight leg follows the chord and
must agree with both required headings. Curved options with parallel or
antiparallel endpoint headings are unsupported by this recipe.

The scanner enumerates a prefix of the Cartesian product, varying the
rightmost leg fastest, and reuses tested leg geometry within the scan. It
retains the first rejected leg for each attempted combination. A complete
scan covers the submitted options, while a capped scan preserves its tried
prefix. Each plan identifies its exact ordered radius choices within the
run revision. Reordering the catalogue preserves the identity of a given
combination.

The assembled plan uses a single canonical axis. Each leg is stationed
using its actual emitted element lengths. The horizontal evaluator checks
local span representability, exact station partitioning and position and
heading closure at every join. The complete plan is evaluated on both
approaches to each interior control and on the available approach at each
endpoint. The hard curvature limit is checked again on the assembled
elements. Each verified trial contains the editable plan and its
revision-bound `control_locations`, including the start and end. Inspect
`status`, `failed_leg`, `leg_status`, `failed_controls` and `diagnostic`
for rejections. A failed combination can leave its plan and locations
available for inspection.

The recipe supports position and tangent continuity within the declared
tolerances. Curvature can jump at element joins. The option catalogue
covers principal tangent/circular fillets and straight legs. Other
geometries such as clothoids or multiple arcs within a single leg, free
interior headings, self-intersection checks and transition requirements
remain separate. Returned chainages identify the intended leg boundaries
even if some ground positions occur more than once. Bind the chosen plan
and actual length to the project snapshot, stationing and profile before
independent [formation](FORMATION.md), zone and [footprint](SWEEP.md)
assessment. Native 12d checks and representative project qualification
remain open.

## Synthetic controls

The example starts eastbound at (0, 0), passes northbound through (30, 40),
then eastbound through (80, 70), and ends eastbound at (100, 70). The first
two legs turn 90° left and then 90° right. Each fillet of radius R replaces
two straight sections of length R with a quarter circle, changing the
total length by (π/2 − 2)R. The exact canonical locations for radii R₁ and
R₂ are 0, 70 + (π/2 − 2)R₁, 150 + (π/2 − 2)(R₁ + R₂), and
170 + (π/2 − 2)(R₁ + R₂) m. With radii (10, 30) and (20, 30) m
respectively, 30 m on both curved legs is shortest among the four tried
alternatives.

Run `python -m pytest tests/test_compound.py`. The synthetic comparisons use
absolute 1e-9 m, 1e-12 rad and 1e-12 m⁻¹ for modest ground coordinates and
binary64 arithmetic. The kink fixture uses a separate 0.1 rad policy to
isolate the difference between per-leg heading acceptance and global join
acceptance. The chainage control tests an exactly representable metre-long
leg whose position on the canonical axis would exceed available precision.
These are synthetic numerical controls. Use project-approved tolerances
and curvature limits for actual assessments.
