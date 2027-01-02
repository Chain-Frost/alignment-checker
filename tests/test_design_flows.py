"""Analytical controls and fail-closed bindings for culvert design flows."""

import json
from dataclasses import replace
from hashlib import sha256
from math import inf, nextafter

import pytest
from corridor_control import FRAME, ref
from shapely import Polygon
from test_culvert_screen import EDGE, OPTIONS, SITE, SUB

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.culvert_screen import screen_culverts
from alignment_checker.design_flows import (
    FlowScope,
    ModelReview,
    ModelRun,
    RationalApproval,
    RationalInputs,
    Tailwater,
    catchment_design_flow,
    estimate_rational_peak,
    import_model_peak,
    model_design_flow,
)
from alignment_checker.formation import Coverage
from alignment_checker.spatial import FramedPolygon
from alignment_checker.waterways import (
    AlignmentTrace,
    AreaSupport,
    ContactType,
    CrossingInventory,
    CrossingOccurrence,
    DrainageBasis,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
)

BASIS = DrainageBasis(
    ref("flow graph"),
    ref("stage"),
    ref("scenario"),
    ref("terrain"),
    ref("conditioning"),
    ref("routing"),
    ref("area basis"),
    FramedPolygon(ref("support"), FRAME, Polygon(((-10, -10), (10, -10), (10, 10), (-10, 10)))),
)


def _inventory(*, clipped: bool = False, at_control: bool = True, repeated: bool = False) -> CrossingInventory:
    basis = replace(BASIS, ref=ref("clipped graph")) if clipped else BASIS
    nodes = (
        DrainageNode("upstream", (0, 5), (AreaSupport("upper support", 50_000),), ("outside",) if clipped else ()),
        DrainageNode("site", (0, 0), (AreaSupport("local support", 30_000),), ()),
        DrainageNode("lower control", (0, -2), (AreaSupport("lower support", 10_000),), ()),
        DrainageNode("downstream", (0, -5), (), ()),
    )
    reach = DrainageReach(
        ref("stream"),
        ((0, 5), (0, 0), (0, -2), (0, -5)),
        ((0, "upstream"), (1, "site"), (2, "lower control"), (3, "downstream")),
    )
    y = 0.0 if at_control else 1.0
    vertices = ((-5, y), (5, y), (5, -2), (-5, -2)) if repeated else ((-5, y), (5, y))
    stations = (0, 10, 12, 22) if repeated else (0, 10)
    return DrainageNetwork(basis, nodes, (reach,)).screen(AlignmentTrace(ref("road"), FRAME, vertices, stations))


def _crossing() -> CrossingOccurrence:
    (occurrence,) = _inventory().occurrences
    return occurrence


def _scope(occurrence: CrossingOccurrence, event: str = "storm-a") -> FlowScope:
    assert occurrence.contributing_area is not None
    basis = occurrence.contributing_area.basis
    return FlowScope(occurrence.key, ref("boundary case"), ref(event), basis.stage, basis.scenario, FRAME.ref)


def _approved(occurrence: CrossingOccurrence) -> RationalApproval:
    return RationalApproval(
        ref("calculation"),
        ref("synthetic method edition and clause"),
        ref("applicability for storm-a and outlet"),
        ref("engineer approval"),
        occurrence,
        RationalInputs(
            _scope(occurrence), ref("C survey"), ref("storm-a IDF"), ref("travel time"), 0.5, 90, 1200, 1200
        ),
        0,
        80_000,
    )


RUN = ModelRun(_scope(_crossing(), "storm-b"), ref("model request"), ref("hydrology release"), ref("run"), "a" * 64)


