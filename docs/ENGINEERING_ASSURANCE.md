# Engineering assurance

Each project supplies its own approved design basis: asset type, jurisdiction, client, design speed/operating requirements, standards editions, amendments, clause references, applicability, units, limits, hard/soft status, approved departures and reviewer. Candidate road references: Austroads AGRD Parts 1, 2, 3, 4 series, 5/5A/5B, 6 series, authority supplements, ARR and client requirements. This is not a mandatory universal list. Rail and conveyor require separate registers. Do not reproduce licensed tables without permission.

Results distinguish pass, fail, unverified and not applicable. Missing terrain, incomplete catchments or unapproved rules cannot become a pass. Store source versions, inputs/hashes, solver configuration, tolerances, units, CRS, datum, seeds and software versions. Record limitations and evidence per rule.

Validate geometry analytically (continuity, tangency, curvature, grade, stationing); earthworks against known solids and independent section/12d calculations; spatial intersections against synthetic polygons including batter footprints; hydrology against known drainage networks and independent delineation. Predeclare tolerances and justify them by numerical method and data accuracy. Separate model discrepancy from input uncertainty. Test convergence, degenerate cases and infeasible optimisation.

Catchment area is a screening proxy, not discharge or structure sizing. Record incomplete upstream coverage, crossing skew, channel/floodplain width, formation and bed levels, uncertainty and structure cost ranges. Avoid double counting floodplain and crossing allowances. Detailed hydrology/hydraulics and engineer review remain necessary.

Qualification levels: analytic/synthetic, independent numerical comparison, representative project comparison, native 12d/TUFLOW acceptance. Never imply a later level from earlier evidence. Maintain discrepancy register (#14).

Formation validation must include independent side-specific cut/fill, height-band and spatial-zone selection, transition boundaries, daylight failures and material conservation. See [formation contracts](FORMATION.md).


Architecture acceptance witnesses are indexed in [ARC register](ARCHITECTURE_REGISTER.md); ARCH-L (#29) coordinates their independent qualification and discrepancies. Vendor documentation is feature evidence only, not native interoperability or numerical acceptance. Report fidelity/coverage and uncertainty per evaluator. Final assessment must be independent of the optimiser, including full selected-treatment footprint and constraint recheck.
