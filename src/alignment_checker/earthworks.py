"""Integrate gross section quantities along canonical horizontal ground distance."""

from dataclasses import dataclass, replace
from itertools import pairwise
from math import cos, fsum, pi, sin

from shapely import Polygon

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.formation import (
    HeightCondition,
    MaterialPolygon,
    SectionResult,
    Side,
    Transition,
    TransitionKind,
)
from alignment_checker.geometry import AlignmentSample, Approach, SampleQuery
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import FramedPolygon, validate_area_geometry


@dataclass(frozen=True, slots=True)
class QuantityKey:
    """Keep the physical item, material state and placement basis distinct."""

    item: RevisionRef
    state: RevisionRef
    condition: HeightCondition
    layer: bool


@dataclass(frozen=True, slots=True)
class Volume:
    """Estimated positive geometric volume in the stated material basis."""

    key: QuantityKey
    volume_m3: float


@dataclass(frozen=True, slots=True)
class SectionSlice:
    """Keep placed layers separate from gross cut/fill polygons at a station."""

    result: SectionResult
    sample: AlignmentSample
    layers: tuple[MaterialPolygon, ...] = ()

    def __post_init__(self) -> None:
        """Require completed evidence and immutable inputs."""
        if type(self.result) is not SectionResult or self.result.status is not RuleStatus.PASS:
            raise ValueError("Only complete passing section evaluations may be integrated")
        if type(self.sample) is not AlignmentSample or self.sample.query.location != self.result.request.location:
            raise ValueError("Source sample must match the section location")
        if type(self.layers) is not tuple or any(type(p) is not MaterialPolygon for p in self.layers):
            raise TypeError("Expected a tuple of layer polygons")
        for layer in self.layers:
            if (
                layer.condition is not HeightCondition.FILL
                or layer.item.project_id != self.result.request.location.alignment.project_id
            ):
                raise ValueError("Layers require local project placement identities")

    @property
    def station_m(self) -> float:
        """Return the canonical position in ground metres."""
        return self.result.request.location.s_m


@dataclass(frozen=True, slots=True)
class EarthworksReach:
    """Quantities and piecewise linear plan envelope for a single partition.

    The polygon is a screening approximation. Independent evidence of
    interpolation coverage is required before claiming footprint clearance.
    """

    owner: RevisionRef
    sections: tuple[SectionSlice, ...]
    volumes: tuple[Volume, ...]
    sampled_envelope: FramedPolygon

    @property
    def cut_m3(self) -> float:
        """Return gross cut before bulking or reuse."""
        return fsum(v.volume_m3 for v in self.volumes if v.key.condition is HeightCondition.CUT)

    @property
    def fill_m3(self) -> float:
        """Return gross fill excluding the independent layer ledger."""
        return fsum(v.volume_m3 for v in self.volumes if v.key.condition is HeightCondition.FILL and not v.key.layer)


type XY = tuple[float, float]


def _sample(geometry: AlignmentGeometry, section: SectionSlice, approach: Approach) -> AlignmentSample:
    req = section.result.request
    profile = geometry.profile
    query = SampleQuery(
        req.location, req.reference_level, profile.kind, profile.component_id, profile.vertical_datum, approach
    )
    sample = geometry.sample(query)
    if sample != section.sample:
        raise ValueError("Source sample differs from the resolved alignment or required approach")
    if req.design_pivot.z_m - req.design_pivot.u_m * req.crossfall != sample.elevation_m:
        raise ValueError("Pivot and crossfall disagree with the evaluated profile")
    return sample


def _extent(section: SectionSlice) -> tuple[float, float]:
    offsets = [p.u_m for side in section.result.sides for line in side.breaklines for p in line.points]
    return min(offsets), max(offsets)


