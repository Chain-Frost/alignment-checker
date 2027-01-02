"""Reassess fixed-plan candidates against reviewed peak water-level intervals."""

from dataclasses import dataclass
from fractions import Fraction
from math import cos, sin

from alignment_checker._validation import finite_number
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity
from alignment_checker.formation import AssetKind, Coverage
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import VerticalProfile
from alignment_checker.waterways import AlignmentTrace, ContactType, CrossingInventory, CrossingKey, DrainageNetwork


@dataclass(frozen=True, slots=True)
class PeakLevel:
    """Pin an external peak level interval in absolute vertical datum metres.

    The graph revision in the crossing key resolves stage, scenario,
    terrain and routing. Each source identifies a versioned model result.
    An absent review cannot confer clearance.
    """

    crossing: CrossingKey
    event: RevisionRef
    profile: RevisionRef
    formation: RevisionRef
    source: RevisionRef
    review: RevisionRef | None
    datum: str
    low_m: float
    high_m: float

    def __post_init__(self) -> None:
        """Reject invalid scope or unordered level bounds."""
        if (
            type(self.crossing) is not CrossingKey
            or type(self.crossing.ordinal) is not int
            or self.crossing.ordinal < 0
        ):
            raise ValueError("Expected a crossing occurrence")
        refs = (
            self.crossing.graph,
            self.crossing.reach,
            self.crossing.alignment,
            self.event,
            self.profile,
            self.formation,
            self.source,
        )
        if self.review is not None:
            refs = (*refs, self.review)
        if any(type(r) is not RevisionRef for r in refs) or len({r.project_id for r in refs}) != 1:
            raise ValueError("Expected same-project evidence")
        if finite_number(self.low_m, "low") > finite_number(self.high_m, "high"):
            raise ValueError("Invalid peak interval")


@dataclass(frozen=True, slots=True)
class Clearance:
    """Retain the event, evidence and the one-sided profile level range."""

    crossing: CrossingKey
    event: RevisionRef
    peak: PeakLevel | None
    levels_m: tuple[float, float] | None
    status: RuleStatus


@dataclass(frozen=True, slots=True)
class HydraulicScreen:
    """Report hard clearance for the supplied crossing and event inventory."""

    inventory: CrossingInventory
    profile: RevisionRef
    formation: RevisionRef
    criterion: Criterion
    events: tuple[RevisionRef, ...]
    checks: tuple[Clearance, ...]
    trace_exact: bool

    @property
    def status(self) -> RuleStatus:
        """A definite failure survives incomplete network support."""
        if any(c.status is RuleStatus.FAIL for c in self.checks):
            return RuleStatus.FAIL
        if (
            not self.trace_exact
            or self.inventory.coverage is not Coverage.COMPLETE
            or self.criterion.source.approval is None
        ):
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS if all(c.status is RuleStatus.PASS for c in self.checks) else RuleStatus.UNVERIFIED


def _ordinates(profile: VerticalProfile, station: float) -> tuple[Fraction, Fraction]:
    """Evaluate the closed spans including both sides of a profile join."""
    values: list[Fraction] = []
    for element in profile.elements:
        if element.s_start_m <= station <= element.s_end_m:
            x = Fraction(station) - Fraction(element.s_start_m)
            length = Fraction(element.s_end_m) - Fraction(element.s_start_m)
            grade = Fraction(element.grade_start_dz_ds)
            change = Fraction(element.grade_end_dz_ds) - grade
            values.append(Fraction(element.z_start_m) + x * (grade + change * x / (2 * length)))
    return values[0], values[-1]


