"""Reproducible 60 km road and 3 km survey replacement, all dimensions in metres."""

import numpy as np

from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Patch, Review, Terrain, Window, compare
from alignment_checker.terrain import RasterGrid, RasterSource, RasterSurface, RasterTile
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile

FRAME = SpatialContext(
    RevisionRef("demo", "EN", "1"),
    'LOCAL_CS["Synthetic EN",LOCAL_DATUM["Synthetic origin",10000],UNIT["metre",1],AXIS["East",EAST],AXIS["North",NORTH]]',
    "synthetic Z",
    "m",
    "m",
    DistanceBasis.GROUND,
)


def road(*, lowered: bool = False) -> AlignmentGeometry:
    """Return an eastbound tangent with four optional 750 m parabolic elements."""
    rev = "B" if lowered else "A"
    ref = RevisionRef("demo", "road", rev)
    domain = AlignmentDomain(ref, FRAME.ref, 60_000)
    snapshot = ProjectSnapshot(RevisionRef("demo", "snapshot", rev), (FRAME,), (domain,))
    plan = HorizontalAlignment(domain, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 60000, 0, 0, 0),), 0, 0)
    middle = (
        (
            ParabolicCurve("v1", 24000, 24750, 105, 0, -0.004),
            ParabolicCurve("v2", 24750, 25500, 103.5, -0.004, 0),
            ParabolicCurve("v3", 25500, 26250, 102, 0, 0.004),
            ParabolicCurve("v4", 26250, 27000, 103.5, 0.004, 0),
        )
        if lowered
        else (GradeLine("v", 24000, 27000, 105, 0),)
    )
    profile = VerticalProfile(
        ref,
        FRAME.ref,
        60000,
        FRAME.vertical_datum,
        RevisionRef("demo", "levels", "1"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("west", 0, 24000, 105, 0), *middle, GradeLine("east", 27000, 60000, 105, 0)),
    )
    return AlignmentGeometry(snapshot, plan, profile)


def terrain(*, detailed: bool = False, gap: bool = False) -> RasterSurface:
    """Create a coarse strip or narrower survey with an optional invalid centre cell."""
    step = 10 if detailed else 100
    origin = 24000 if detailed else 0
    count = 301 if detailed else 601
    x = origin + np.arange(count) * step
    y = np.arange(-100, 101, step)
    z = 100.0 + 0.02 * y[:, None] + 6 * np.sin(np.pi * (x - 24000) / 1000)
    if detailed:
        z += 2 * np.maximum(0, 1 - abs(x - 25500) / 500)
    valid = np.ones_like(z, dtype=bool)
    if gap:
        valid[len(y) // 2, (25500 - origin) // step] = False
    key = "survey" if detailed else "regional"
    rev = "gap" if gap else "1"
    source = RasterSource(RevisionRef("demo", key, rev), "ground", "existing", "initial", "synthetic", "control")
    return RasterSurface(
        source,
        FRAME,
        RasterGrid(len(y), count, (origin, -100), (step, 0), (0, step)),
        (RasterTile(RevisionRef("demo", key + "-tile", rev), 0, 0, z, valid),),
    )


def demo(*, fixed: bool = False, gap: bool = False, whole: bool = False) -> Review:
    """Compare survey-only or combined survey and design changes without mutating the parent."""
    parent = road()
    regional = Terrain(terrain())
    refined = regional.refine(Patch(24000, 27000, terrain(detailed=True, gap=gap)))
    editable = () if fixed else ((24000, 27000),)
    window = Window(0, 60000, 0, editable) if whole else Window(24000, 27000, 500, editable)
    stations = range(0, 60001, 100) if whole else range(23500, 27501, 100)
    return compare(
        "60 km road · " + ("survey only" if fixed else "survey and lowered profile"),
        window,
        parent,
        parent if fixed else road(lowered=True),
        regional,
        refined,
        tuple((s, s) for s in stations),
        tuple(range(-50, 51, 10)),
    )
