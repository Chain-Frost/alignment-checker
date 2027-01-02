"""Archive, rescreen and verify two profiles against independent synthetic controls."""

from dataclasses import replace
from hashlib import sha256

import pytest
from corridor_control import model_for, ref
from test_hydraulic_screen import EVENTS, NET, PEAK, RULE, SECOND
from test_scenario import ENGINE
from test_work_scenario import work

from alignment_checker.contracts import RuleStatus
from alignment_checker.profile_io import encode_report
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.scenario import encode_study, restore_study
from alignment_checker.study import Alternative, Study, screen_study
from alignment_checker.study_io import study_report


def study() -> Study:
    """Two constant heights with a cheaper but inadequate low option."""
    first = work(4)
    base = first.record.geometry
    level = ref("lower")
    profile = replace(base.profile, level_model=level, elements=(replace(base.profile.elements[0], z_start_m=10.5),))
    g = replace(base, profile=profile)
    model = model_for(level)
    left, right, widen = first.model.rules
    updated = replace(
        first.model, probes=model.probes, rules=tuple(replace(r, height_reference=level) for r in (left, right, widen))
    )
    bands = tuple(
        replace(
            b,
            envelope=ref(f"low-{i}"),
            inputs=tuple(
                replace(
                    s,
                    request=replace(
                        s.request, reference_level=level, design_pivot=replace(s.request.design_pivot, z_m=10.5)
                    ),
                    terrain=replace(s.terrain, sample=g.sample(replace(s.terrain.sample.query, level_model=level))),
                    trace_ref=ref(f"low-{i}-{j}"),
                )
                for j, s in enumerate(b.inputs)
            ),
        )
        for i, b in enumerate(first.bands)
    )
    low = replace(
        first,
        record=replace(first.record, geometry=g),
        model=updated,
        bands=bands,
        scenario=ref("low"),
        event=ref("low-work"),
    )
    peaks = tuple(replace(p, profile=level, source=ref("low-model"), low_m=10, high_m=10) for p in (PEAK, SECOND))
    return Study(
        NET.basis.scenario,
        ref("formation"),
        ProfileLimits(ref("limits"), 10, 12, 0, 0, ()),
        RULE,
        EVENTS,
        NET,
        (Alternative(low, peaks), Alternative(first, (PEAK, SECOND))),
        2,
    )


def test_screen() -> None:
    """Cheaper rejected row, capped result and missing evidence remain distinct."""
    source = study()
    data = encode_study(source)
    restored = restore_study(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
    assert restored == source
    run = screen_study(restored)
    assert run.frontier == (ref("case-4"),)
    assert [r.status(run.scope) for r in run.evaluated] == [RuleStatus.FAIL, RuleStatus.PASS]
    assert [[v.low for v in r.values] for r in run.evaluated] == [[900, 250], [1600, 600]]
    short = screen_study(replace(source, budget=1))
    assert not short.all_failed
    assert not short.frontier
    low, high = source.alternatives
    unknown = screen_study(replace(source, alternatives=(low, replace(high, peaks=(PEAK,)))))
    assert not unknown.all_failed
    assert not unknown.frontier
    assert unknown.evaluated[-1].status(run.scope) is RuleStatus.UNVERIFIED


def test_report() -> None:
    """The saved result digest covers all candidate records including rejections."""
    data = encode_study(study())
    pin = sha256(data).hexdigest()
    plan = study_report(data, operation="plan", engine=ENGINE, expected_sha256=pin)
    assert "evaluated" not in plan
    result = study_report(data, operation="run", engine=ENGINE, expected_sha256=pin)
    assert result["state"] == "complete"
    digest = sha256(encode_report(result)).hexdigest()
    assert (
        study_report(data, operation="verify", engine=ENGINE, expected_sha256=pin, result_sha256=digest)["state"]
        == "verified"
    )
    assert (
        study_report(data, operation="verify", engine=ENGINE, expected_sha256=pin, result_sha256="a" * 64)["code"]
        == "RESULT_CONFLICT"
    )
    assert study_report(data, operation="run", engine=ENGINE, expected_sha256="0" * 64)["code"] == "DIGEST_CONFLICT"


def test_conflicts() -> None:
    """Inconsistent prices and duplicated designs cannot enter a comparison."""
    source = study()
    low, high = source.alternatives
    with pytest.raises(ValueError, match="Duplicate"):
        replace(source, alternatives=(low, low))
    with pytest.raises(ValueError, match="Incomparable"):
        replace(
            source, alternatives=(low, replace(high, work=replace(high.work, book=replace(high.work.book, rates=()))))
        )


def test_changed_terrain() -> None:
    """A shared revision label does not permit changed survey data."""
    source = study()
    low, high = source.alternatives
    first, last = high.work.bands
    a, b = first.inputs
    changed = replace(a, terrain=replace(a.terrain, runs=()))
    modified = replace(high.work, bands=(replace(first, inputs=(changed, b)), last))
    with pytest.raises(ValueError, match="terrain"):
        replace(source, alternatives=(low, replace(high, work=modified)))


def test_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stream client can plan, screen, verify and reject a changed result."""
    import io
    import json
    import sys

    from alignment_checker.__main__ import main

    data = encode_study(study())
    digest = sha256(data).hexdigest()

    def call(*args: str, code: int = 0) -> bytes:
        output = io.BytesIO()
        with monkeypatch.context() as m:
            m.setattr(sys, "argv", ["alignment_checker", "study", args[0], ENGINE, digest, *args[1:]])
            m.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))
            stream = io.TextIOWrapper(output)
            m.setattr(sys, "stdout", stream)
            assert main() == code
            return output.getvalue()

    assert json.loads(call("plan"))["state"] == "planned"
    value = call("run")
    assert json.loads(value)["state"] == "complete"
    assert json.loads(call("verify", sha256(value).hexdigest()))["state"] == "verified"
    assert json.loads(call("verify", "0" * 64, code=2))["code"] == "RESULT_CONFLICT"


def test_missing_peak_diagnostic() -> None:
    """An available price cannot obscure a missing crossing event."""
    source = study()
    low, high = source.alternatives
    data = encode_study(replace(source, alternatives=(low, replace(high, peaks=(PEAK,)))))
    result = study_report(data, operation="run", engine=ENGINE, expected_sha256=sha256(data).hexdigest())
    encoded = encode_report(result)
    assert b"PEAK_CLEARANCE_FAIL" in encoded
    assert b"PEAK_CLEARANCE_UNVERIFIED" in encoded
    assert b'"peak":null' in encoded
    assert SECOND.event.entity_id.encode() in encoded
