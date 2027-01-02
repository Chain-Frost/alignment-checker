"""Optional engineering figures for a sampled section review."""

# Matplotlib leaves plotting keyword arguments untyped in its stubs.
# pyright: reportUnknownMemberType=false

from textwrap import fill
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

    from .review import Review


_BASELINE = "#23578c"
_OPTION = "#a34814"
_TERRAIN = "#306c54"
_CONTEXT = "#e6ebf0"
_EDITABLE = "#def1e8"


def _figure(width: float, height: float) -> Figure:
    try:
        from matplotlib.figure import Figure
    except ModuleNotFoundError as exc:
        if exc.name != "matplotlib":
            raise
        raise ModuleNotFoundError("Install alignment-checker[review] for static review figures") from exc
    return Figure(figsize=(width, height), layout="constrained")


def _decorate(axes: Axes) -> None:
    axes.set_axisbelow(True)
    axes.grid(color="#d9e1e8", linewidth=0.6)
    axes.spines[["top", "right"]].set_visible(False)


def _window(axes: Axes, review: Review) -> None:
    window = review.window
    first, last = review.rows[0].s_m, review.rows[-1].s_m
    if first < window.start_m:
        axes.axvspan(first, window.start_m, color=_CONTEXT, label="Context")
    if last > window.end_m:
        axes.axvspan(window.end_m, last, color=_CONTEXT, label="_nolegend_" if first < window.start_m else "Context")
    for index, (first, last) in enumerate(window.editable):
        axes.axvspan(first, last, color=_EDITABLE, label="Editable" if index == 0 else "_nolegend_")
    axes.axvline(window.start_m, color="#53677a", linewidth=0.9)
    axes.axvline(window.end_m, color="#53677a", linewidth=0.9)


def _provenance(review: Review, member: str) -> str:
    points = [row.baseline if member == "Baseline" else row.option for row in review.rows]
    alignments = ", ".join(dict.fromkeys(point.alignment for point in points))
    sources = ", ".join(dict.fromkeys(f"{point.source} ({point.resolution_m:g} m)" for point in points))
    return f"{member} · {alignments} · {sources}"


def _known(values: list[float | None]) -> list[float]:
    return [float("nan") if value is None else value for value in values]


def profile_figure(review: Review) -> Figure:
    """Return the linked terrain, design and signed cut/fill profile for the window.

    Chainage is canonical baseline ground distance in metres. Option samples
    retain their own locations and provenance in the interactive review.
    """
    figure = _figure(12, 8)
    elevation = figure.add_subplot(3, 1, 1)
    depth = figure.add_subplot(3, 1, 2, sharex=elevation)
    change = figure.add_subplot(3, 1, 3, sharex=elevation)
    figure.suptitle(
        f"{review.name} · Longitudinal profile\n"
        f"Screening samples · {review.level} · {review.frame.vertical_datum}\n"
        f"{_provenance(review, 'Baseline')}\n{_provenance(review, 'Option')}",
        fontsize=10,
        parse_math=False,
    )
    for axes in (elevation, depth, change):
        _window(axes, review)
        _decorate(axes)

    chainages = [row.s_m for row in review.rows]
    for label, points, color in (
        ("Baseline", [row.baseline for row in review.rows], _BASELINE),
        ("Option", [row.option for row in review.rows], _OPTION),
    ):
        elevation.plot(chainages, [point.design_m for point in points], ".-", color=color, label=f"{label} design")
        elevation.plot(
            chainages, _known([point.ground_m for point in points]), ".--", color=color, label=f"{label} ground"
        )
        depth.plot(chainages, _known([point.depth_m for point in points]), ".-", color=color, label=label)
    change.plot(chainages, _known([row.delta_m for row in review.rows]), ".-", color=_TERRAIN, label="Depth change")
    change.plot(
        chainages,
        [row.option.design_m - row.baseline.design_m for row in review.rows],
        ".-",
        color="#61468b",
        label="Design change",
    )
    ground_change = [
        row.option.ground_m - row.baseline.ground_m
        if row.baseline.ground_m is not None and row.option.ground_m is not None
        else None
        for row in review.rows
    ]
    change.plot(chainages, _known(ground_change), ".--", color="#53717e", label="Ground change")
    for axes in (depth, change):
        axes.axhline(0, color="#53677a", linewidth=0.9)
    change.plot(
        [row.s_m for row in review.rows if row.delta_m is None],
        [0.07 for row in review.rows if row.delta_m is None],
        "x",
        color="#812452",
        transform=change.get_xaxis_transform(),
        label="Missing comparison",
    )
    elevation.set_ylabel("Elevation (m)")
    depth.set_ylabel("Design - ground (m)\n+ fill, - cut")
    change.set_ylabel("Option - baseline (m)")
    change.set_xlabel("Baseline ground chainage (m)")
    for axes in (elevation, depth, change):
        axes.legend(loc="best", ncols=3, fontsize="small")
    return figure


