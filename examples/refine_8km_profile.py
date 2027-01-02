"""Propose editable profiles for the synthetic 8 km refinement.

The proposal objectives use centred sections on laterally level terrain.
Rebuilt production profiles independently check the hard geometry constraints.
The joint search evaluates actual earthwork, footprint and haul separately.
"""

from dataclasses import replace
from hashlib import sha256

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import LinearConstraint, brentq, minimize

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import ParabolicCurve, VerticalProfile
from examples.benchmark_earthworks import BATTER_H_PER_V, HALF_PLATFORM_M
from examples.benchmark_geometry import (
    CURVE_LENGTH_M,
    FLOOR_M,
    FLOOR_TOL_M,
    GRADE_RATE_TOL_PER_M,
    GRADE_TOL,
    HEADING_TOL_RAD,
    MAX_GRADE,
    MIN_K_M_PER_PCT,
    POSITION_TOL_M,
    Route,
    _basis,
    _elevation,
    _profile,
    ground,
)

type _Array = NDArray[np.float64]

_VIP_COUNT = 15
_PROXY_STEP_M = 20.0
# Smooth the cusp in the area proxy over centimetre-scale depths so the
# objective has a continuous derivative. This is not a constraint tolerance.
_PROXY_SMOOTHING_M = 0.05
_WEIGHTS = (("gross", 1.0, 1.0), ("less-cut", 2.0, 1.0), ("less-fill", 1.0, 2.0))


def _crossings(base: Route) -> tuple[_Array, _Array]:
    """Recover exact crossings from eastings along the nominal eastbound tangents."""
    plan = base.geometry.plan
    offset = base.offset
    if (
        type(offset) is not int
        or (offset != 0 and not 250 <= abs(offset) <= 900)
        or plan.domain.ref.entity_id != f"offset {offset}"
    ):
        raise ValueError(f"Benchmark plan identity does not match the synthetic offset {offset!r} m")
    # The synthetic channel definitions are the independent inventory. The
    # mesh-provided crossing records must match all of them before any fit.
    eastings = np.asarray((5050.0 - 0.48 * offset, 5050.0 + 0.48 * offset) if offset > 0 else (5050.0,))
    areas = (8.0, 12.0) if offset > 0 else (20.0,)
    half_width = 55.0 if offset > 0 else 110.0 - 0.42 * offset
    if (
        not np.array_equal(base.crossing_x, eastings)
        or base.crossing_areas_km2 != areas
        or base.wet_half_width_m != half_width
    ):
        raise ValueError(
            f"Offset {offset} m requires the complete synthetic crossing inventory (easting, area and width)"
        )
    stations: list[float] = []
    for east in eastings:
        matches = [
            element.start_s_m + (float(east) - element.east_m)
            for element in plan.elements
            if element.kind is HorizontalKind.TANGENT
            and abs(element.heading_rad) <= HEADING_TOL_RAD
            and abs(element.north_m - offset) <= POSITION_TOL_M
            and element.east_m < east < element.east_m + element.length_m
        ]
        if len(matches) != 1:
            raise ValueError(f"Offset {offset} m requires one eastbound tangent at crossing easting {east:g} m")
        station = matches[0]
        point = plan.evaluate(EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, station))
        if abs(point.east_m - east) > POSITION_TOL_M or abs(point.north_m - offset) > POSITION_TOL_M:
            raise ValueError(f"Offset {offset} m plan misses the crossing at easting {east:g} m")
        stations.append(station)
    crossing_s = np.asarray(stations)
    if base.crossing_s.shape != crossing_s.shape or not np.allclose(
        base.crossing_s, crossing_s, rtol=0.0, atol=POSITION_TOL_M
    ):
        raise ValueError(f"Offset {offset} m crossing chainages do not match the complete synthetic inventory")
    return crossing_s, ground(eastings, np.full_like(eastings, offset)) + FLOOR_M


