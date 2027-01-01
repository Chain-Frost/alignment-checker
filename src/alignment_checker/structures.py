"""Reconcile declared structural displacement against partitioned earthworks."""

from dataclasses import dataclass
from enum import StrEnum, auto
from math import fsum

from alignment_checker._validation import finite_number
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.earthworks import EarthworksReach, QuantityKey, SectionSlice, Volume, total_partition
from alignment_checker.formation import HeightCondition, StationSpan
from alignment_checker.geometry import Approach


class StructureKind(StrEnum):
    """Identify the supported construction ownership roles."""

    BRIDGE = auto()
    RETAINING_WALL = auto()


def _check_refs(project_id: str, *refs: RevisionRef) -> None:
    if any(type(ref) is not RevisionRef or ref.project_id != project_id for ref in refs):
        raise ValueError("Expected revisions in the ownership project")


def _check_quantity_key(key: QuantityKey, project_id: str) -> None:
    if type(key) is not QuantityKey or type(key.condition) is not HeightCondition or type(key.layer) is not bool:
        raise TypeError("Expected a typed earthworks quantity key")
    _check_refs(project_id, key.item, key.state)


@dataclass(frozen=True, slots=True)
class StructuralVolume:
    """Store one independently measured structural item, in cubic metres.

    The measurement revision identifies the quantity evidence for the whole
    associated construction event. Item and material-state revisions carry
    the physical scope and measurement basis.
    """

    measurement: RevisionRef
    item: RevisionRef
    material_state: RevisionRef
    volume_m3: float

    def __post_init__(self) -> None:
        """Require local revision pins and a positive, finite measurement."""
        if type(self.measurement) is not RevisionRef:
            raise TypeError("Expected a structural measurement revision")
        _check_refs(self.measurement.project_id, self.item, self.material_state)
        volume = finite_number(self.volume_m3, "structural volume in m³")
        if volume <= 0:
            raise ValueError("Structural volume must be positive")
        object.__setattr__(self, "volume_m3", volume)


@dataclass(frozen=True, slots=True)
class ConstructionEvent:
    """Declare replacement and separate installed items for one pinned event.

    Parameters
    ----------
    ref, owner : RevisionRef
        Distinct lifecycle event identity and physical structural work owner.
    kind : StructureKind
        Primary bridge or auxiliary retaining wall.
    start : EngineeringLocation
        Canonical start in the same alignment revision and frame as the baseline.
    span : StationSpan
        Exact support, including the end only when it terminates the inventory.
    stage, operating_case : RevisionRef
        Same stage and case as the baseline earthworks being displaced.
    displaced_keys : tuple of QuantityKey
        Complete baseline item scopes actually displaced throughout this event.
        Any unaffected side, layer, drainage or material scope is omitted.
    structural_volumes : tuple of StructuralVolume
        Independent quantities for this event, at most one per physical item.
    """

    ref: RevisionRef
    owner: RevisionRef
    kind: StructureKind
    start: EngineeringLocation
    span: StationSpan
    stage: RevisionRef
    operating_case: RevisionRef
    displaced_keys: tuple[QuantityKey, ...]
    structural_volumes: tuple[StructuralVolume, ...]

    def __post_init__(self) -> None:
        """Validate event identity, scope and declared quantity inventories."""
        if type(self.ref) is not RevisionRef or type(self.kind) is not StructureKind:
            raise TypeError("Expected a construction event revision and kind")
        if type(self.start) is not EngineeringLocation or type(self.span) is not StationSpan:
            raise TypeError("Expected a canonical start and station span")
        if self.start.s_m != self.span.start_m:
            raise ValueError("Event location and station span disagree")
        project_id = self.ref.project_id
        _check_refs(
            project_id, self.owner, self.start.alignment, self.start.spatial_context, self.stage, self.operating_case
        )
        if self.ref.entity_id == self.owner.entity_id:
            raise ValueError("Construction event and work owner require distinct identities")
        if type(self.displaced_keys) is not tuple or not self.displaced_keys:
            raise ValueError("Expected an immutable nonempty displacement scope")
        for key in self.displaced_keys:
            _check_quantity_key(key, project_id)
        if len(set(self.displaced_keys)) != len(self.displaced_keys):
            raise ValueError("Duplicate displaced earthworks key")
        if (
            type(self.structural_volumes) is not tuple
            or not self.structural_volumes
            or any(type(volume) is not StructuralVolume for volume in self.structural_volumes)
        ):
            raise ValueError("Expected independently measured structural volumes")
        _check_refs(project_id, *(volume.measurement for volume in self.structural_volumes))
        if len({volume.item.entity_id for volume in self.structural_volumes}) != len(self.structural_volumes):
            raise ValueError("Duplicate structural item in event")