def section_figure(review: Review, s_m: float) -> Figure:
    """Return baseline and option native sections at an exact sampled baseline chainage.

    Offset is positive to the left of each alignment's direction. Each panel
    uses its own native station and lateral origin. Design is shown only at
    the centreline since the review supplies no transverse design geometry.
    """
    row = review.at(s_m)
    figure = _figure(11, 5)
    baseline = figure.add_subplot(1, 2, 1)
    option = figure.add_subplot(1, 2, 2, sharex=baseline, sharey=baseline)
    figure.suptitle(
        f"{review.name} · Sections at baseline {row.s_m:g} m\n"
        f"Screening samples · {review.level} · {review.frame.vertical_datum}",
        parse_math=False,
    )
    for label, axes, point, color in (
        ("Baseline", baseline, row.baseline, _BASELINE),
        ("Option", option, row.option, _OPTION),
    ):
        _decorate(axes)
        axes.axvline(0, linewidth=0.9, color="#53677a")
        axes.plot(
            [offset for offset, _ in point.offsets],
            _known([ground for _, ground in point.offsets]),
            ".-",
            color=_TERRAIN,
            label="Sampled terrain",
        )
        axes.plot(0, point.design_m, "D", color=color, label="Centreline design")
        if point.ground_m is not None:
            axes.plot(0, point.ground_m, "o", color=_TERRAIN, label="Centreline terrain")
            depth = f"Centreline design - ground {point.design_m - point.ground_m:+.2f} m"
        else:
            depth = f"Centreline terrain missing · {point.reason or 'No sample'}"
        missing = [offset for offset, ground in point.offsets if ground is None]
        if missing:
            axes.plot(
                missing,
                [0.07] * len(missing),
                "x",
                color="#812452",
                transform=axes.get_xaxis_transform(),
                label="Missing offset terrain",
            )
        if not point.offsets:
            depth += "\nNo lateral terrain samples"
        axes.set_title(
            f"{label} · {point.alignment} at {point.s_m:g} m\n{point.source} ({point.resolution_m:g} m)\n{depth}",
            fontsize=9,
            parse_math=False,
        )
        axes.set_xlabel("Native offset (m) · positive left")
        axes.legend(loc="best", fontsize="small")
    baseline.set_ylabel("Elevation (m)")
    baseline.invert_xaxis()
    return figure


def overview_figure(review: Review) -> Figure:
    """Return a plan overview of supplied station traces and critical locations.

    Coordinates use the declared CRS and equal plan scale. Critical locations
    rank known sampled depth changes by magnitude within the selected window.
    """
    figure = _figure(12, 6)
    plan = figure.add_subplot(1, 1, 1)
    figure.suptitle(
        f"{review.name} · Corridor review overview\n"
        f"Screening samples · Vertical datum {review.frame.vertical_datum}\n"
        f"{fill('CRS ' + review.frame.horizontal_crs, width=100)}\n"
        f"Baseline window {review.window.start_m:g} to {review.window.end_m:g} m · "
        f"up to {review.window.context_m:g} m context each side",
        fontsize=11,
        parse_math=False,
    )
    has_context = len(review.rows) != len(review.selected)
    for label, points, selected, color in (
        ("Baseline", [row.baseline for row in review.rows], [row.baseline for row in review.selected], _BASELINE),
        ("Option", [row.option for row in review.rows], [row.option for row in review.selected], _OPTION),
    ):
        if has_context:
            plan.plot(
                [point.east_m for point in points],
                [point.north_m for point in points],
                ".--",
                color=color,
                alpha=0.55,
                label=f"{label} with context",
            )
        plan.plot(
            [point.east_m for point in selected],
            [point.north_m for point in selected],
            ".-",
            color=color,
            label=f"{label} review window",
        )
    critical = review.critical()
    if critical:
        plan.plot(
            [row.baseline.east_m for row in critical],
            [row.baseline.north_m for row in critical],
            "o",
            color="#812452",
            label="Critical baseline samples",
        )
    missing = [row.baseline for row in review.selected if row.delta_m is None]
    if missing:
        plan.plot(
            [point.east_m for point in missing],
            [point.north_m for point in missing],
            "x",
            color="#812452",
            label="Missing comparison",
        )
    labels = [
        f"{number}. {row.s_m:g} m  {row.delta_m:+.2f} m"
        for number, row in enumerate(critical, 1)
        if row.delta_m is not None
    ]
    plan.set_title("Largest |depth change| · " + (" / ".join(labels) or "No known comparisons"), fontsize=9)
    plan.set_xlabel("Easting (m)")
    plan.set_ylabel("Northing (m)")
    plan.set_aspect("equal", adjustable="datalim")
    plan.legend(fontsize="small")
    _decorate(plan)
    return figure
