"""Inspect staged terrain at identical physical locations and rank review needs."""

# Matplotlib keyword parameters are only partially typed.
# pyright: reportUnknownMemberType=false
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

from ._validation import finite_number, validate_identifier
from .contracts import EngineeringLocation
from .provider import AlignmentGeometry
from .review import Terrain, Window, _check_sources, _point  # pyright: ignore[reportPrivateUsage]
from .terrain import RasterSurface

if TYPE_CHECKING:
    from matplotlib.figure import Figure


@dataclass(frozen=True, slots=True)
class Maturity:
    """Record an engineer's design stage across a baseline interval, in metres."""

    start_m: float
    end_m: float
    stage: str

    def __post_init__(self) -> None:
        """Reject ambiguous interval limits and blank stages."""
        if not 0 <= finite_number(self.start_m, "start") < finite_number(self.end_m, "end"):
            raise ValueError("Invalid maturity interval")
        validate_identifier(self.stage)


@dataclass(frozen=True, slots=True)
class Difference:
    """Compare two surface revisions on the same native section, positive for raised ground."""

    source: str
    reference: str
    deltas_m: tuple[tuple[float, float | None], ...]

    @property
    def peak_m(self) -> float | None:
        """Report maximum absolute known vertical discrepancy in metres."""
        return max((abs(d) for _, d in self.deltas_m if d is not None), default=None)


@dataclass(frozen=True, slots=True)
class Finding:
    """Distinguish declared maturity, source accuracy and observed support at a station."""

    s_m: float
    east_m: float
    north_m: float
    maturity: str | None
    source: str
    resolution_m: float
    accuracy: str | None
    seam: bool
    comparisons: tuple[Difference, ...]
    flags: tuple[str, ...]


def investigate(
    geometry: AlignmentGeometry,
    terrain: Terrain,
    window: Window,
    stations: tuple[float, ...],
    offsets: tuple[float, ...],
    stages: tuple[Maturity, ...],
    *,
    max_difference_m: float,
    max_spacing_m: float,
) -> tuple[Finding, ...]:
    """Flag survey and design evidence gaps using caller-supplied screening limits.

    Include all stage and survey boundaries in the scan even when the regular
    station mesh misses them. At touching patches check both local surfaces
    as well as the regional ground. Never use the best individual offset to
    fill a gap or infer accuracy from grid spacing.
    """
    length = geometry.profile.plan_length_m
    if finite_number(max_difference_m, "difference") < 0 or finite_number(max_spacing_m, "spacing") <= 0:
        raise ValueError("Invalid investigation threshold")
    if window.end_m > length or any(p.end_m > length for p in terrain.patches) or any(m.end_m > length for m in stages):
        raise ValueError("Interval outside parent alignment")
    if any(a.end_m > b.start_m for a, b in pairwise(stages)):
        raise ValueError("Maturity intervals overlap or are unordered")
    if not offsets or 0 not in offsets or any(x >= y for x, y in pairwise(offsets)):
        raise ValueError("Require increasing native offsets including zero")
    for offset in offsets:
        finite_number(offset, "offset")
    if any(not window.start_m <= finite_number(s, "station") <= window.end_m for s in stations):
        raise ValueError("Station outside review window")
    _, frame = geometry.project.resolve(
        EngineeringLocation(geometry.profile.alignment, geometry.profile.spatial_context, 0)
    )
    if frame != terrain.regional.frame:
        raise ValueError("Survey frame or datum mismatch")
    _check_sources(terrain, terrain)
    seams = {v for p in terrain.patches for v in (p.start_m, p.end_m)}
    boundaries = seams | {v for m in stages for v in (m.start_m, m.end_m)}
    points = {window.start_m, window.end_m, *stations, *(v for v in boundaries if window.start_m <= v <= window.end_m)}
    result: list[Finding] = []
    for s in sorted(points):
        surface = terrain.at(s)
        stage = next((m.stage for m in reversed(stages) if m.start_m <= s <= m.end_m), None)
        selected = _point(geometry, s, surface, offsets)
        refs: list[RasterSurface] = []
        if surface is not terrain.regional:
            refs.append(terrain.regional)
        refs.extend(
            p.surface
            for p in terrain.patches
            if p.start_m <= s <= p.end_m and p.surface.source.ref != surface.source.ref
        )
        checks: list[Difference] = []
        flags: list[str] = []
        if any(z is None for _, z in selected.offsets):
            flags.append("missing survey")
        if stage is None:
            flags.append("unknown maturity")
        if surface.source.accuracy is None:
            flags.append("accuracy undeclared")
        if selected.resolution_m > max_spacing_m:
            flags.append("coarse grid")
        for r in refs:
            other = _point(geometry, s, r, offsets)
            d = Difference(
                selected.source,
                other.source,
                tuple(
                    (x, None if z is None or old is None else finite_number(z - old, "vertical discrepancy"))
                    for (x, z), (_, old) in zip(selected.offsets, other.offsets, strict=True)
                ),
            )
            checks.append(d)
            if any(value is None for _, value in d.deltas_m):
                flags.append("incomplete overlap")
            if d.peak_m is not None and d.peak_m > max_difference_m:
                flags.append("seam discrepancy" if s in seams else "vertical discrepancy")
        result.append(
            Finding(
                s,
                selected.east_m,
                selected.north_m,
                stage,
                selected.source,
                selected.resolution_m,
                surface.source.accuracy,
                s in seams,
                tuple(checks),
                tuple(dict.fromkeys(flags)),
            )
        )
    return tuple(result)


def priority(findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    """Return flagged locations with missing support first, then largest known difference."""

    def key(row: Finding) -> tuple[bool, float, float]:
        missing = "missing survey" in row.flags or "incomplete overlap" in row.flags
        largest = max((c.peak_m for c in row.comparisons if c.peak_m is not None), default=0.0)
        return not missing, -largest, row.s_m

    return tuple(sorted((f for f in findings if f.flags), key=key))


def maturity_map(findings: tuple[Finding, ...]) -> Figure:
    """Map declared design stage and survey limitations on equal-scale plan axes."""
    from matplotlib.figure import Figure

    if not findings:
        raise ValueError("At least one observation is required")
    fig = Figure(figsize=(11, 6), layout="constrained")
    for index, title in enumerate(("Declared design stage", "Survey evidence at sampled sections"), start=1):
        ax = fig.add_subplot(2, 1, index)
        groups: dict[str, list[Finding]] = {}
        for f in findings:
            if index == 1:
                label = f.maturity or "Unknown"
            else:
                label = ", ".join(flag for flag in f.flags if flag != "unknown maturity") or "No survey flags"
            groups.setdefault(label, []).append(f)
        for label, group in groups.items():
            ax.scatter([r.east_m for r in group], [r.north_m for r in group], label=label, s=22)
        ax.set_aspect("equal", adjustable="datalim")
        ax.set_xlabel("Easting (m)")
        ax.set_ylabel("Northing (m)")
        ax.set_title(title)
        ax.legend(loc="upper left", fontsize=8)
    return fig
