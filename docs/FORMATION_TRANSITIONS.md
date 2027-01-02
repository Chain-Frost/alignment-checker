# Automatic formation transitions

`derive_formation_transitions` handles station-controlled changes between resolved
side treatments in [ADR 0008](adr/0008-conditional-formation.md). Both the
selection rules and transition approvals are project inputs. All stations and
window distances use canonical horizontal ground metres. Approval records pin
the alignment, template, selection rule set, side, directed treatment pair,
endpoint policy and, where relevant, interpolation method.

1. Resolve the project-approved treatments and selection rules in a common
   `SectionModel` for one asset and stage. Give each side complete selector
   coverage through the alignment's terminal station. This derivation supports
   a single height predicate per side, independent of the opposite side. The
   caller resolves any source templates into the common template revision and
   maps their approved treatments into its typed geometry and material scope.
   For cross-template changes, that mapping needs project review of both
   endpoint component bindings, layers, and quantity ownership. Template
   mapping and approval verification belong to the project resolver.
2. Supply one `TransitionRule` per approved side and ordered treatment pair,
   with approved distances before and after the seam. Use positive distances
   on both sides of a continuous transition. An abrupt change uses two zero
   distances and an explicit abrupt approval. Both approaches at that station
   retain their own section geometries.
3. Use the returned model in the existing section and corridor workflows.
   Its `station_boundaries()` includes every derived limit. For sampled
   transition verification, follow [the existing assessment
   procedure](TRANSITIONS.md). Preserve the source approval catalogue so that
   a generated transition's identity can be traced to its approval revision
   and canonical seam station.

Eligibility is conditional on the common height predicate actually holding.
The derivation partitions the alignment at exact station bounds, uses the
highest declared selection priority and coalesces consecutive intervals with
the same winning treatment. It rejects gaps through the terminal station,
ties between treatments, point-only changes, transitions with no approval,
and same-side windows that overlap or touch. It also rejects continuous
treatment pairs with different ordered slots or daylight permissions and
wall treatments. The approved continuous window is used as supplied, without
clipping. Independent left and right windows can run at the same station.

Zone- and height-triggered transition discovery, new blends with incompatible
component paths, wall transitions, and combining authored and derived binding
inventories require separate resolution. The output is screening input.
Evaluate actual height eligibility, terrain and daylight support at the
required sections. Resolve geometry and topology events, continuous coverage,
full swept footprint, exclusions and quantity convergence with the applicable
corridor checks.

## Synthetic controls

The left platform widens from 2 to 4 m across a detected seam at 50 m. The approved
window is 48–53 m and weights are linear over those 5 m. With the right width
fixed at 2 m and both 2H:1V batters meeting level ground 1 m below the platform,
gross fill area is 6, 7 and 8 m² at 48, 50.5 and 53 m. Each batter contributes
1 m². The abrupt alternative gives separate 2 and 4 m half-widths at 50 m.
The tests check lengths and areas to absolute tolerances of 1e-9 m and 1e-9 m²,
with exact station and approval identities. They also exercise approved priority,
uncovered and tied selectors, scope revisions, overlapping windows, rounding
collapse and incompatible paths. [Native comparison remains tracked under
#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
