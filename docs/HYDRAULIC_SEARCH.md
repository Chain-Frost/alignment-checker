# Joint hydraulic screening and quantity controls

Run `python -m pytest -q tests/test_hydraulic_search.py tests/test_quantity_refinement.py tests/test_corridor_capex.py`
with the Python 3.14 development extras. All values below belong to synthetic controls.

## OPT-06 and VER-04 (#13, #14, #105)

For each local plan and profile, supply the occurrence and event manifest
from a reviewed drainage resolver. Independently supply each expected
ordered DesignFlow with its mandatory criteria, discharge and boundary
evidence. Any mismatch invalidates the candidate input. Bind current formation, levels, approved
cases, tailwater and catalogue to each occurrence. Set each option’s
`generated_for` to the exact candidate `CrossingLevels`. The joint search
rejects missing or stale bindings before solving. A criterion revision must
have the same definition at every site across all candidate profiles in
one search, even if the resolver changes the site and manifest together.
For a given plan revision, all resolved profiles must share the same
ordered occurrence and event manifest, including discharge, tailwater and
mandatory criteria. Different plans can have distinct crossing inventories.
Use separate comparison bases for different design scenarios. An unknown
inventory still withholds the candidate.
The project resolver remains responsible for supplying the independently
approved set of applicable rules and event inputs. The search verifies the
interior subgrade station and runs ryan-culverts on the current levels.
Project order selects the first passing installation at each site. The
separate assessor must price those options, check the entire footprint and
all other constraints. This is a finite search under a fixed selection policy.
It does not optimise coupled barrel allocations or discover missing streams.
Withhold unresolved spatial inventories. Overflow and floodway assessments
need a separate applicable model. Keep event coverage and design parameters
pinned to the comparison revision. Complexity scales with the sum of
site-specific event × option counts across evaluated profiles.

The 6 km control revisits radii 80, 100 and 120 m and local lifts 0, 1 and 2 m
in every plan order. A surveyed point at (3100, 492) m is projected after
each edit. The level there is 10 m plus the lift. For 1 m³/s and tailwater
RL 9.9 m, the 900, 1200 and 1500 mm test barrels have reference headwaters
near 10.925, 10.767 and 10.693 m respectively (see test_culvert_screen.py).
The synthetic minimum subgrade clearance is 1.2 m. Only the 2 m lift
admits any barrel. In catalogue order the 1200 mm option is first to pass.
A protected footprint excludes radius 100 m. The shorter 120 m alternative
wins at equal comparative cost. The independent arithmetic is 256 × 2 +
2,000 = AUD 2,512 for the two modelled items, using the 1e-9 AUD integration
control from test_joint_local.py. No full construction estimate or cover
certification is implied by this benchmark.

## Quantity-driven refinement (#129)

Start at all formation, survey, geometry and user splits. Rebuild each panel
with a midpoint and compare average-end-area quantities separately by key.
Accept only within the length-proportional share of a project volume-change
allowance and the maximum spacing. Retain every midpoint for the final
full recalculation. A station cap or missing data withholds the result.
Use explicit breaks for known features. Nested samples can miss features
between stations. This indicator does not prove a bound on the true volume.
Per-panel rebuilding trades additional terrain queries for local refinement.

## Corridor capital pricing (#8)

Declare each required capital package, charge key and hard rule independently
of the supplied fixed plans. Include all works and ancillary costs required by
the reviewed project scope. Reprice the combined physical inventory under
one common dated book. Event and rate-component ownership checks run across
packages. Preserve per-plan diagnostics, require combined eligibility and
never add already rounded subtotals. The check cannot discover omitted work
in the approved inventory itself. Operating and carbon ledgers remain separate.
Representative measurement, native hydraulic and desktop checks remain under
#14 and #129.