def _payload(**overrides: object) -> bytes:
    def entity(item: RevisionRef) -> dict[str, str]:
        return {"entity": item.entity_id, "revision": item.revision_id}

    scope = RUN.scope
    fields: dict[str, object] = {
        "schema_version": 1,
        "project": scope.crossing.graph.project_id,
        "crossing": {
            "graph": entity(scope.crossing.graph),
            "alignment": entity(scope.crossing.alignment),
            "reach": entity(scope.crossing.reach),
            "ordinal": scope.crossing.ordinal,
        },
        "case": entity(scope.case),
        "event": entity(scope.event),
        "stage": entity(scope.stage),
        "scenario": entity(scope.scenario),
        "frame": entity(scope.frame),
        "request": entity(RUN.request),
        "model": entity(RUN.model),
        "run": entity(RUN.run),
        "inputs_sha256": RUN.inputs_sha256,
        "result": entity(ref("hydrology artifact")),
        "state": "completed",
        "qa": "passed",
        "coverage": "complete",
        "variable": "discharge",
        "aggregation": "event_peak",
        "direction": "downstream",
        "unit": "m3/s",
        "discharge_m3_s": 2,
    }
    return json.dumps(fields | overrides).encode("utf-8")


def _review(payload: bytes) -> ModelReview:
    return ModelReview(ref("reviewed export"), sha256(payload).hexdigest())


def _tailwater(scope: FlowScope) -> Tailwater:
    return Tailwater(scope, ref("independent downstream level"), "local Z", 9.9)


def test_both_flows_feed_existing_screen() -> None:
    """Check a routed analytic control and imported event through the same catalogue."""
    occurrence = _crossing()
    assert occurrence.contributing_area is not None
    assert occurrence.contributing_area.known_area_m2 == 80_000
    approval = _approved(occurrence)
    tailwater = _tailwater(approval.inputs.scope)
    small = catchment_design_flow(approval, tailwater, (EDGE, SUB), inventory=_inventory())
    # 90 mm/h = 1/40,000 m/s. On 80,000 m² that is 2 m³/s of rain, with half running off.
    assert small.discharge_m3_s == 1
    assert small.source == approval.source
    assert small.tailwater_source == tailwater.source

    payload = _payload()
    peak = import_model_peak(payload)
    assert peak.run == RUN
    assert peak.payload_sha256 == sha256(payload).hexdigest()
    assert peak.coverage is Coverage.COMPLETE
    large = model_design_flow(payload, RUN, _review(payload), _tailwater(RUN.scope), (EDGE, SUB))
    assert large.discharge_m3_s == 2
    assert large.source == peak.result
    assert large.case == RUN.scope.case
    assert large.event == RUN.scope.event
    assert large.datum == "local Z"
    assert large.tailwater_rl_m == 9.9
    assert large.requirements == (EDGE, SUB)
    site = replace(SITE, key=occurrence.key)
    options = tuple(replace(option, crossing=occurrence.key) for option in OPTIONS)
    assert [row.status for row in screen_culverts(site, (small, large), options)] == [
        RuleStatus.FAIL,
        RuleStatus.PASS,
        RuleStatus.PASS,
    ]


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("extra", "unexpected"),
        ("project", " synthetic"),
        ("project", "\ud800"),
        ("variable", "water_level"),
        ("unit", "L/s"),
        ("aggregation", "instant"),
        ("direction", "upstream"),
        ("discharge_m3_s", True),
        ("discharge_m3_s", "2"),
        ("discharge_m3_s", inf),
        ("discharge_m3_s", 0),
        ("discharge_m3_s", -2),
        ("discharge_m3_s", 2**53 + 1),
        ("inputs_sha256", "A" * 64),
        ("coverage", "covered"),
        ("state", "done"),
        ("qa", "pass"),
    ],
)
def test_malformed_exports(field: str, invalid: object) -> None:
    """Reject unrecognised fields and values without coercion."""
    with pytest.raises(
        ValueError, match=r"schema|fields|trimmed|surrogates|discharge|constant|digest|Coverage|ModelState|ModelQA"
    ):
        import_model_peak(_payload(**{field: invalid}))