def _checked_profile(
    base: Route, stations: _Array, vip: _Array, crossing_s: _Array, floors: _Array
) -> tuple[VerticalProfile, float, float, float]:
    plan = base.geometry.plan
    domain = plan.domain
    ties = ground(np.asarray([0.0, 8000.0]), np.zeros(2))
    if np.any(np.abs(vip[[0, -1]] - ties) > POSITION_TOL_M):
        raise ValueError(f"Offset {base.offset} m profile moves a fixed endpoint tie")

    identity = "|".join((domain.ref.revision_id, *(float(value).hex() for value in vip)))
    revision = RevisionRef(
        domain.ref.project_id, f"{domain.ref.entity_id} refined profile", sha256(identity.encode("ascii")).hexdigest()
    )
    try:
        profile = _profile(domain, stations, vip, revision)
    except ValueError as exc:
        raise ValueError(f"Offset {base.offset} m profile cannot rebuild its 240 m parabolas: {exc}") from exc
    ends = np.asarray([_elevation(profile, 0.0), _elevation(profile, domain.length_m)])
    if np.any(np.abs(ends - ties) > POSITION_TOL_M):
        raise ValueError(f"Offset {base.offset} m rebuilt profile misses a fixed endpoint tie")
    peak_grade = max(map(abs, profile.grade_bounds()))
    if peak_grade > MAX_GRADE + GRADE_TOL:
        raise ValueError(f"Offset {base.offset} m profile grade {peak_grade:.6%} exceeds {MAX_GRADE:.2%}")
    for element in profile.elements[1:]:
        station = element.s_start_m
        lower = profile.evaluate(station, Approach.FROM_LOWER_S)
        higher = profile.evaluate(station, Approach.FROM_HIGHER_S)
        if (
            abs(lower.elevation_m - higher.elevation_m) > POSITION_TOL_M
            or abs(lower.grade_dz_ds - higher.grade_dz_ds) > GRADE_TOL
        ):
            raise ValueError(f"Offset {base.offset} m profile is discontinuous at station {station:.6f} m")

    curves = tuple(element for element in profile.elements if isinstance(element, ParabolicCurve))
    if len(curves) != _VIP_COUNT - 2:
        raise ValueError(f"Offset {base.offset} m profile requires {_VIP_COUNT - 2} interior vertical curves")
    peak_rate = 0.0
    rate_limit = 1.0 / (100.0 * MIN_K_M_PER_PCT)
    for curve, station, level in zip(curves, stations[1:-1], vip[1:-1], strict=True):
        rate = abs(curve.grade_rate_per_m)
        peak_rate = max(peak_rate, rate)
        if rate > rate_limit + GRADE_RATE_TOL_PER_M:
            k = 1.0 / (100.0 * rate)
            raise ValueError(
                f"Offset {base.offset} m profile K {k:.6f} at VIP {station:.6f} m is below {MIN_K_M_PER_PCT:g}"
            )
        if (
            abs(station - curve.s_start_m - CURVE_LENGTH_M / 2.0) > POSITION_TOL_M
            or abs(curve.s_end_m - station - CURVE_LENGTH_M / 2.0) > POSITION_TOL_M
            or abs(curve.z_start_m + (station - curve.s_start_m) * curve.grade_start_dz_ds - level) > POSITION_TOL_M
            or abs(curve.z_end_m + (station - curve.s_end_m) * curve.grade_end_dz_ds - level) > POSITION_TOL_M
        ):
            raise ValueError(
                f"Offset {base.offset} m profile misses the 240 m parabola and tangents at VIP {station:.6f} m"
            )
    margins = np.asarray([_elevation(profile, float(s)) for s in crossing_s]) - floors
    worst = int(np.argmin(margins))
    margin = float(margins[worst])
    if margin < -FLOOR_TOL_M:
        raise ValueError(
            f"Offset {base.offset} m crossing floor at easting {base.crossing_x[worst]:g} m missed by {-margin:.6g} m"
        )
    min_k = 1.0 / (100.0 * peak_rate) if peak_rate else float("inf")
    return profile, peak_grade * 100.0, min_k, margin


