# Rail cant and conveyor transfer screening

## Synthetic controls declared before implementation

Apply the [stationing](adr/0001-stationing.md) and [network](adr/0014-network-and-ownership.md)
conventions. Use absolute 1e-9 m for rail coordinates and elevations and
1e-12 for dimensionless crossfall and radians. These are local binary64
roundoff checks at metre-scale distances. Compare rail and movement
identities, case memberships, applicability and evidence outcomes exactly.

| Control | Independent expectation |
| --- | --- |
| Rail section | An eastbound pivot at centreline station 40 m, offset +0.25 m and level 10 m, with rail offsets −0.75 m and +0.75 m and left minus right difference +0.15 m. The physical right rail is at (40, −0.75, 9.90) m and left at (40, +0.75, 10.05) m. Grade across the section is +0.1 canonically and −0.1 in reverse. Reversal preserves both physical rail identities and coordinates. |
| Rail evidence | Missing matching pivot sample remains unresolved. Reject stale pivot records, unspecified horizontal span and road-level pivot defaults. |
| Conveyor operating case | Two distinct flights and one authored transfer. Empty evidence passes for all three subjects. Missing loaded evidence for just the transfer leaves the loaded case unresolved even when its two flight checks pass. |
| Directed stage activation | Closing the egress link, port or transfer makes the existing transfer unavailable without deleting its identity or creating connectivity in the opposite direction. Unknown stage activation leaves the result unresolved. |
| Criteria applicability | Approved synthetic road criteria are inapplicable to rail and conveyor. No mechanical limit follows from the road criterion or from proximity of flight endpoints. |

## Rail section

Bind `RailCant` to a previously resolved alignment station through a
`SampleQuery`, a referenced cant model, and two stable physical rail
identities. Resolve display station equations before building that query.
The project supplies the frame and datum, the signed horizontal offsets
and measurement span, and the applicable model evidence. The model
specifies the elevation of a named railhead or track-formation reference
at the stated physical pivot. An approved mapping must establish that
pivot level. `AlignmentSample` supplies plan-centreline coordinates,
canonical heading and the declared pivot elevation.

`resolve_rail_cant` computes a single planar cross-section. The elevation
at offset `u` is the pivot elevation plus
`(u − pivot_u_m) × (left_minus_right_m / horizontal_span_m)`.
The roll is the arctangent of the crossfall. The horizontal offset is
projected along the canonical left normal. Head order is physical canonical
left, then right. A reverse request negates traversal offsets, crossfall and
roll while retaining rail IDs, canonical offsets, world coordinates and
the source query. A missing pivot sample or separation lost to numeric
precision leaves the result unverified. Inconsistent
query or project metadata is rejected. The passed geometry conversion does
not establish cant design limits, track gauge, turnout performance, or
native 12d equivalence.

## Conveyor transfer

Author a `ConveyorTransfer` with unique identity, the exact ingress and
egress ports, and separate directed flight and alignment identities. Each
supported flight covers a complete canonical alignment. Each port binds a
carry-belt query on the appropriate endpoint and inward approach in the
common ground frame and vertical datum. The direction check uses authored
canonical traversal. The world location of a crossing or adjacent endpoint
does not create a transfer. The caller establishes any required vertical
drop, support relation or mechanical fit through specialist evidence.

Pin `TransferActivation` to the stage and authored transfer. Its five
flags refer to the two directed flight incidences, their ports and the
transfer itself. Only evidenced stage state can demonstrate activation.
A known closure fails traversability while keeping the transfer and
check identities. Use separate `ConveyorCase` revisions for distinct
loaded and empty cases and for other operating changes. In
`screen_transfer`, each of the two flights and the transfer needs its own
`MechanicalCheck` with a specialist source, pinned to the exact transfer
revision, stage and case. A foreign subject or ambiguous duplicate in that
scope is rejected. Rows on different revisions, stages or cases never
supply the current checks. Required missing or inapplicable specialist
evidence yields unverified, with any definitive failure retained.

Issue #16 implements these portable screening controls under ADR 0001 and
ADR 0014. Use asset-specific approved criteria through the
[scalar criteria interface](CRITERIA.md). These interfaces contain no
mechanical force, drive, braking, alignment tolerance, or other operating
defaults. The repository does not authenticate external evidence.
Representative asset qualification, dynamics and coupled operation, and
[native validation](NATIVE_VALIDATION.md) require separate evidence.
