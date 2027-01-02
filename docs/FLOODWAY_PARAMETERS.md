# Configure a floodway

Copy [floodway.toml](../examples/floodway.toml) for each proposed option.
The example is synthetic. Replace the project, alignment revision, datum,
source and approval, then issue the option and its event revisions.
Use canonical chainage in metres for the protected road extent. Specify
crest RL in the declared vertical datum, crest width in the direction of
flow, upstream and downstream apron lengths, surface and Manning roughness.

List every mandatory event with discharge, tailwater RL and maximum
overtopping depth. Zero depth requires no overtopping. Each additional
maximum is an inclusive hard limit. Omitting a limit leaves that metric
unregulated. Supply the peak simultaneous local depth × speed in m²/s
from the model, never the product of separate maxima. Use total overtopping
hours for the event and maximum afflux relative to the agreed baseline
in metres. Use the same spatial and temporal definitions in the brief,
model and review.

```python
from pathlib import Path
from alignment_checker.floodway_parameters import (
    FloodwayDesign, assess_floodway, load_floodway_parameters,
)

option = load_floodway_parameters(Path("project/floodway.toml"))
design = FloodwayDesign(option, geometry, formation_ref, terrain_ref,
                        scenario_ref, stage, hydraulic_model_ref)
assessment = assess_floodway(geometry, design, as_of,
                             results=model_results, reviews=independent_reviews)
```

The hydraulic model is external. Supply a tuple of `FloodwayResult` records
bound to this design, event and result revisions. Each `FloodwayReview`
records an independent approval reference and the exact approved result.
Approval attests to compatibility with the road surface and formation,
terrain, datum, model inputs and boundary conditions, completed model QA,
and full spatial and event coverage. Reissue references when inputs change.
The checker compares the complete alignment geometry, including profile
levels, with the modelled geometry. It relies on project records for the
content of referenced terrain, model and formation revisions.

Inspect `assessment.reports` in event order. Missing results, missing
required measurements and unreviewed changes leave the assessment
unverified. A reviewed breach takes precedence. The caller must require
a passing assessment before accepting an option. This screen does not
compute hydraulics, modify geometry or rank floodways against culverts.

Run `python -m pytest tests/test_floodway_parameters.py` for a worked
two-event assessment and stale evidence checks.