@dataclass(frozen=True, slots=True)
class DisplacedVolume:
    """Link a removed baseline volume to the accountable replacement event."""

    event: RevisionRef
    volume: Volume


@dataclass(frozen=True, slots=True)
class ReachOwnership:
    """Assign all baseline volumes in one reach to retained or displaced scope."""

    baseline: EarthworksReach
    retained: tuple[Volume, ...]
    displaced: tuple[DisplacedVolume, ...]


@dataclass(frozen=True, slots=True)
class ConstructionOwnership:
    """Keep baseline reconciliation and separate structural items by event."""

    reaches: tuple[ReachOwnership, ...]
    events: tuple[ConstructionEvent, ...]
    baseline: tuple[Volume, ...]
    retained: tuple[Volume, ...]
    displaced: tuple[Volume, ...]


def _validated_volumes(reach: EarthworksReach) -> dict[QuantityKey, Volume]:
    if (
        type(reach) is not EarthworksReach
        or type(reach.sections) is not tuple
        or len(reach.sections) < 2
        or any(type(section) is not SectionSlice for section in reach.sections)
    ):
        raise ValueError("Expected an integrated reach with endpoint evidence")
    first, last = reach.sections[0], reach.sections[-1]
    if (
        first.sample.query.approach is not Approach.FROM_HIGHER_S
        or last.sample.query.approach is not Approach.FROM_LOWER_S
    ):
        raise ValueError("Expected inward one-sided reach endpoints")
    context = first.result.request
    project_id = context.location.alignment.project_id
    _check_refs(project_id, reach.owner)
    if reach.sampled_envelope.frame.ref != context.location.spatial_context:
        raise ValueError("Earthworks envelope frame differs from the reach")
    if type(reach.volumes) is not tuple:
        raise TypeError("Expected immutable baseline volumes")
    volumes: dict[QuantityKey, Volume] = {}
    item_keys: set[tuple[str, str, HeightCondition, bool]] = set()
    for volume in reach.volumes:
        if type(volume) is not Volume:
            raise TypeError("Expected a typed earthworks volume")
        _check_quantity_key(volume.key, project_id)
        key = volume.key
        identity = (key.item.entity_id, key.state.entity_id, key.condition, key.layer)
        if identity in item_keys:
            raise ValueError("Duplicate baseline earthworks key within reach")
        item_keys.add(identity)
        if finite_number(volume.volume_m3, "baseline volume in m³") <= 0:
            raise ValueError("Baseline volume must be positive")
        volumes[volume.key] = volume
    return volumes


def _totals(volumes: list[Volume]) -> tuple[Volume, ...]:
    amounts: dict[QuantityKey, list[float]] = {}
    for volume in volumes:
        amounts.setdefault(volume.key, []).append(volume.volume_m3)
    return tuple(Volume(key, fsum(values)) for key, values in amounts.items())