def _measure(
    section: SectionSlice, sample: AlignmentSample, area_tolerance_m2: float
) -> tuple[dict[QuantityKey, float], XY, XY]:
    right, left = _extent(section)
    k = sample.curvature_per_m
    if not right <= 0 <= left or right == left or max(k * right, k * left) >= 1:
        raise ValueError("Invalid or folded section width")
    measures: dict[QuantityKey, list[float]] = {}
    for layer, polygons in ((False, section.result.materials), (True, section.layers)):
        seen: list[Polygon] = []
        for material in polygons:
            shape = Polygon([(p.u_m, p.z_m) for p in material.ring])
            validate_area_geometry(shape)
            if abs(shape.area - material.area_m2) > area_tolerance_m2:
                raise ValueError("Reported area differs from the material polygon")
            if shape.bounds[0] < right or shape.bounds[2] > left:
                raise ValueError("Material extends beyond the supplied breaklines")
            if any(shape.relate_pattern(other, "T********") for other in seen):
                raise ValueError("Overlapping material interiors in the same ledger")
            seen.append(shape)
            key = QuantityKey(material.item, material.material_state, material.condition, layer)
            # Offset u is positive left. The plan Jacobian is 1 - k*u.
            effective = finite_number(shape.area * (1 - k * shape.centroid.x), "weighted area")
            if effective <= 0:
                raise ValueError("Weighted section area is not representable")
            measures.setdefault(key, []).append(effective)

    def point(offset: float) -> XY:
        return sample.east_m - offset * sin(sample.heading_rad), sample.north_m + offset * cos(sample.heading_rad)

    return {key: fsum(values) for key, values in measures.items()}, point(right), point(left)


def integrate_reach(
    geometry: AlignmentGeometry,
    sections: tuple[SectionSlice, ...],
    *,
    owner: RevisionRef,
    envelope: RevisionRef,
    area_tolerance_m2: float,
    transitions: tuple[tuple[Side, Transition], ...] = (),
) -> EarthworksReach:
    """Integrate one event-free partition by the average end area method.

    Parameters
    ----------
    geometry : AlignmentGeometry
        Pinned plan and profile in one ground frame.
    sections : tuple of SectionSlice
        Ordered, complete, centreline-pivot sections under one treatment.
        Include all sampling points and split at all mandatory events.
    owner, envelope : RevisionRef
        Physical quantity owner and revision for the sampled plan polygon.
    area_tolerance_m2 : float
        Absolute check on reported polygon area in square metres. The
        geometric area is used for integration regardless of this check.
    transitions : tuple of side and transition pairs
        Continuous transitions covering this reach. Each affected
        side must retain the same transition reference in its evidence.

    Returns
    -------
    EarthworksReach
        Geometric volumes in cubic metres, before material conversion.

    Raises
    ------
    ValueError
        For stale evidence, invalid partitions, overlaps or folded geometry.
    """
    if type(geometry) is not AlignmentGeometry or type(owner) is not RevisionRef or type(envelope) is not RevisionRef:
        raise TypeError("Expected pinned geometry, owner and envelope")
    if type(sections) is not tuple or len(sections) < 2 or any(type(s) is not SectionSlice for s in sections):
        raise ValueError("At least two ordered sections required")
    tol = finite_number(area_tolerance_m2, "area_tolerance_m2")
    if tol < 0 or owner.project_id != geometry.project.project_id:
        raise ValueError("Invalid area tolerance or owner")
    if any(b.station_m <= a.station_m for a, b in pairwise(sections)):
        raise ValueError("Section stations must increase strictly")
    first = sections[0].result
    _, frame = geometry.project.resolve(first.request.location)
    start = _sample(geometry, sections[0], Approach.FROM_HIGHER_S)
    end = _sample(geometry, sections[-1], Approach.FROM_LOWER_S)
    if (start.plan_element_id, start.profile_element_id) != (end.plan_element_id, end.profile_element_id):
        raise ValueError("Split the reach at every plan and profile element boundary")
    blends: dict[Side, Transition] = {}
    for side, change in transitions:
        if (
            type(side) is not Side
            or type(change) is not Transition
            or side in blends
            or change.kind is not TransitionKind.CONTINUOUS
            or change.start_m > sections[0].station_m
            or change.end_m < sections[-1].station_m
        ):
            raise ValueError("Expected one covering continuous transition per changing side")
        blends[side] = change
    initial = {side.side: side.rules for side in first.sides}
    edges: list[tuple[XY, XY]] = []
    parts: dict[QuantityKey, list[float]] = {}
    previous: dict[QuantityKey, float] = {}
    previous_station = sections[0].station_m
    previous_k = start.curvature_per_m
    for index, section in enumerate(sections):
        result = section.result
        req = result.request
        if (
            replace(
                req,
                location=first.request.location,
                design_pivot=first.request.design_pivot,
                crossfall=first.request.crossfall,
            )
            != first.request
        ):
            raise ValueError("Section context changed inside a reach")
        for evaluated in result.sides:
            blend = blends.get(evaluated.side)
            if blend is None:
                if evaluated.rules != initial[evaluated.side]:
                    raise ValueError("Split at every treatment boundary")
            else:
                sources = evaluated.evidence.sources
                if (
                    blend.ref not in sources
                    or (blend.source not in sources and blend.target not in sources)
                    or (section.station_m == blend.start_m and blend.source not in sources)
                    or (section.station_m == blend.end_m and blend.target not in sources)
                ):
                    raise ValueError("Missing continuous transition evidence")
        sample = end if index == len(sections) - 1 else _sample(geometry, section, section.sample.query.approach)
        current, right, left = _measure(section, sample, tol)
        edges.append((right, left))
        if index:
            length = section.station_m - previous_station
            if max(abs(previous_k), abs(sample.curvature_per_m)) * length >= pi / 2:
                raise ValueError("Refine the curved envelope below a quarter turn per panel")
            # Enclose linear curvature and both interpolated edge offsets
            # over this entire panel, including their interior product.
            limits = (*_extent(section), *_extent(sections[index - 1]))
            if any(k * u >= 1 for k in (previous_k, sample.curvature_per_m) for u in limits):
                raise ValueError("Potentially folded panel, refine the reach")
            for key in dict.fromkeys((*previous, *current)):
                value = (previous.get(key, 0) * 0.5 + current.get(key, 0) * 0.5) * length
                if not value > 0:
                    raise ValueError("Unrepresentable volume increment")
                parts.setdefault(key, []).append(finite_number(value, "volume"))
        previous, previous_station, previous_k = current, section.station_m, sample.curvature_per_m
    ring = [a for a, _ in edges] + [b for _, b in reversed(edges)]
    polygon = FramedPolygon(envelope, frame, Polygon(ring))
    volumes = tuple(Volume(key, fsum(values)) for key, values in parts.items())
    return EarthworksReach(owner, sections, volumes, polygon)


