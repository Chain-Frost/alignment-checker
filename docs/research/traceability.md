# Preliminary reuse and feature mapping

| Feature register IDs | Implementation | Portable evidence | Outstanding |
|---|---|---|---|
| Q01/Q02/B01/D02 | #8 sections, formation, sweep | tests/test_sections.py, tests/test_sweep.py | General transitions, native snippets |
| Q03/S02 | #10/#13 materials, pricing, allocation | tests/test_materials.py, tests/test_allocation.py | Representative staged haul |
| Q04/S01 | #11/#12 vertical and route optimisation | tests/test_vertical_opt.py, tests/test_route_opt.py | General corridor search |
| Q05/A01 | #13/#15 joint assessment and workflow | tests/test_joint.py, tests/test_profile_io.py | Durable scenario restoration |
| B02/D01/D03 | #4/#5/#6 geometry and exchange | tests/test_interchange.py | Native editable round-trip |
| S03/S04 | #7/#12/#13 spatial and screening | tests/test_spatial.py, tests/test_costed_search.py | Representative convergence |
| B03/C01–C04 | #16 assets | tests/test_assets.py | Specialist acceptance |

This is a preliminary crosswalk, not a parity claim. Expand to individual features and acceptance observations.

## Ryan reuse candidates

Historical inspection identified D8 outlet catchment and terrain/profile utilities in Ryan Tools at [d192bd0](https://github.com/Chain-Frost/ryan-tools/tree/d192bd07705a79d74f49b3d5271b6b34dad6bdd3), and project criteria in Ryan Core at [0df59a8](https://github.com/Chain-Frost/ryan-core/tree/0df59a8bf171bc55462440db8f873f44b983c311). Recheck current child repositories after ecosystem migration. Full point catchments differ from incremental inflows; do not substitute one for the other. Consider Ryan Spatial for terrain and delineation, Ryan Core for criteria and units, Ryan Hydrology/PyRORB/FFA Toolkit for later flow assessment, Ryan Culverts and TUFLOW for specialist checks. No dependency or API compatibility is asserted. Remaining: inspect actual current modules, signatures, licences, tests and dependency direction; record reuse decisions per function.
