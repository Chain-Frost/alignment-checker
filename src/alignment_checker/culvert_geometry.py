"""Derive preliminary culvert geometry on surveyed tangent road embankments."""

from dataclasses import dataclass
from fractions import Fraction
from math import atan, hypot, pi
from typing import TYPE_CHECKING

from shapely import Point

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef
from alignment_checker.events import WitnessScope
from alignment_checker.formation import AssetKind, ComponentOperator, HeightCondition, Side
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.moving_daylight import MovingDaylightCell, discover_moving_daylight
from alignment_checker.sections import SideTreatment
from alignment_checker.survey_daylight import SurveyMesh, survey_witnesses
from alignment_checker.vertical import GradeLine, ReferenceOffset
from alignment_checker.waterways import ContactType, CrossingInventory, CrossingKey, CrossingOccurrence, DrainageBasis

if TYPE_CHECKING:
    from alignment_checker.culvert_screen import CrossingLevels


@dataclass(frozen=True, slots=True)
class ToeInvertPolicy:
    """Source of invert recesses below surveyed toe RLs, in vertical metres."""

    ref: RevisionRef
    inlet_side: Side
    inlet_recess_m: float
    outlet_recess_m: float


@dataclass(frozen=True, slots=True)
class SiteLevel:
    """Independently established level bound to the exact site derivation and datum."""

    name: str
    elevation_m: float
    datum: str
    geometry: RevisionRef
    source: RevisionRef


@dataclass(frozen=True, slots=True)
class CulvertEnd:
    """Toe position in canonical ground metres and levels in the site datum."""

    side: Side
    station_m: float
    offset_m: float
    ground_rl_m: float
    invert_rl_m: float


@dataclass(frozen=True, slots=True)
class CulvertGeometry:
    """One straight, toe-to-toe screening geometry and its level provenance."""

    ref: RevisionRef
    key: CrossingKey
    profile: RevisionRef
    formation: RevisionRef
    rule_set: RevisionRef
    terrain: RevisionRef
    stage: RevisionRef
    scenario: RevisionRef
    frame: RevisionRef
    road_reference: ReferenceOffset
    datum: str
    length_m: float
    inlet: CulvertEnd
    outlet: CulvertEnd
    invert_policy: ToeInvertPolicy
    levels_m: tuple[tuple[str, float], ...]
    supplementary_levels: tuple[SiteLevel, ...]

    @property
    def inlet_invert_m(self) -> float:
        """Return inlet invert RL in metres in the declared datum."""
        return self.inlet.invert_rl_m

    @property
    def outlet_invert_m(self) -> float:
        """Return outlet invert RL in metres in the declared datum."""
        return self.outlet.invert_rl_m

    def to_crossing_levels(self) -> CrossingLevels:
        """Build the optional hydraulic screen input with exact occurrence binding."""
        from alignment_checker.culvert_screen import CrossingLevels

        return CrossingLevels(self.key, self.profile, self.formation, AssetKind.ROAD, self.datum, self.levels_m)


def _fixed_treatments(scope: WitnessScope) -> dict[Side, SideTreatment]:
    model = scope.model
    profile = scope.geometry.profile
    operators = {p.slot: p.component.operator for p in model.template.components}
    probes = {probe.ref: probe for probe in model.probes}
    treatments = {t.ref: t for t in model.treatments}
    resolved: dict[Side, SideTreatment] = {}
    if scope.asset is not AssetKind.ROAD or model.transitions:
        raise ValueError("Expected a road with fixed, nontransitioning side treatments")
    for side in Side:
        rules = [r for r in model.rules if r.side is side and r.asset is scope.asset]
        if len(rules) != 1:
            raise ValueError("Each road side requires exactly one fixed treatment rule")
        rule = rules[0]
        probe = probes[rule.height_probe]
        treatment = treatments[rule.treatment]
        if (
            rule.zone is not None
            or rule.condition is not HeightCondition.FILL
            or rule.height_band is None
            or (rule.height_band.lower_m, rule.height_band.upper_m) != (0, None)
            or (rule.stations.start_m, rule.stations.end_m) != (0, profile.plan_length_m)
            or (probe.reference, probe.u_m, probe.reference_offset_m) != (profile.level_model, 0, 0)
            or len(treatment.legs) != 1
            or operators[treatment.legs[0].slot] is not ComponentOperator.BATTER
            or treatment.legs[0].rise_m >= 0
        ):
            raise ValueError("Expected an unzoned fill rule using the subgrade axis and one descending batter")
        resolved[side] = treatment
    return resolved


