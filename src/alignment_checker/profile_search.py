"""Enumerate editable vertical alternatives on a fixed horizontal plan."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from hashlib import sha256

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Evidence, Scan, Scope, reassess
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import ParabolicCurve, ReferenceOffset, VerticalProfile


def mapped_revisions(source: VerticalProfile, model: RevisionRef) -> tuple[ReferenceOffset, ...]:
    """Bind each unchanged physical offset to the revised source level model."""
    if model == source.level_model:
        return source.reference_offsets

    def target(ref: RevisionRef) -> RevisionRef:
        if ref == source.level_model:
            return model
        key = repr((source.level_model, ref, model)).encode()
        return replace(ref, revision_id=f"mapped-{sha256(key).hexdigest()}")

    return tuple(replace(item, level_model=target(item.level_model)) for item in source.reference_offsets)


@dataclass(frozen=True, slots=True)
class LevelLock:
    """Constrain the source profile at one canonical station and join side."""

    station_m: float
    approach: Approach
    elevation_m: float
    tolerance_m: float

    def __post_init__(self) -> None:
        """Require project-supplied lock limits."""
        finite_number(self.elevation_m, "elevation_m")
        if (
            type(self.approach) is not Approach
            or finite_number(self.station_m, "station_m") < 0
            or finite_number(self.tolerance_m, "tolerance_m") < 0
        ):
            raise ValueError("Invalid level lock")


@dataclass(frozen=True, slots=True)
class ProfileLimits:
    """Uniform source-plane limits and additional fixed level controls."""

    rule: RevisionRef
    minimum_m: float
    maximum_m: float
    max_abs_grade: float
    max_abs_grade_rate_per_m: float
    locks: tuple[LevelLock, ...]

    def __post_init__(self) -> None:
        """Validate magnitudes without assigning project thresholds."""
        if (
            type(self.rule) is not RevisionRef
            or type(self.locks) is not tuple
            or any(type(lock) is not LevelLock for lock in self.locks)
            or finite_number(self.minimum_m, "minimum_m") > finite_number(self.maximum_m, "maximum_m")
            or finite_number(self.max_abs_grade, "max_abs_grade") < 0
            or finite_number(self.max_abs_grade_rate_per_m, "max_abs_grade_rate_per_m") < 0
        ):
            raise ValueError("Invalid profile limits")

    def accepts(self, profile: VerticalProfile) -> bool:
        """Check endpoint grades, grade rates and all interior elevation extrema."""
        if any(abs(g) > self.max_abs_grade for g in profile.grade_bounds()):
            return False
        for element in profile.elements:
            if abs(element.grade_rate_per_m) > self.max_abs_grade_rate_per_m:
                return False
            if not all(self.minimum_m <= z <= self.maximum_m for z in (element.z_start_m, element.z_end_m)):
                return False
            if isinstance(element, ParabolicCurve):
                peak = element.interior_extremum()
                if peak is not None and not self.minimum_m <= peak.elevation_m <= self.maximum_m:
                    return False
        return all(
            abs(profile.evaluate(lock.station_m, lock.approach).elevation_m - lock.elevation_m) <= lock.tolerance_m
            for lock in self.locks
        )


def search_profiles(
    baseline: AlignmentGeometry,
    alternatives: tuple[VerticalProfile, ...],
    limits: ProfileLimits,
    scope: Scope,
    assess: Callable[[AlignmentGeometry], Evidence],
    *,
    budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> Scan:
    """Compare a finite design catalogue using fresh whole-candidate evidence.

    Parameters
    ----------
    baseline : AlignmentGeometry
        Immutable project, plan, reference and join policy.
    alternatives : tuple of VerticalProfile
        Complete source profiles identified by distinct level model revisions.
    limits : ProfileLimits
        Applicable limits on the source plane. Explicit baseline grade breaks
        remain permitted. Grade rate applies within elements.
    scope : Scope
        Includes the geometric rule and at least one independent hard rule.
    assess : callable
        Recompute remaining hard checks, earthworks and crossing valuation
        on the supplied geometry. Return evidence for this level revision.
    cancelled : callable, optional
        Stop between complete candidate assessments.
    budget : int
        Cap on profiles considered, including geometric failures.

    Returns
    -------
    Scan
        Independent finite comparison. A single exact cost objective yields
        all tied least-cost eligible alternatives in the evaluated subset.
    """
    if limits.rule not in scope.required or len(scope.required) < 2:
        raise ValueError("Require geometry and independent engineering rules")
    source = baseline.profile
    if type(alternatives) is not tuple or any(type(p) is not VerticalProfile for p in alternatives):
        raise TypeError("Expected immutable profiles")
    index = {p.level_model: p for p in alternatives}
    for profile in alternatives:
        expected = replace(
            source,
            elements=profile.elements,
            level_model=profile.level_model,
            reference_offsets=mapped_revisions(source, profile.level_model),
        )
        if profile != expected:
            raise ValueError("Fixed reference, domain or join policy changed")
        if profile.level_model == source.level_model and profile != source:
            raise ValueError("Changed geometry requires a new level revision")
    for lock in limits.locks:
        source.evaluate(lock.station_m, lock.approach)

    def verify(ref: RevisionRef) -> Evidence:
        profile = index[ref]
        if not limits.accepts(profile):
            return Evidence(ref, scope.basis, ((limits.rule, RuleStatus.FAIL),), ())
        report = assess(replace(baseline, profile=profile))
        if type(report) is not Evidence or type(report.checks) is not tuple:
            raise TypeError("Expected immutable assessment evidence")
        return replace(report, checks=((limits.rule, RuleStatus.PASS), *report.checks))

    return reassess(scope, tuple(p.level_model for p in alternatives), verify, budget=budget, cancelled=cancelled)