@pytest.mark.parametrize(
    "payload",
    [b"", b"\xff", b" " * 1_048_577, b"[" * 5000 + b"]" * 5000, b'{"a":{"x":1,"x":2}}'],
)
def test_malformed_messages(payload: bytes) -> None:
    """Require bounded UTF-8 messages with unique keys at every depth."""
    with pytest.raises(ValueError, match=r"bounded|decode|nested|Repeated|fields"):
        import_model_peak(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("state", "failed"),
        ("state", "cancelled"),
        ("state", "unsupported"),
        ("qa", "unknown"),
        ("qa", "failed"),
        ("coverage", "partial"),
        ("coverage", "unknown"),
    ],
)
def test_inspectable_but_unusable_model_peaks(field: str, value: str) -> None:
    """Retain diagnostic data without generating a screening input."""
    payload = _payload(**{field: value})
    assert import_model_peak(payload).discharge_m3_s == 2
    with pytest.raises(ValueError, match="completion, passed QA and complete coverage"):
        model_design_flow(payload, RUN, _review(payload), _tailwater(RUN.scope), ())


def test_stale_model_and_boundary_bindings() -> None:
    """An otherwise approved result cannot transfer across pinned case identities."""
    payload = _payload()
    review = _review(payload)
    tailwater = _tailwater(RUN.scope)
    for changed in (
        replace(RUN, request=ref("new request")),
        replace(RUN, model=ref("other release")),
        replace(RUN, run=ref("later run")),
        replace(RUN, inputs_sha256="b" * 64),
        replace(RUN, scope=replace(RUN.scope, event=ref("other event"))),
        replace(RUN, scope=replace(RUN.scope, frame=ref("other frame"))),
        replace(RUN, scope=replace(RUN.scope, stage=ref("other stage"))),
        replace(RUN, scope=replace(RUN.scope, scenario=ref("other scenario"))),
        replace(RUN, scope=replace(RUN.scope, case=ref("other case"))),
        replace(RUN, scope=replace(RUN.scope, crossing=replace(RUN.scope.crossing, ordinal=1))),
        replace(RUN, scope=replace(RUN.scope, crossing=replace(RUN.scope.crossing, alignment=ref("alternate road")))),
    ):
        with pytest.raises(ValueError, match="expected run"):
            model_design_flow(payload, changed, review, tailwater, ())
    with pytest.raises(ValueError, match="exact payload"):
        model_design_flow(_payload(discharge_m3_s=3), RUN, review, tailwater, ())
    with pytest.raises(ValueError, match="exact payload"):
        model_design_flow(payload + b"\n", RUN, review, tailwater, ())
    with pytest.raises(ValueError, match="same-project"):
        model_design_flow(payload, RUN, replace(review, approval=RevisionRef("other", "review", "1")), tailwater, ())
    with pytest.raises(ValueError, match="Tailwater"):
        model_design_flow(
            payload, RUN, review, replace(tailwater, scope=replace(RUN.scope, event=ref("elsewhere"))), ()
        )


@pytest.mark.parametrize("inventory", [_inventory(clipped=True), _inventory(at_control=False)])
def test_partial_catchment(inventory: CrossingInventory) -> None:
    """Mapped lower coverage and between-control areas cannot supply peak flow."""
    (occurrence,) = inventory.occurrences
    assert occurrence.contributing_area is not None
    assert occurrence.contributing_area.known_area_m2 is not None
    with pytest.raises(ValueError, match="complete, resolved"):
        estimate_rational_peak(_approved(occurrence), inventory=inventory)


def test_rational_limits_and_occurrence_binding() -> None:
    """Apply exact inclusive limits and preserve catchment and approval scope."""
    approval = _approved(_crossing())
    assert estimate_rational_peak(replace(approval, min_area_m2=80_000), inventory=_inventory()) == 1
    for changed in [
        replace(approval, max_area_m2=nextafter(80_000, 0)),
        replace(approval, min_area_m2=nextafter(80_000, inf)),
        replace(approval, max_area_m2=inf),
        replace(approval, occurrence=replace(approval.occurrence, contact=ContactType.TOUCH)),
        replace(approval, approval=RevisionRef("other", "approval", "1")),
        replace(approval, inputs=replace(approval.inputs, scope=replace(approval.inputs.scope, stage=ref("later")))),
        replace(approval, inputs=replace(approval.inputs, scope=replace(approval.inputs.scope, scenario=ref("other")))),
    ]:
        with pytest.raises(ValueError, match=r"area|occurrence|same-project|inventory"):
            estimate_rational_peak(changed, inventory=_inventory())
    with pytest.raises(ValueError, match="Tailwater"):
        catchment_design_flow(approval, _tailwater(RUN.scope), (), inventory=_inventory())