def account_replacements(
    reaches: tuple[EarthworksReach, ...],
    events: tuple[ConstructionEvent, ...],
    *,
    start_m: float,
    end_m: float,
) -> ConstructionOwnership:
    """Assign pre-partitioned baseline quantities to retained or displaced work.

    Parameters
    ----------
    reaches : tuple of EarthworksReach
        A contiguous, ordered baseline with explicit one-sided events. The
        caller supplies complete independently evaluated earthworks in one
        alignment, frame, stage and operating case.
    events : tuple of ConstructionEvent
        An immutable replacement inventory in any order. Each declared key
        must be present in every reach covered by its event.
    start_m, end_m : float
        Exact limits of the inventory in canonical horizontal metres.

    Returns
    -------
    ConstructionOwnership
        Baseline, retained and displaced volume totals, detailed reach
        assignments and source structural event quantities. Geometry,
        footprint, clearance and design checks are outside this ledger.
    """
    if type(reaches) is not tuple or type(events) is not tuple or any(type(e) is not ConstructionEvent for e in events):
        raise TypeError("Expected immutable reach and construction event inventories")
    inventories = tuple(_validated_volumes(reach) for reach in reaches)
    baseline = total_partition(reaches, start_m=start_m, end_m=end_m)
    boundaries = {reach.sections[0].station_m: index for index, reach in enumerate(reaches)}
    boundaries[end_m] = len(reaches)
    scope = reaches[0].sections[0].result.request
    if any(reach.sections[0].result.request.reference_level != scope.reference_level for reach in reaches):
        raise ValueError("Incompatible baseline reference level revisions")

    assignments: list[dict[QuantityKey, RevisionRef]] = [{} for _ in reaches]
    bridge_ownership: set[int] = set()
    structural_items: list[set[str]] = [set() for _ in reaches]
    event_ids: set[str] = set()
    measurements: set[str] = set()
    ordered = tuple(sorted(events, key=lambda event: (event.span.start_m, event.span.end_m, event.ref.entity_id)))
    for event in ordered:
        if (
            event.start.alignment != scope.location.alignment
            or event.start.spatial_context != scope.location.spatial_context
            or event.stage != scope.stage
            or event.operating_case != scope.operating_case
        ):
            raise ValueError("Construction event differs from the baseline context")
        if event.ref.entity_id in event_ids:
            raise ValueError("Duplicate construction event identity")
        event_ids.add(event.ref.entity_id)
        for volume in event.structural_volumes:
            if volume.measurement.entity_id in measurements:
                raise ValueError("Duplicate structural measurement identity")
            measurements.add(volume.measurement.entity_id)

        span = event.span
        if span.start_m not in boundaries or span.end_m not in boundaries:
            raise ValueError("Split the baseline at every construction event boundary")
        if span.includes_end != (span.end_m == end_m):
            raise ValueError("Include a construction event end only at the terminal station")
        structural = {volume.item.entity_id for volume in event.structural_volumes}
        for index in range(boundaries[span.start_m], boundaries[span.end_m]):
            inventory, assigned = inventories[index], assignments[index]
            if event.kind is StructureKind.BRIDGE:
                if index in bridge_ownership:
                    raise ValueError("Overlapping primary bridge ownership")
                bridge_ownership.add(index)
            if structural & (structural_items[index] | {key.item.entity_id for key in inventory}):
                raise ValueError("Overlapping structural item ownership")
            structural_items[index].update(structural)
            for key in event.displaced_keys:
                if key not in inventory:
                    raise ValueError("Incomplete displaced item coverage in baseline reach")
                if key in assigned:
                    raise ValueError("Overlapping displaced item ownership")
                assigned[key] = event.ref

    details: list[ReachOwnership] = []
    retained: list[Volume] = []
    displaced: list[Volume] = []
    for reach, assigned in zip(reaches, assignments, strict=True):
        remaining = tuple(volume for volume in reach.volumes if volume.key not in assigned)
        replaced = tuple(
            DisplacedVolume(assigned[volume.key], volume) for volume in reach.volumes if volume.key in assigned
        )
        details.append(ReachOwnership(reach, remaining, replaced))
        retained.extend(remaining)
        displaced.extend(row.volume for row in replaced)
    return ConstructionOwnership(tuple(details), ordered, baseline, _totals(retained), _totals(displaced))