def materialise(base: Route, levels: tuple[float, ...]) -> Route:
    """Rebuild and independently check a profile at the base route's mesh.

    Parameters
    ----------
    base
        Synthetic benchmark route supplying the checked plan and mesh.
    levels
        Absolute VIP levels in metres at the 15 equally spaced VIPs of
        this plan, including both fixed endpoint levels.

    Returns
    -------
    Route
        Profile with a mesh-independent level-model identity, rebuilt
        sampled elevations and exact crossing clearance diagnostics. The
        objective field retains the benchmark sum of absolute residuals
        for comparison with the LP profile.

    Raises
    ------
    ValueError
        The levels or materialised production geometry violate a hard rule.
    """
    vip = np.asarray(levels, dtype=np.float64)
    if vip.shape != (_VIP_COUNT,) or not np.all(np.isfinite(vip)):
        raise ValueError(f"Offset {base.offset} m profile requires {_VIP_COUNT} finite VIP levels in metres")
    length = base.geometry.plan.domain.length_m
    if (
        base.s.ndim != 1
        or len(base.s) < 2
        or base.s[0] != 0.0
        or base.s[-1] != length
        or not np.all(np.isfinite(base.s))
        or not np.all(np.diff(base.s) > 0.0)
        or any(
            coordinate.shape != base.s.shape or not np.all(np.isfinite(coordinate))
            for coordinate in (base.x, base.y, base.heading)
        )
    ):
        raise ValueError(f"Offset {base.offset} m profile requires a complete, ordered plan mesh")
    stations = np.linspace(0.0, length, _VIP_COUNT)
    crossing_s, floors = _crossings(base)
    profile, peak, min_k, margin = _checked_profile(base, stations, vip, crossing_s, floors)
    geometry = AlignmentGeometry(base.geometry.project, base.geometry.plan, profile)
    z = np.fromiter((_elevation(profile, float(s)) for s in base.s), dtype=np.float64, count=len(base.s))
    target_s = np.unique(np.concatenate((np.arange(0.0, base.s[-1], 20.0), crossing_s, base.s[-1:])))
    target_z = np.interp(target_s, base.s, ground(base.x, base.y))
    fit_z = np.fromiter((_elevation(profile, float(s)) for s in target_s), dtype=np.float64, count=len(target_s))
    return replace(
        base,
        geometry=geometry,
        z=z,
        vip=vip,
        peak_pct=peak,
        crossing_s=crossing_s,
        min_floor_margin_m=margin,
        min_actual_margin_m=margin,
        min_k_m_per_pct=min_k,
        objective_m=float(np.sum(np.abs(fit_z - target_z))),
    )


def _area_objective(
    delta: _Array, depths: _Array, matrix: _Array, quadrature: _Array, cut_weight: float, fill_weight: float
) -> tuple[float, _Array]:
    """Return mean weighted section area and its gradient with respect to VIP edits."""
    depth = depths + matrix @ delta
    magnitude = np.hypot(depth, _PROXY_SMOOTHING_M)
    fill = (magnitude + depth) / 2.0
    cut = (magnitude - depth) / 2.0
    width = 2.0 * HALF_PLATFORM_M
    area = fill_weight * fill * (width + BATTER_H_PER_V * fill) + cut_weight * cut * (width + BATTER_H_PER_V * cut)
    fill_slope = fill_weight * (width + 2.0 * BATTER_H_PER_V * fill) * fill / magnitude
    cut_slope = cut_weight * (width + 2.0 * BATTER_H_PER_V * cut) * cut / magnitude
    return float(quadrature @ area), (quadrature * (fill_slope - cut_slope)) @ matrix


def _balanced_levels(
    baseline: _Array, options: dict[str, _Array], depths: _Array, basis: _Array, quadrature: _Array
) -> _Array | None:
    def volume(vip: _Array) -> float:
        depth = depths + basis @ (vip - baseline)
        width = 2.0 * HALF_PLATFORM_M
        # Difference of the smoothed fill and cut areas used by the objectives.
        signed_area = depth * (width + BATTER_H_PER_V * np.hypot(depth, _PROXY_SMOOTHING_M))
        return float(quadrature @ signed_area)

    gross = options["gross"]
    gross_signed = volume(gross)
    biased = options["less-fill"] if gross_signed > 0.0 else options["less-cut"]
    biased_signed = volume(biased)
    # With no strict bracket one of the endpoints is already the available
    # proposal closest to balance on this bracket.
    if gross_signed * biased_signed >= 0.0:
        return None
    delta = biased - gross

    def residual(fraction: float) -> float:
        return volume(gross + fraction * delta)

    fraction = float(brentq(residual, 0.0, 1.0))
    return gross + fraction * delta