def total_partition(reaches: tuple[EarthworksReach, ...], *, start_m: float, end_m: float) -> tuple[Volume, ...]:
    """Total a contiguous sequence of independently owned earthworks reaches.

    Parameters
    ----------
    reaches : tuple of EarthworksReach
        One ordered partition for a single alignment, stage and operating case.
        Adjacent reaches share a station, with one-sided limits evaluated separately.
    start_m, end_m : float
        Required extent in canonical horizontal metres.

    Returns
    -------
    tuple of Volume
        Totals by physical item, state, condition and placement basis. Never
        add baseline and replacement quantities over the same interval.
    """
    cursor = finite_number(start_m, "start_m")
    end = finite_number(end_m, "end_m")
    if type(reaches) is not tuple or not reaches or end <= cursor or cursor < 0:
        raise ValueError("Expected a nonempty positive partition")
    totals: dict[QuantityKey, list[float]] = {}
    context = reaches[0].sections[0].result.request
    for reach in reaches:
        first = reach.sections[0].result.request
        if (
            first.location.alignment,
            first.location.spatial_context,
            first.asset,
            first.stage,
            first.operating_case,
            first.assessment_policy,
            first.terrain,
        ) != (
            context.location.alignment,
            context.location.spatial_context,
            context.asset,
            context.stage,
            context.operating_case,
            context.assessment_policy,
            context.terrain,
        ):
            raise ValueError("Incompatible partition contexts")
        if reach.sections[0].station_m != cursor or reach.sections[-1].station_m <= cursor:
            raise ValueError("Station gap or ownership overlap")
        cursor = reach.sections[-1].station_m
        for volume in reach.volumes:
            totals.setdefault(volume.key, []).append(volume.volume_m3)
    if cursor != end:
        raise ValueError("Incomplete or excessive partition extent")
    return tuple(Volume(key, fsum(values)) for key, values in totals.items())
