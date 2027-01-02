"""Generate and reassess bounded vertical edits on a fixed horizontal alignment."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import product
from math import prod

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Evidence, Scan, Scope, reassess
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach
from alignment_checker.profile_search import ProfileLimits, search_profiles
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalElement, VerticalProfile


@dataclass(frozen=True, slots=True)
class LocalInterval:
    """Declare a closed editable interval and discrete midpoint shifts in metres.

    Stations are canonical engineering metres and must coincide with existing
    element ends. A zero shift preserves the complete source interval.
    """

    start_m: float
    end_m: float
    offsets_m: tuple[float, ...]

    def __post_init__(self) -> None:
        """Validate the interval and its finite, distinct choices."""
        start = finite_number(self.start_m, "start_m")
        end = finite_number(self.end_m, "end_m")
        if not 0 <= start < end:
            raise ValueError("Expected an increasing nonnegative edit interval")
        if type(self.offsets_m) is not tuple or not self.offsets_m:
            raise ValueError("Expected a nonempty tuple of offsets")
        offsets = tuple(finite_number(offset, "offset_m") or 0.0 for offset in self.offsets_m)
        if len(set(offsets)) != len(offsets):
            raise ValueError("Expected distinct midpoint offsets")
        object.__setattr__(self, "start_m", start or 0.0)
        object.__setattr__(self, "end_m", end)
        object.__setattr__(self, "offsets_m", offsets)


@dataclass(frozen=True, slots=True)
class LocalTrial:
    """Retain the evaluated midpoint choices and any reconstruction diagnostic."""

    revision: RevisionRef
    offsets_m: tuple[float, ...]
    profile: VerticalProfile | None
    build_error: str | None = None


@dataclass(frozen=True, slots=True)
class LocalSearch:
    """Retain attempted trials and the size of the declared Cartesian domain."""

    scan: Scan
    trials: tuple[LocalTrial, ...]
    catalogue_size: int


def _revision(reference: RevisionRef, intervals: tuple[LocalInterval, ...], offsets: tuple[float, ...]) -> RevisionRef:
    edits = tuple(
        (interval.start_m.hex(), interval.end_m.hex(), shift.hex())
        for interval, shift in zip(intervals, offsets, strict=True)
        if shift != 0.0
    )
    if not edits:
        return reference
    encoded = repr((reference.project_id, reference.entity_id, reference.revision_id, edits)).encode()
    return replace(reference, revision_id=f"local-v1-{sha256(encoded).hexdigest()}")


def _element(element_id: str, a: float, b: float, z: float, g0: float, g1: float) -> VerticalElement:
    if g0 == g1:
        return GradeLine(element_id, a, b, z, g0)
    return ParabolicCurve(element_id, a, b, z, g0, g1)


def _shape(
    source: VerticalProfile, first: VerticalElement, last: VerticalElement, shift: float, prefix: str
) -> tuple[VerticalElement, ...]:
    start, end = first.s_start_m, last.s_end_m
    span = end - start
    quarter, middle, three_quarters = start + span / 4, start + span / 2, end - span / 4
    if not start < quarter < middle < three_quarters < end:
        raise ValueError("Edit interval cannot represent four positive spans")
    midpoint_base = source.evaluate(middle, Approach.FROM_HIGHER_S).elevation_m
    target = finite_number(midpoint_base + shift, "midpoint elevation")
    if target == midpoint_base:
        raise ValueError("Nonzero shift is below midpoint elevation resolution")
    grade0, grade4 = first.grade_start_dz_ds, last.grade_end_dz_ds
    # Each half's height change is the sum of two trapezoids under affine grade.
    grade2 = grade0 / 2 + grade4 / 2
    left, right = middle - start, end - middle
    grade1 = (
        ((target - first.z_start_m) / left) * 2
        - ((quarter - start) / left) * grade0
        - ((middle - quarter) / left) * grade2
    )
    part0 = _element(f"{prefix}-0", start, quarter, first.z_start_m, grade0, grade1)
    part1 = _element(f"{prefix}-1", quarter, middle, part0.z_end_m, grade1, grade2)
    mid = part1.z_end_m
    if abs(mid - target) > source.elevation_tolerance_m or mid == midpoint_base:
        raise ValueError("Midpoint level exceeds reconstruction tolerance")
    grade3 = (
        ((last.z_end_m - mid) / right) * 2
        - ((three_quarters - middle) / right) * grade2
        - ((end - three_quarters) / right) * grade4
    )
    part2 = _element(f"{prefix}-2", middle, three_quarters, mid, grade2, grade3)
    part3 = _element(f"{prefix}-3", three_quarters, end, part2.z_end_m, grade3, grade4)
    if abs(part3.z_end_m - last.z_end_m) > source.elevation_tolerance_m:
        raise ValueError("End tie level exceeds reconstruction tolerance")
    return part0, part1, part2, part3


def _build(
    source: VerticalProfile,
    slices: tuple[tuple[int, int], ...],
    offsets: tuple[float, ...],
    ref: RevisionRef,
) -> VerticalProfile:
    if ref == source.level_model:
        return source
    parts: list[VerticalElement] = []
    used_ids = {element.element_id for element in source.elements}
    end = 0
    for i, ((a, b), shift) in enumerate(zip(slices, offsets, strict=True)):
        if shift == 0.0:
            continue
        parts.extend(source.elements[end:a])
        prefix = f"local-{i}"
        while any(f"{prefix}-{j}" in used_ids for j in range(4)):
            prefix += "-"
        parts.extend(_shape(source, source.elements[a], source.elements[b - 1], shift, prefix))
        end = b
    parts.extend(source.elements[end:])
    return replace(source, level_model=ref, elements=tuple(parts))


def search_local_profiles(
    baseline: AlignmentGeometry,
    intervals: tuple[LocalInterval, ...],
    limits: ProfileLimits,
    scope: Scope,
    assess: Callable[[AlignmentGeometry], Evidence],
    *,
    budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> LocalSearch:
    """Compare the Cartesian product of independent local profile changes.

    Parameters
    ----------
    baseline
        Fixed plan, project and source reference. Dependent level mappings
        need a separate remapping policy.
    intervals
        Nonempty inventory in increasing station order. Intervals can touch
        and must cover whole source elements. Preserve declared grade breaks
        at ties and outside all intervals. Interior breaks are unsupported.
    limits, scope, assess
        Existing source geometry limits and independent assessment as in
        `search_profiles`. The assessor receives the whole pinned geometry and
        recomputes applicable hard rules and comparable objective evidence.
    budget, cancelled
        Cap and optional cancellation check between attempts. Trials follow
        Cartesian order. Reconstruction failures consume one attempt and
        have unverified geometry. The scan order contains at most one extra
        revision beyond budget to detect a capped catalogue.
    """
    if type(intervals) is not tuple or not intervals or any(type(item) is not LocalInterval for item in intervals):
        raise ValueError("Expected a nonempty tuple of local edit intervals")
    if type(budget) is not int or budget <= 0:
        raise ValueError("Expected a positive integer budget")
    if limits.rule not in scope.required or len(scope.required) < 2:
        raise ValueError("Require geometry and independent engineering rules")
    source = baseline.profile
    if source.reference_offsets:
        raise ValueError("Local edits require a source profile without reference offsets")
    for lock in limits.locks:
        source.evaluate(lock.station_m, lock.approach)

    boundaries = {element.s_start_m: i for i, element in enumerate(source.elements)}
    boundaries[source.plan_length_m] = len(source.elements)
    slices: list[tuple[int, int]] = []
    previous = 0.0
    for item in intervals:
        if item.start_m < previous or item.start_m not in boundaries or item.end_m not in boundaries:
            raise ValueError("Expected ordered, nonoverlapping intervals on source element boundaries")
        if any(item.start_m < station < item.end_m for station in source.grade_breaks_m):
            raise ValueError("Local edit interval contains an interior grade break")
        slices.append((boundaries[item.start_m], boundaries[item.end_m]))
        previous = item.end_m

    indices = tuple(slices)
    choices = tuple(item.offsets_m for item in intervals)
    size = prod(map(len, choices))
    combinations = (offsets for _, offsets in zip(range(min(size, budget + 1)), product(*choices), strict=False))
    inventory = {_revision(source.level_model, intervals, offsets): offsets for offsets in combinations}
    trials: list[LocalTrial] = []

    def verify(ref: RevisionRef) -> Evidence:
        offsets = inventory[ref]
        try:
            profile = _build(source, indices, offsets, ref)
        except (ValueError, OverflowError) as exc:
            trials.append(LocalTrial(ref, offsets, None, str(exc)))
            return Evidence(ref, scope.basis, ((limits.rule, RuleStatus.UNVERIFIED),), ())
        trials.append(LocalTrial(ref, offsets, profile))
        return search_profiles(baseline, (profile,), limits, scope, assess, budget=1).evaluated[0]

    scan = reassess(scope, tuple(inventory), verify, budget=budget, cancelled=cancelled)
    return LocalSearch(scan, tuple(trials), size)
