"""Exercise screening figures and the standalone review payload."""

from dataclasses import replace
from io import BytesIO
from json import loads
from math import isnan
from re import search
from typing import TYPE_CHECKING, cast

import pytest

from alignment_checker.review_demo import demo
from alignment_checker.review_html import review_html
from alignment_checker.review_plots import overview_figure, profile_figure, section_figure

if TYPE_CHECKING:
    from matplotlib.axes import Axes


def test_static_screening_figures_use_exact_samples_and_gaps() -> None:
    """Check native offsets, provenance, missing observations and PNG rendering."""
    pytest.importorskip("matplotlib")
    review = demo(gap=True)
    station = 25500
    profile = profile_figure(review)
    elevation, _, change = profile.get_axes()
    option_ground = next(line for line in elevation.get_lines() if line.get_label() == "Option ground")
    index = tuple(row.s_m for row in review.rows).index(station)
    assert isnan(cast("list[float]", option_ground.get_ydata())[index])
    missing = next(line for line in change.get_lines() if line.get_label() == "Missing comparison")
    assert list(cast("list[float]", missing.get_xdata())) == [station]

    section = section_figure(review, station)
    baseline_axes, option_axes = section.get_axes()
    assert baseline_axes.xaxis_inverted()
    assert option_axes.xaxis_inverted()
    assert review.at(station).option.source in option_axes.get_title()
    assert "terrain missing" in option_axes.get_title()
    with pytest.raises(ValueError, match="No sample"):
        section_figure(review, station + 1)

    whole = demo(whole=True, gap=True)
    overview = overview_figure(whole)
    overview_axes: Axes = overview.get_axes()[0]
    selected = next(line for line in overview_axes.get_lines() if line.get_label() == "Baseline review window")
    eastings = list(cast("list[float]", selected.get_xdata()))
    assert eastings == [row.baseline.east_m for row in whole.selected]
    assert (eastings[0], eastings[-1]) == (0, 60000)
    for figure in (profile, section, overview):
        stream = BytesIO()
        figure.savefig(stream, format="png")  # pyright: ignore[reportUnknownMemberType]
        assert stream.getvalue().startswith(b"\x89PNG\r\n\x1a\n")


def test_standalone_review_preserves_missing_data_and_escapes_markup() -> None:
    """Verify that labels stay inert and paired native coordinates survive serialization."""
    review = demo(fixed=True, gap=True)
    row = review.at(25500)
    injected = "</script><script>globalThis.injected = true</script>"
    altered = replace(row, option=replace(row.option, s_m=25501, reason=injected))
    review = replace(review, name=injected, rows=tuple(altered if r == row else r for r in review.rows))
    document = review_html(review)
    assert injected not in document
    assert "globalThis.injected" in document
    assert "&lt;/script&gt;" in document
    assert "script-src 'sha256-" in document
    assert "<script src=" not in document
    assert "javascript:" not in document
    embedded = search(r'id="review-data">(.*?)</script>', document)
    assert embedded is not None
    payload = cast("dict[str, list[dict[str, object]]]", loads(embedded[1]))
    item = next(value for value in payload["rows"] if value["s_m"] == 25500)
    option = cast("dict[str, object]", item["option"])
    assert option["s_m"] == 25501
    assert option["alignment"] == row.baseline.alignment
    assert option["source"] == row.option.source
    assert option["resolution_m"] == row.option.resolution_m
    assert option["ground_m"] is None
    assert option["reason"] == injected
    assert item["delta_m"] is None