def proposals(base: Route) -> dict[str, tuple[float, ...]]:
    """Generate a deterministic menu of feasible absolute VIP levels in metres.

    Parameters
    ----------
    base
        Fresh terrain-fit LP route from ``build_route(..., exact_floors=True)``.

    Returns
    -------
    dict of str to tuple of float
        Original LP levels followed by gross, twice-cut-weight and
        twice-fill-weight section proxy minima, with an additional balance
        profile when the proxy cut/fill imbalance changes sign between
        gross and one biased profile. The weights are dimensionless.
    """
    if not base.geometry.profile.level_model.revision_id.endswith(" exact floor"):
        raise ValueError("Profile proposals require a fresh benchmark LP route with exact crossing floors")
    plan = base.geometry.plan
    domain = plan.domain
    stations = np.linspace(0.0, domain.length_m, _VIP_COUNT)
    crossing_s, floors = _crossings(base)
    vip = base.vip
    _checked_profile(base, stations, vip, crossing_s, floors)

    target_s = np.unique(np.concatenate((np.arange(0.0, domain.length_m, _PROXY_STEP_M), crossing_s, stations[-1:])))
    points = plan.evaluate_many(EngineeringLocation(domain.ref, domain.spatial_context, float(s)) for s in target_s)
    terrain = ground(np.asarray([pt.east_m for pt in points]), np.asarray([pt.north_m for pt in points]))
    section_basis = _basis(target_s, stations)
    depths = section_basis @ vip - terrain
    spans = np.diff(target_s)
    quadrature = (np.r_[0.0, spans] + np.r_[spans, 0.0]) / (2.0 * domain.length_m)

    # Scale grade constraints to metres of rise for a better conditioned solve.
    span = float(stations[1] - stations[0])
    grade = np.diff(np.eye(_VIP_COUNT), axis=0) * (span / np.diff(stations))[:, None]
    rate = np.diff(grade, axis=0)
    crossing = _basis(crossing_s, stations)
    rows = np.vstack((grade, rate, crossing))
    limits = rows @ vip
    max_rise = MAX_GRADE * span
    max_change = CURVE_LENGTH_M / (100.0 * MIN_K_M_PER_PCT) * span
    lower = np.concatenate((np.full(len(grade), -max_rise), np.full(len(rate), -max_change), floors)) - limits
    upper = (
        np.concatenate((np.full(len(grade), max_rise), np.full(len(rate), max_change), np.full(len(floors), np.inf)))
        - limits
    )
    constraints = LinearConstraint(rows[:, 1:-1], lower, upper)

    candidates: dict[str, _Array] = {}
    for label, cut_weight, fill_weight in _WEIGHTS:
        result = minimize(
            _area_objective,
            np.zeros(_VIP_COUNT - 2),
            args=(depths, section_basis[:, 1:-1], quadrature, cut_weight, fill_weight),
            method="SLSQP",
            jac=True,
            constraints=constraints,
            options={"ftol": 1e-10, "maxiter": 100},
        )
        if not result.success or not np.all(np.isfinite(result.x)):
            raise ValueError(f"Offset {base.offset} m {label} profile solve failed: {result.message}")
        candidate = vip.copy()
        candidate[1:-1] += result.x
        candidates[label] = candidate
    balance = _balanced_levels(vip, candidates, depths, section_basis, quadrature)
    if balance is not None:
        candidates["balance"] = balance

    choices = {"original": tuple(map(float, vip))}
    accepted = [vip]
    for label, candidate in candidates.items():
        if any(np.all(np.abs(candidate - other) <= POSITION_TOL_M) for other in accepted):
            continue
        try:
            _checked_profile(base, stations, candidate, crossing_s, floors)
        except ValueError as exc:
            raise ValueError(f"{label} profile proposal failed validation: {exc}") from exc
        choices[label] = tuple(map(float, candidate))
        accepted.append(candidate)
    return choices
