# Roadmap and parallel work fronts

M0: governance #1 and contracts #2. No implementation merges before protection and agreed contracts.
M1: horizontal #4 and vertical #5; M2: interchange #6; M3: standards #3 and GIS #7; M4: earthworks #8; M5: waterways #9; M6: vertical optimisation #11; M7: horizontal #12; M8: integrated #13; M9: qualification #14; M10: asset extensions #16. Cost #10 and usability #15 support all stages.

| Front | Issues | Dependencies |
|---|---|---|
| Foundation | #1 #2 | none |
| Standards | #3 | #2 for implementation |
| Geometry | #4 #5 | #2 |
| Interchange | #6 | #2; #4 #5 for full round-trip |
| Spatial | #7 | #2 |
| Earthworks | #8 | #4 #5 #7 |
| Hydrology | #9 | #2 #7 |
| Cost | #10 | #2 |
| Optimisation | #11 #12 #13 | #3–#10 as applicable |
| Assurance | #14 | start controls now; qualify each front |
| UX | #15 | #2; integrate progressively |
| Other assets | #16 | shared engine qualification |

Parallelise research, analytic fixtures and interface proposals immediately; coordinate shared contract changes with #2. Each agent owns a bounded issue and branch. Integration owner reviews dependency order and resolves conflicts. No unapproved merge.

Acceptance targets (proposed, refine before implementation): exact analytic geometry within declared floating-point tolerance; zero hard-constraint violations in accepted alternatives; volume convergence under station refinement; complete crossing inventory on synthetic controls; editable 12d round-trip within pre-agreed tolerances; deterministic reruns with recorded inputs and seeds. Set representative runtime and memory targets after baseline measurements, not arbitrary promises.

## Architecture decision gate (M0)

#2 coordinates ARCH-A–L (#18–#29): see [decision/acceptance matrix](ARCHITECTURE_REGISTER.md). A, D, E, I and J can start independently; B/C follow A, F follows C, G follows D, H integrates A–G, K follows I, L starts controls early and reviews all final contracts. Research may proceed in parallel; implementation issue ownership is unchanged. Resolve blocking decisions before dependent implementation merges. Qualification witnesses are proposal-level until executed.