def screen_peak_levels(
    geometry: AlignmentGeometry,
    network: DrainageNetwork,
    *,
    asset: AssetKind,
    formation: RevisionRef,
    criterion: Criterion,
    events: tuple[RevisionRef, ...],
    evidence: tuple[PeakLevel, ...],
) -> HydraulicScreen:
    """Check one tangent's transverse crossings for every required design event.

    Parameters
    ----------
    geometry, network
        Resolved candidate and drainage graph for the assessment scenario.
    asset, formation
        Asset class and exact selected treatment inventory revision.
    criterion
        Applicable hard minimum in metres on the named profile component.
        Resolve approvals, conflicts and any departures before submission.
    events, evidence
        Complete required event revisions and candidate-specific external
        peak intervals. Supply only results from this assessment scope.

    Returns
    -------
    HydraulicScreen
        Clearance only. Combine with independent formation, floodplain,
        footprint and other hard checks before comparing objectives.
    """
    plan, profile = geometry.plan, geometry.profile
    domain = plan.domain
    if len(plan.elements) != 1 or plan.elements[0].kind is not HorizontalKind.TANGENT:
        raise ValueError("Exact trace currently requires a single tangent")
    if (
        type(criterion) is not Criterion
        or type(asset) is not AssetKind
        or (criterion.asset, criterion.metric, criterion.unit, criterion.direction, criterion.severity)
        != (
            asset.value,
            f"{profile.kind.value}.{profile.component_id}.peak_clearance",
            "m",
            Bound.MINIMUM,
            Severity.HARD,
        )
    ):
        raise ValueError("Expected the applicable minimum profile clearance criterion")
    if (
        type(events) is not tuple
        or not events
        or any(
            type(r) is not RevisionRef or r.project_id != geometry.project.project_id
            for r in (*events, formation, criterion.ref)
        )
        or len({e.entity_id for e in events}) != len(events)
    ):
        raise ValueError("Invalid event or assessment revisions")
    start = EngineeringLocation(domain.ref, domain.spatial_context, 0)
    frame = geometry.project.resolve(start)[1]
    a, b = plan.evaluate(start), plan.evaluate(EngineeringLocation(domain.ref, frame.ref, domain.length_m))
    trace = AlignmentTrace(domain.ref, frame, ((a.east_m, a.north_m), (b.east_m, b.north_m)), (0.0, domain.length_m))
    # Endpoint translation can erase part of a tangent even at ordinary
    # projected coordinates. Do not scale a rounded chord into chainage.
    trace_exact = all(
        Fraction(target) - Fraction(origin) == Fraction(domain.length_m) * Fraction(direction)
        for origin, target, direction in (
            (a.east_m, b.east_m, cos(a.heading_rad)),
            (a.north_m, b.north_m, sin(a.heading_rad)),
        )
    )
    inventory = network.screen(trace)
    index: dict[tuple[CrossingKey, RevisionRef], PeakLevel] = {}
    keys = {occ.key for occ in inventory.occurrences}
    if type(evidence) is not tuple:
        raise TypeError("Expected immutable peak results")
    for row in evidence:
        if (
            type(row) is not PeakLevel
            or row.crossing not in keys
            or row.event not in events
            or row.profile != profile.level_model
            or row.formation != formation
            or row.datum != frame.vertical_datum
        ):
            raise ValueError("Peak evidence does not match this candidate and event inventory")
        key = row.crossing, row.event
        if key in index:
            raise ValueError("Duplicate peak evidence")
        index[key] = row

    checks: list[Clearance] = []
    for occ in inventory.occurrences:
        exact_levels = None
        levels = None
        if (
            trace_exact
            and occ.exact_stream_point
            and occ.contact is ContactType.TRANSVERSE
            and 0 < occ.start.s_m < domain.length_m
            and all(
                Fraction(x) - Fraction(origin) == Fraction(occ.start.s_m) * Fraction(direction)
                for x, origin, direction in (
                    (occ.start_xy_m[0], a.east_m, cos(a.heading_rad)),
                    (occ.start_xy_m[1], a.north_m, sin(a.heading_rad)),
                )
            )
        ):
            exact_levels = _ordinates(profile, occ.start.s_m)
            levels = float(exact_levels[0]), float(exact_levels[1])
        for event in events:
            peak = index.get((occ.key, event))
            status = RuleStatus.UNVERIFIED
            if (
                exact_levels is not None
                and peak is not None
                and peak.review is not None
                and criterion.source.approval is not None
            ):
                # Compare exact binary64 inputs without rounding a marginal deficit to equality.
                minimum = min(exact_levels) - Fraction(criterion.limit)
                if minimum >= Fraction(peak.high_m):
                    status = RuleStatus.PASS
                elif minimum < Fraction(peak.low_m):
                    status = RuleStatus.FAIL
            checks.append(Clearance(occ.key, event, peak, levels, status))
    return HydraulicScreen(inventory, profile.level_model, formation, criterion, events, tuple(checks), trace_exact)