def _toe(cell: MovingDaylightCell, station: Fraction, treatment: SideTreatment) -> Fraction:
    toe = cell.offset_at(station)
    witness = cell.witness
    if cell.issue is not None or toe is None or witness is None or cell.treatment != treatment.ref:
        raise ValueError("First daylight is unsupported or terrain coverage is incomplete")
    width = Fraction(treatment.width_m)
    if not width < toe < width + Fraction(treatment.legs[0].run_m):
        raise ValueError("Expected first daylight in the interior of the fill batter")
    span = Fraction(witness.end_m) - Fraction(witness.start_m)
    t = (station - Fraction(witness.start_m)) / span
    side = next(w for w in witness.sides if w.side is cell.side)
    signs: list[tuple[Fraction, Fraction]] = []
    for run in side.runs:
        for knot in run:
            u0, u1 = knot.offsets_m
            z0, z1 = knot.signed_heights_m
            signs.append((u0 + (u1 - u0) * t, z0 + (z1 - z0) * t))
    interior = [(u, z) for u, z in signs if u < toe]
    exterior = next((z for u, z in signs if u > toe), None)
    if not interior or interior[0][0] != 0 or any(z >= 0 for _, z in interior) or exterior is None or exterior <= 0:
        raise ValueError("Expected continuous fill interior and a transverse fill-to-ground contact")
    return toe


def _affine_toe(
    cell: MovingDaylightCell, lower: Fraction, upper: Fraction, treatment: SideTreatment
) -> tuple[Fraction, Fraction]:
    # The selected contact is a rational function with numerator degree at most
    # two and denominator degree at most one. Three interior nodes establish
    # whether it equals one affine function throughout the open cell.
    step = (upper - lower) / 4
    a, b, c = (_toe(cell, lower + step * i, treatment) for i in (1, 2, 3))
    if b - a != c - b:
        raise ValueError("Expected affine first daylight over the skewed barrel span")
    rate = (b - a) / step
    return a - rate * (lower + step), rate


def _end_position(
    cells: tuple[MovingDaylightCell, ...],
    treatment: SideTreatment,
    station: Fraction,
    ds_du: Fraction,
    domain_end: Fraction,
) -> tuple[Fraction, Fraction]:
    if ds_du == 0:
        contacts = {
            _toe(cell, station, treatment)
            for cell in cells
            if cell.start_m == cell.end_m == station or cell.start_m < station < cell.end_m
        }
        if len(contacts) != 1:
            raise ValueError("No unique daylight at the crossing station")
        return station, contacts.pop()

    adjacent = next(
        (
            cell
            for cell in cells
            if (cell.start_m <= station < cell.end_m if ds_du > 0 else cell.start_m < station <= cell.end_m)
        ),
        None,
    )
    if adjacent is None:
        raise ValueError("Missing daylight along the barrel direction")
    intercept, rate = _affine_toe(adjacent, adjacent.start_m, adjacent.end_m, treatment)
    denominator = 1 - rate * ds_du
    if denominator <= 0:
        raise ValueError("The barrel axis does not cross the supported first daylight")
    outward = (intercept + rate * station) / denominator
    endpoint = station + ds_du * outward
    lower, upper = sorted((station, endpoint))
    if outward <= 0 or not 0 < endpoint < domain_end:
        raise ValueError("Skewed barrel endpoint lies outside the supported alignment")
    for cell in cells:
        a, b = max(lower, cell.start_m), min(upper, cell.end_m)
        if a < b and _affine_toe(cell, a, b, treatment) != (intercept, rate):
            raise ValueError("First daylight changes along the skewed barrel span")
        if lower <= cell.start_m == cell.end_m <= upper and _toe(cell, a, treatment) != intercept + rate * a:
            raise ValueError("First daylight is discontinuous along the skewed barrel span")
    return endpoint, outward


def _supplementary(levels: tuple[SiteLevel, ...], ref: RevisionRef, datum: str) -> tuple[tuple[str, float], ...]:
    if type(levels) is not tuple or any(type(level) is not SiteLevel for level in levels):
        raise TypeError("Supplementary levels must be an immutable tuple of SiteLevel records")
    seen = {"road", "subgrade"}
    named: list[tuple[str, float]] = []
    for level in levels:
        validate_identifier(level.name)
        if (
            level.name in seen
            or level.geometry != ref
            or level.datum != datum
            or type(level.source) is not RevisionRef
            or level.source.project_id != ref.project_id
        ):
            raise ValueError("Repeated name or stale supplementary level scope or datum")
        seen.add(level.name)
        named.append((level.name, finite_number(level.elevation_m, "supplementary RL")))
    return tuple(named)


