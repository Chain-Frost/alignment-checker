# Refine a fixed horizontal alignment reach

`scan_local_plan` in `alignment_checker.local_plan` constructs a finite
catalogue of editable alternatives inside one parent chainage window. The
parent supplies the frame, its end ties in world coordinates and its numerical
position and tangent tolerances. Declare a project-approved curvature cap
for the replacement and the maximum allowed downstream chainage change.
Canonical lengths and horizontal coordinates use ground metres. Headings are
radians counterclockwise from east and curvature is in reciprocal metres.

The end ties use the retained side of the parent at each window limit. At a
parent endpoint the only available side supplies the tie. Complete elements
outside the window retain their IDs and defining world geometry. Elements
crossing a limit are trimmed analytically and remain editable. When a single
parent element spans both limits, the retained upstream piece keeps its ID
and the retained downstream piece receives a new ID for the split.

## Compare alternatives on a synthetic 6 km corridor

The example starts with 3,000 m eastbound, then a 100 m radius left quarter
circle and a northbound tangent to 6,000 m. The window cuts both tangents.
All three radii close on the same original world-space ties at `(2800, 0)`
and `(3100, 300)` m. At radius R, the quarter turn changes length by
`(R − 100) × (π/2 − 2)` m because each tangent loses one metre per metre
of radius increase. The three alternatives shift the end tie by about 8.5841,
0 and −8.5841 m respectively.

```python
from math import pi

from alignment_checker.contracts import RevisionRef
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.local_plan import LocalPlanOption, LocalPlanProblem, scan_local_plan
from alignment_checker.project import AlignmentDomain

frame = RevisionRef("P", "frame", "1")
parent_ref = RevisionRef("P", "parent", "1")
recipe = RevisionRef("P", "recipe", "1")
arc_end = 3000 + 50 * pi
parent = HorizontalAlignment(
    AlignmentDomain(parent_ref, frame, 6000),
    (
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 3000, 0, 0, 0),
        HorizontalElement("curve", HorizontalKind.ARC, 3000, 50 * pi, 3000, 0, 0, 0.01, 0.01),
        HorizontalElement("north", HorizontalKind.TANGENT, arc_end, 6000 - arc_end, 3100, 100, pi / 2),
    ),
    1e-9,
    1e-12,
)
problem = LocalPlanProblem(parent, recipe, 2800, arc_end + 200, 0.02, 10)
options = tuple(LocalPlanOption(str(radius), (radius,)) for radius in (80, 100, 120))
result = scan_local_plan(problem, options, budget=3)
print([(trial.option.option_id, trial.downstream_shift_m) for trial in result.verified])
```

The fixture uses absolute comparisons of 1e−9 m and 1e−12 rad for
binary64 rounding at kilometre-scale stations and quarter-turn trigonometry.
Its curvature and shift caps are synthetic inputs. A zero shift cap requires
identical binary64 stations at the end tie and all retained downstream element
boundaries. The test also verifies ordered compound ties, a curvature failure,
a station lock failure and budget exhaustion.

## Supply design controls and interpret results

- Give each option a unique name and use a new recipe revision whenever the
  parent, window, catalogue or rules change. Options can vary interior ground
  positions, forward headings and radii explicitly. A straight leg uses
  `None`. See [circular tie-ins](TIEINS.md) and [compound connectors](COMPOUND.md)
  for supported geometry and limits.
- Optional `Waypoint` records impose additional hard checks at candidate
  canonical stations. For a mandatory world-space control with a freely
  recovered station, provide a `TieIn` in every option. The connector checks the
  supplied control from both adjacent legs.
- The attempted prefix counts geometry failures against the budget. A complete
  scan has tried the supplied catalogue. Each attempt retains its status, and
  an assembled rejected candidate can be inspected. Earlier or shorter
  alternatives have no automatic engineering preference.
- `revised_end_s_m` gives the candidate's end tie station. The reported
  `downstream_shift_m` is revised minus parent station at that tie. Downstream
  stations accumulate unchanged local lengths and can differ from adding the
  reported shift by floating-point rounding. Candidate element boundary
  stations provide the authoritative revised values. Re-resolve profile,
  station equations, survey assignment and downstream constraints for each
  candidate, especially when the reach length changes.
- The connector supports positive-radius circular fillets and straight chords
  with position and tangent ties. It may admit curvature discontinuities at
  ties. It does not generate clothoid connectors, optimise continuously or
  infer engineering criteria. A geometry pass still requires independent
  formation and swept footprint assessment before objective ranking. See
  [route screening](ROUTES.md) and [engineering assurance](ENGINEERING_ASSURANCE.md).