def test_catchment_frontier_and_stream_mask() -> None:
    """Reject contradictory completeness and an uncovered outlet."""
    approval = _approved(_crossing())
    occurrence = approval.occurrence
    area = occurrence.contributing_area
    assert area is not None
    for invalid in (replace(area, frontier_ids=("unknown inlet",)), replace(area, position_resolved=False)):
        malformed = replace(occurrence, contributing_area=invalid)
        with pytest.raises(ValueError, match="complete, resolved"):
            estimate_rational_peak(
                replace(approval, occurrence=malformed), inventory=replace(_inventory(), occurrences=(malformed,))
            )
    clipped_mask = FramedPolygon(ref("away from outlet"), FRAME, Polygon(((1, 1), (2, 1), (2, 2), (1, 2))))
    uncovered = replace(area, basis=replace(area.basis, stream_coverage=clipped_mask))
    malformed = replace(occurrence, contributing_area=uncovered)
    inventory = replace(_inventory(), basis=uncovered.basis, occurrences=(malformed,))
    with pytest.raises(ValueError, match="outside the registered stream coverage"):
        estimate_rational_peak(replace(approval, occurrence=malformed), inventory=inventory)


def test_rational_event_inputs_and_numeric_range() -> None:
    """Check event dependence, invalid rainfall pairing and binary64 range."""
    approval = _approved(_crossing())
    inputs = approval.inputs
    assert (
        estimate_rational_peak(replace(approval, inputs=replace(inputs, intensity_mm_h=180)), inventory=_inventory())
        == 2
    )
    assert (
        estimate_rational_peak(replace(approval, inputs=replace(inputs, intensity_mm_h=1e308)), inventory=_inventory())
        > 1e305
    )
    for change in (
        {"coefficient": 0},
        {"coefficient": 1.01},
        {"intensity_mm_h": inf},
        {"intensity_mm_h": 0},
        {"duration_s": nextafter(1200, inf)},
    ):
        with pytest.raises(ValueError, match=r"coefficient|intensity|duration"):
            replace(inputs, **change)
    tiny = replace(inputs, coefficient=nextafter(0, inf), intensity_mm_h=nextafter(0, inf))
    with pytest.raises(ValueError, match="positive"):
        estimate_rational_peak(replace(approval, inputs=tiny), inventory=_inventory())


def test_rejects_same_graph_catchment_substitution() -> None:
    """The engineering approval cannot substitute a different routed control on the same graph."""
    # A repeated reach crosses the trace again at a different exact routing control.
    inventory = _inventory(repeated=True)
    first, second = inventory.occurrences
    assert first.key.graph == second.key.graph
    assert first.key.reach == second.key.reach
    assert first.key != second.key
    assert first.contributing_area is not None
    assert second.contributing_area is not None
    assert first.contributing_area.known_area_m2 != second.contributing_area.known_area_m2
    assert first.contributing_area.coverage is second.contributing_area.coverage is Coverage.COMPLETE
    assert first.contributing_area.position_resolved
    assert second.contributing_area.position_resolved
    approval = replace(_approved(first), max_area_m2=100_000)
    assert estimate_rational_peak(approval, inventory=inventory) == 1
    assert estimate_rational_peak(replace(_approved(second), max_area_m2=100_000), inventory=inventory) == 1.125
    stale = replace(approval, occurrence=replace(first, contributing_area=second.contributing_area))
    with pytest.raises(ValueError, match="does not match the trusted crossing inventory"):
        catchment_design_flow(stale, _tailwater(approval.inputs.scope), (), inventory=inventory)
    for occurrences in ((second,), (first, first, second)):
        with pytest.raises(ValueError, match="does not match the trusted crossing inventory"):
            estimate_rational_peak(approval, inventory=replace(inventory, occurrences=occurrences))