def derive_culvert_geometry(
    crossing: CrossingOccurrence,
    scope: WitnessScope,
    mesh: SurveyMesh,
    *,
    inventory: CrossingInventory,
    ref: RevisionRef,
    formation: RevisionRef,
    skew_ds_du: float,
    crossfall: float,
    road_reference: ReferenceOffset,
    invert_policy: ToeInvertPolicy,
    position_tolerance_m: float,
    angle_tolerance_rad: float,
    supplementary_levels: tuple[SiteLevel, ...] = (),
) -> CulvertGeometry:
    """Derive a straight barrel geometry below a fixed tangent embankment.

    Parameters
    ----------
    crossing, scope, mesh
        Pinned transverse crossing, road subgrade and resolved formation,
        and surveyed terrain faces in canonical station-offset-RL metres.
    inventory
        Authoritative crossing inventory. The crossing must exactly match
        its registered occurrence on the formation stage and alignment frame.
    ref, formation
        Revisions identifying this geometry computation and the exact resolved
        formation/crossfall input, respectively.
    skew_ds_du, crossfall
        Station change per signed metre towards canonical left along the barrel,
        and subgrade rise per signed metre towards canonical left, respectively.
    road_reference
        Positive same-datum offset to the centreline finished-road reference.
        The road and subgrade reference levels are both at the crossing station.
    invert_policy
        Explicit inlet side and downward toe-RL recesses with source revision.
    position_tolerance_m, angle_tolerance_rad
        Project-supplied absolute consistency tolerances for the pinned crossing
        point in plan (metres) and the barrel axis angle (radians).
    supplementary_levels
        Independently established levels such as affected property or the
        minimum overflow crest, pinned to this derivation and datum.

    Returns
    -------
    CulvertGeometry
        Horizontal toe-to-toe barrel length in ground metres, toe RLs and
        inverts in the declared vertical datum, and named screen levels.

    Raises
    ------
    ValueError
        Evidence is inconsistent, incomplete, or outside the supported tangent,
        single-grade, bounded fill-batter and affine daylight scope.
    """
    geometry = scope.geometry
    profile = geometry.profile
    domain = geometry.plan.domain
    grade, *other_grades = profile.elements
    plan, *other_plans = geometry.plan.elements
    if (
        other_plans
        or plan.kind is not HorizontalKind.TANGENT
        or other_grades
        or not isinstance(grade, GradeLine)
        or profile.kind is not ReferenceKind.SUBGRADE
    ):
        raise ValueError("Expected a single tangent and linear native subgrade")
    if (
        type(invert_policy) is not ToeInvertPolicy
        or type(invert_policy.inlet_side) is not Side
        or type(ref) is not RevisionRef
        or type(formation) is not RevisionRef
        or type(crossing.key.ordinal) is not int
        or crossing.key.ordinal < 0
        or crossing.key.alignment != domain.ref
        or crossing.start.alignment != domain.ref
        or any(
            type(r) is not RevisionRef or r.project_id != domain.ref.project_id
            for r in (ref, formation, invert_policy.ref, crossing.key.graph, crossing.key.reach)
        )
    ):
        raise ValueError("Invalid or mixed project revisions or inlet side")
    station_m = crossing.start.s_m
    if (
        crossing.contact is not ContactType.TRANSVERSE
        or crossing.start != crossing.end
        or crossing.start_xy_m != crossing.end_xy_m
        or not 0 < station_m < domain.length_m
        or crossing.angle_rad is None
        or crossing.skew_rad is None
    ):
        raise ValueError("Expected one fully defined interior transverse crossing")
    datum = profile.vertical_datum
    _, frame = geometry.project.resolve(crossing.start)
    if type(inventory) is not CrossingInventory or type(inventory.basis) is not DrainageBasis:
        raise ValueError("Expected a resolved crossing inventory and drainage basis")
    basis = inventory.basis
    if (
        inventory.alignment != domain.ref
        or basis.ref != crossing.key.graph
        or basis.stage != scope.model.stage
        or basis.stream_coverage.frame != frame
        or tuple(item for item in inventory.occurrences if item.key == crossing.key) != (crossing,)
        or (crossing.contributing_area is not None and crossing.contributing_area.basis != basis)
    ):
        raise ValueError("Crossing inventory occurrence, stage, graph or frame mismatch")
    sample = geometry.sample(
        SampleQuery(
            crossing.start, profile.level_model, profile.kind, profile.component_id, datum, Approach.FROM_HIGHER_S
        )
    )
    position_tolerance = finite_number(position_tolerance_m, "position tolerance")
    angle_tolerance = finite_number(angle_tolerance_rad, "angle tolerance")
    east, north = (finite_number(value, "crossing coordinate") for value in crossing.start_xy_m)
    if not basis.stream_coverage.geometry.covers(Point(east, north)):
        raise ValueError("Crossing lies outside the registered stream coverage")
    skew = finite_number(skew_ds_du, "signed skew slope")
    acute = finite_number(crossing.angle_rad, "crossing angle")
    unsigned_skew = finite_number(crossing.skew_rad, "crossing skew")
    if (
        position_tolerance < 0
        or angle_tolerance < 0
        or (frame.horizontal_unit, frame.vertical_unit) != ("m", "m")
        or hypot(east - sample.east_m, north - sample.north_m) > position_tolerance
        or not 0 < acute <= pi / 2
        or not 0 <= unsigned_skew < pi / 2
        or abs(acute + unsigned_skew - pi / 2) > angle_tolerance
        or abs(atan(abs(skew)) - unsigned_skew) > angle_tolerance
    ):
        raise ValueError("Crossing point, skew, units or tolerances conflict with the alignment")
    if (
        type(road_reference) is not ReferenceOffset
        or road_reference not in profile.reference_offsets
        or road_reference.kind is not ReferenceKind.FINISHED_SURFACE
        or road_reference.offset_m <= 0
    ):
        raise ValueError("Expected a registered positive finished-road reference offset")
    road = geometry.sample(
        SampleQuery(
            crossing.start,
            road_reference.level_model,
            road_reference.kind,
            road_reference.component_id,
            datum,
            Approach.FROM_HIGHER_S,
        )
    )
    if road.elevation_m <= sample.elevation_m:
        raise ValueError("Finished-road RL must be representably above subgrade RL")
    levels = (("road", road.elevation_m), ("subgrade", sample.elevation_m))
    levels += _supplementary(supplementary_levels, ref, datum)

    recesses: dict[Side, Fraction] = {}
    for side, recess in (
        (invert_policy.inlet_side, invert_policy.inlet_recess_m),
        (Side.RIGHT if invert_policy.inlet_side is Side.LEFT else Side.LEFT, invert_policy.outlet_recess_m),
    ):
        recesses[side] = Fraction(finite_number(recess, "invert recess"))
        if recesses[side] < 0:
            raise ValueError("Invert recess must be nonnegative")
    fall = Fraction(finite_number(crossfall, "crossfall"))
    treatments = _fixed_treatments(scope)
    witnesses = survey_witnesses(
        scope, mesh, source=ref, left=treatments[Side.LEFT].ref, right=treatments[Side.RIGHT].ref, crossfall=float(fall)
    )
    partition = discover_moving_daylight(scope, witnesses)
    ends: dict[Side, CulvertEnd] = {}
    offsets: dict[Side, Fraction] = {}
    for side, direction in ((Side.LEFT, 1), (Side.RIGHT, -1)):
        treatment = treatments[side]
        cells = tuple(cell for cell in partition.cells if cell.side is side)
        s, outward = _end_position(
            cells, treatment, Fraction(station_m), direction * Fraction(skew), Fraction(domain.length_m)
        )
        offset = direction * outward
        width = Fraction(treatment.width_m)
        leg = treatment.legs[0]
        ground = (
            Fraction(grade.z_start_m)
            + Fraction(grade.grade_start_dz_ds) * s
            + direction * width * fall
            + (outward - width) * Fraction(leg.rise_m) / Fraction(leg.run_m)
        )
        offsets[side] = offset
        ends[side] = CulvertEnd(side, float(s), float(offset), float(ground), float(ground - recesses[side]))
    inlet_side = invert_policy.inlet_side
    inlet, outlet = ends[inlet_side], ends[Side.RIGHT if inlet_side is Side.LEFT else Side.LEFT]
    if inlet.invert_rl_m <= outlet.invert_rl_m:
        raise ValueError("Tentative barrel requires a positive downstream invert fall")
    total_width = float(offsets[Side.LEFT] - offsets[Side.RIGHT])
    length = finite_number(
        hypot(total_width, float(Fraction(skew) * (offsets[Side.LEFT] - offsets[Side.RIGHT]))), "length"
    )
    return CulvertGeometry(
        ref,
        crossing.key,
        profile.level_model,
        formation,
        scope.model.rule_set,
        mesh.terrain,
        basis.stage,
        basis.scenario,
        frame.ref,
        road_reference,
        datum,
        length,
        inlet,
        outlet,
        invert_policy,
        levels,
        supplementary_levels,
    )
