"""Compare local review work and visual evidence against the full corridor."""

from time import perf_counter

from alignment_checker.review_demo import demo
from alignment_checker.review_html import review_html


def test_section_query_work_and_html() -> None:
    """Measure runtime descriptively and gate deterministic work and sample identity."""
    start = perf_counter()
    local = demo(fixed=True, gap=True)
    mid = perf_counter()
    full = demo(fixed=True, gap=True, whole=True)
    end = perf_counter()
    small = review_html(local)
    large = review_html(full)
    print(
        f"local {len(local.rows)} rows {mid - start:.4f}s {len(small)} characters, corridor {len(full.rows)} rows {end - mid:.4f}s {len(large)} characters"
    )
    assert len(local.rows) == 41
    assert len(full.rows) == 601
    assert local.rows == full.rows[235:276]
    assert len(small) < len(large)
    assert local.at(25500).delta_m is None
    assert local.at(25500) not in local.critical(41)
    assert all(r.option.alignment == r.baseline.alignment for r in local.rows)
