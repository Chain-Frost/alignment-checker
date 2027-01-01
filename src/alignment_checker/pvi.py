"""Build editable tangent and parabolic profiles between fixed end levels."""

from dataclasses import dataclass, replace
from itertools import pairwise
from math import fma

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalElement, VerticalProfile


@dataclass(frozen=True, slots=True)
class VerticalIntersection:
    """Author an interior tangent intersection and symmetric curve in metres.

    The elevation is on the intersecting tangents in the source datum.
    It is generally different from the level on the finished curve.
    """

    s_m: float
    elevation_m: float
    curve_length_m: float

    def __post_init__(self) -> None:
        """Require a positive interior station and positive horizontal length."""
        for name in ("s_m", "elevation_m", "curve_length_m"):
            object.__setattr__(self, name, finite_number(getattr(self, name), name))
        if self.s_m <= 0 or self.curve_length_m <= 0:
            raise ValueError("Expected positive station and curve length")


def rebuild_profile(
    source: VerticalProfile,
    revision: RevisionRef,
    intersections: tuple[VerticalIntersection, ...],
    *,
    level_residual_m: float,
    station_residual_m: float,
) -> VerticalProfile:
    """Reconstruct a catalogue alternative between the original end levels.

    Parameters
    ----------
    source
        Fixed horizontal extent, reference, datum and end elevations.
        End grades may change. No grade breaks or dependent offsets.
    revision
        Fresh level model identity in the source project.
    intersections
        Complete increasing tangent intersection inventory. Adjacent
        curves may touch but may never overlap. Empty gives one tangent.
    level_residual_m, station_residual_m
        Caller-approved absolute reconstruction limits in metres for
        tangent extension levels, end level and each individual half-length.

    Returns
    -------
    VerticalProfile
        Continuous profile suitable for independent assessment. No
        design limits or internal level locks are assumed.
    """
    if type(source) is not VerticalProfile or source.grade_breaks_m or source.reference_offsets:
        raise ValueError("Expected an independent profile without grade breaks or reference offsets")
    if (
        type(revision) is not RevisionRef
        or revision.project_id != source.alignment.project_id
        or revision == source.level_model
    ):
        raise ValueError("Expected a fresh level revision in the source project")
    if type(intersections) is not tuple or any(type(p) is not VerticalIntersection for p in intersections):
        raise TypeError("Expected immutable vertical intersections")
    if (
        finite_number(level_residual_m, "level residual") < 0
        or finite_number(station_residual_m, "station residual") < 0
    ):
        raise ValueError("Reconstruction limits must be nonnegative")
    length = source.plan_length_m
    initial = source.elements[0].z_start_m
    final = source.elements[-1].z_end_m
    points = ((0.0, initial), *((p.s_m, p.elevation_m) for p in intersections), (length, final))
    grades: list[float] = []
    for (s, z), (t, w) in pairwise(points):
        if t <= s:
            raise ValueError("Intersections must be strictly increasing and internal")
        grades.append(finite_number((w - z) / (t - s), "tangent grade"))
    parts: list[VerticalElement] = []
    start = 0.0
    level = initial
    for i, p in enumerate(intersections):
        half = p.curve_length_m / 2
        a, b = p.s_m - half, p.s_m + half
        if not start <= a < p.s_m < b <= length:
            raise ValueError("Overlapping, out-of-domain or unrepresentable curve")
        if max(abs((p.s_m - a) - half), abs((b - p.s_m) - half)) > station_residual_m:
            raise ValueError("Half-length reconstruction exceeds station residual")
        if start < a:
            line = GradeLine(f"T{i}", start, a, level, grades[i])
            parts.append(line)
            level = line.z_end_m
        curve = ParabolicCurve(f"V{i}", a, b, level, grades[i], grades[i + 1])
        incoming = fma(p.s_m - a, grades[i], level)
        outgoing = fma(p.s_m - b, grades[i + 1], curve.z_end_m)
        if max(abs(incoming - p.elevation_m), abs(outgoing - p.elevation_m)) > level_residual_m:
            raise ValueError("Tangent intersection exceeds level residual")
        parts.append(curve)
        start, level = b, curve.z_end_m
    if start < length:
        parts.append(GradeLine(f"T{len(intersections)}", start, length, level, grades[-1]))
    if abs(parts[-1].z_end_m - final) > level_residual_m:
        raise ValueError("End tie exceeds level residual")
    return replace(source, level_model=revision, elements=tuple(parts))
