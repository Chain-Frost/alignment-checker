"""Analytic controls for the portable waterway screen."""

from dataclasses import replace
from math import hypot, inf, nextafter, pi

import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef
from alignment_checker.formation import Coverage
from alignment_checker.project import DistanceBasis, SpatialContext
from alignment_checker.spatial import FramedPolygon
from alignment_checker.waterways import (
    AlignmentTrace,
    AreaSupport,
    ContactType,
    DrainageBasis,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
    FloodplainIndex,
)

# ADR 0009 fixture tolerances. Status, identity and topology must match exactly.
METRE_ABS = 1e-9
AREA_ABS = 1e-9
RADIAN_ABS = 1e-12


def _ref(entity: str, revision: str = "1") -> RevisionRef:
    return RevisionRef("synthetic", entity, revision)


def _box(x_min: float, y_min: float, x_max: float, y_max: float) -> Polygon:
    return Polygon(((x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max)))


FRAME = SpatialContext(_ref("frame"), "engineering EN", "local Z", "m", "m", DistanceBasis.GROUND)
MASK = FramedPolygon(_ref("stream-support"), FRAME, _box(-10, -10, 10, 10))
BASIS = DrainageBasis(
    _ref("graph"),
    _ref("stage"),
    _ref("scenario"),
    _ref("terrain"),
    _ref("conditioning"),
    _ref("routing"),
    _ref("area-method"),
    MASK,
)


def _trace(vertices: tuple[tuple[float, float], ...], stations: tuple[float, ...]) -> AlignmentTrace:
    return AlignmentTrace(_ref("alignment"), FRAME, vertices, stations)


def _branching_network(*, clipped: bool = False, seam: bool = False) -> DrainageNetwork:
    nodes = (
        DrainageNode("A", (2, 8), (AreaSupport("A-map", 100),), ()),
        DrainageNode("B", (6, 8), (AreaSupport("B-map", 75 if clipped else 200),), ("boundary-b",) if clipped else ()),
        DrainageNode("H", (4, 8), (), ()),
        DrainageNode("J", (4, 6), (AreaSupport("J-map", 50),), ()),
        DrainageNode("O", (4, 2), (AreaSupport("O-map", 25),), ()),
        DrainageNode("T", (4, 0), (), ()),
    )
    a = DrainageReach(_ref("reach-a"), ((2, 8), (4, 6)), ((0, "A"), (1, "J")))
    b = DrainageReach(_ref("reach-b"), ((6, 8), (4, 6)), ((0, "B"), (1, "J")))
    main = DrainageReach(
        _ref("main"),
        ((4, 8), (4, 6), (4, 4), (4, 2), (4, 0)) if seam else ((4, 8), (4, 6), (4, 2), (4, 0)),
        ((0, "H"), (1, "J"), (3, "O"), (4, "T")) if seam else ((0, "H"), (1, "J"), (2, "O"), (3, "T")),
    )
    basis = replace(BASIS, ref=_ref("graph", "clipped")) if clipped else BASIS
    return DrainageNetwork(basis, nodes[::-1] if seam else nodes, (b, main, a) if seam else (a, b, main))


@pytest.mark.parametrize(("clipped", "expected"), [(False, (375, 350)), (True, (250, 225))])
def test_adr_repeated_reach_and_cached_branching_area(clipped: bool, expected: tuple[int, int]) -> None:
    """Check both cross positions against independent known tributary totals."""
    network = _branching_network(clipped=clipped)
    trace = _trace(((0, 2), (6, 2), (6, 6), (0, 6)), (0, 6, 10, 16))
    inventory = network.screen(trace)
    assert inventory.coverage is Coverage.COMPLETE
    first, second = inventory.occurrences
    assert [hit.start_xy_m for hit in (first, second)] == [(4, 2), (4, 6)]
    assert first.key.reach == second.key.reach == _ref("main")
    assert first.key != second.key
    for hit, station, control, expected_area in zip((first, second), (4, 12), ("O", "J"), expected, strict=True):
        assert hit.contact is ContactType.TRANSVERSE
        assert hit.start == hit.end
        assert hit.start.s_m == pytest.approx(station, rel=0, abs=METRE_ABS)
        assert hit.angle_rad == pytest.approx(pi / 2, rel=0, abs=RADIAN_ABS)
        assert hit.skew_rad == pytest.approx(0, rel=0, abs=RADIAN_ABS)
        area = hit.contributing_area
        assert area is not None
        assert area is network.area_at_control(control)
        assert area.position_resolved
        assert area.known_area_m2 == pytest.approx(expected_area, rel=0, abs=AREA_ABS)
        if clipped:
            assert area.coverage is Coverage.PARTIAL
            assert area.frontier_ids == ("boundary-b",)
            assert area.total_area_m2 is None
        else:
            assert area.coverage is Coverage.COMPLETE
            assert area.frontier_ids == ()
            assert area.total_area_m2 == pytest.approx(expected_area, rel=0, abs=AREA_ABS)
    assert inventory == network.screen(trace)
    assert network.area_at_control("T").coverage is network.area_at_control("O").coverage


def test_tile_seams_and_identical_xy_traversals_preserve_occurrences() -> None:
    """Refine the trace and reach segmentation without changing physical hits."""
    baseline = _branching_network()
    split = _branching_network(seam=True)
    trace = _trace(((0, 2), (6, 2), (0, 2)), (0, 6, 12))
    on_seams = _trace(((0, 2), (4, 2), (6, 2), (4, 2), (0, 2)), (0, 4, 6, 8, 12))
    original = baseline.screen(trace)
    assert original == split.screen(on_seams)
    assert [hit.start.s_m for hit in original.occurrences] == [4, 8]
    assert [hit.start_xy_m for hit in original.occurrences] == [(4, 2), (4, 2)]
    assert len({hit.key for hit in original.occurrences}) == 2


def test_oblique_interior_crossing_preserves_position_uncertainty() -> None:
    """Measure 45-degree skew while retaining only prior-control area evidence."""
    trace = _trace(((3, 3), (5, 5)), (0, hypot(2, 2)))
    (hit,) = _branching_network().screen(trace).occurrences
    assert hit.contact is ContactType.TRANSVERSE
    assert hit.start.s_m == pytest.approx(hypot(1, 1), rel=0, abs=METRE_ABS)
    assert hit.angle_rad == pytest.approx(pi / 4, rel=0, abs=RADIAN_ABS)
    assert hit.skew_rad == pytest.approx(pi / 4, rel=0, abs=RADIAN_ABS)
    assert hit.contributing_area is not None
    assert hit.contributing_area.upstream_control == "J"
    assert hit.contributing_area.known_area_m2 == pytest.approx(350, rel=0, abs=AREA_ABS)
    assert hit.contributing_area.coverage is Coverage.PARTIAL
    assert not hit.contributing_area.position_resolved
    assert hit.contributing_area.total_area_m2 is None


def test_touch_overlap_and_shared_overlap_endpoint() -> None:
    """Keep a reversal touch and merge overlap segments without an endpoint duplicate."""
    network = _branching_network()
    tangent = _trace(((2, 0), (4, 0), (2, 1)), (0, 2, 2 + hypot(2, 1)))
    (touch,) = network.screen(tangent).occurrences
    assert touch.contact is ContactType.TOUCH
    assert touch.angle_rad is touch.skew_rad is None
    overlap = _trace(((2, 3), (4, 3), (4, 5), (4, 6), (5, 6)), (0, 2, 4, 5, 6))
    (interaction,) = network.screen(overlap).occurrences
    assert interaction.contact is ContactType.OVERLAP
    assert interaction.start.s_m == pytest.approx(2, rel=0, abs=METRE_ABS)
    assert interaction.end.s_m == pytest.approx(5, rel=0, abs=METRE_ABS)
    assert interaction.angle_rad is interaction.skew_rad is interaction.contributing_area is None


def test_reach_endpoint_ownership_and_ambiguous_confluence() -> None:
    """Deduplicate a continuation and retain uncertainty at an unpaired junction."""
    nodes = (DrainageNode("A", (0, 2), (), ()), DrainageNode("J", (0, 0), (), ()), DrainageNode("D", (0, -2), (), ()))
    upstream = DrainageReach(_ref("incoming"), ((0, 2), (0, 0)), ((0, "A"), (1, "J")))
    downstream = DrainageReach(_ref("outgoing"), ((0, 0), (0, -2)), ((0, "J"), (1, "D")))
    trace = _trace(((-1, 0), (1, 0)), (0, 2))
    (point,) = DrainageNetwork(BASIS, nodes, (upstream, downstream)).screen(trace).occurrences
    assert point.key.reach == downstream.ref
    assert point.contact is ContactType.TRANSVERSE
    assert point.angle_rad == pytest.approx(pi / 2, rel=0, abs=RADIAN_ABS)

    overlap_trace = _trace(((0, 1), (0, 0), (1, 0)), (0, 1, 2))
    (overlap,) = DrainageNetwork(BASIS, nodes, (upstream, downstream)).screen(overlap_trace).occurrences
    assert overlap.key.reach == upstream.ref
    assert overlap.contact is ContactType.OVERLAP

    other = DrainageNode("B", (-1, 2), (), ())
    other_reach = DrainageReach(_ref("other"), (other.xy_m, (0, 0)), ((0, "B"), (1, "J")))
    network = DrainageNetwork(BASIS, (*nodes, other), (downstream, other_reach, upstream))
    (point,) = network.screen(trace).occurrences
    assert point.key.reach == downstream.ref
    assert point.contact is ContactType.AMBIGUOUS
    assert point.angle_rad is point.skew_rad is None


def test_inventory_coverage_is_independent_of_known_crossings() -> None:
    """Retain known hits across missing stream support within the query."""
    network = _branching_network()
    trace = _trace(((0, 2), (6, 2), (6, 6), (0, 6)), (0, 6, 10, 16))
    complete = network.screen(trace)
    hole = Polygon(_box(-10, -10, 10, 10).exterior.coords, [_box(5.5, 3, 6.5, 5).exterior.coords])
    gap = FramedPolygon(_ref("gap"), FRAME, hole)
    incomplete = DrainageNetwork(replace(BASIS, stream_coverage=gap), network.nodes, network.reaches).screen(trace)
    assert incomplete.coverage is Coverage.PARTIAL
    assert [hit.key for hit in incomplete.occurrences] == [hit.key for hit in complete.occurrences]
    assert network.screen(_trace(((20, 0), (30, 0)), (0, 10))).coverage is Coverage.UNKNOWN


def test_floodplain_exposure_uses_displaced_full_footprint_and_catalogue_holes() -> None:
    """Report known areal exposure and boundary contact even with partial coverage."""
    footprint = FramedPolygon(_ref("footprint"), FRAME, _box(0, 1, 4, 3))
    flood = FramedPolygon(_ref("flood"), FRAME, _box(1, 2, 5, 5))
    boundary = FramedPolygon(_ref("edge-flood"), FRAME, _box(1, 3, 5, 5))
    trace = _trace(((0, 1.5), (4, 1.5)), (0, 4))
    assert not flood.geometry.intersects(trace.geometry)
    hole = Polygon(_box(-5, -5, 5, 5).exterior.coords, [_box(3, 1, 3.5, 2).exterior.coords])
    mask = FramedPolygon(_ref("flood-coverage"), FRAME, hole)
    result = FloodplainIndex(_ref("flood-case"), mask, (flood, boundary)).screen(footprint)
    assert result.coverage is Coverage.PARTIAL
    assert result.footprint == footprint.ref
    assert result.coverage_mask == mask.ref
    assert [hit.extent for hit in result.hits] == [boundary.ref, flood.ref]
    assert [hit.area_m2 for hit in result.hits] == pytest.approx([0, 3], rel=0, abs=AREA_ABS)
    assert FloodplainIndex(_ref("empty-case"), mask, ()).screen(footprint).hits == ()


def test_reject_invalid_routing_and_incompatible_frame() -> None:
    """Fail closed on graph ambiguity, duplicated support and stale coordinates."""
    network = _branching_network()
    with pytest.raises(ValueError, match="one routing owner"):
        DrainageNetwork(
            BASIS, (*network.nodes, DrainageNode("duplicate", (1, 0), (AreaSupport("A-map", 42),), ())), network.reaches
        )
    back = DrainageReach(_ref("back"), ((4, 0), (4, 8)), ((0, "T"), (1, "H")))
    with pytest.raises(ValueError, match="Cyclic"):
        DrainageNetwork(BASIS, network.nodes, (*network.reaches, back))
    split = DrainageReach(_ref("split"), ((4, 8), (4, 0)), ((0, "H"), (1, "T")))
    with pytest.raises(ValueError, match="Multiple outgoing"):
        DrainageNetwork(BASIS, network.nodes, (*network.reaches, split))
    foreign = replace(FRAME, ref=_ref("frame", "2"))
    trace = replace(_trace(((0, 2), (6, 2)), (0, 6)), frame=foreign)
    with pytest.raises(ValueError, match="same pinned spatial frame"):
        network.screen(trace)


def test_area_unknown_without_mapped_support_and_exact_accumulation() -> None:
    """Distinguish no support from zero and avoid cumulative area roundoff."""
    unknown = DrainageNode("unknown", (1, 4), (), ("mapped-edge",))
    assert DrainageNetwork(BASIS, (unknown,), ()).area_at_control("unknown").known_area_m2 is None
    closed = replace(unknown, frontier_ids=())
    assert DrainageNetwork(BASIS, (closed,), ()).area_at_control("unknown").total_area_m2 == 0
    nodes = tuple(
        DrainageNode(str(i), (0, i), (AreaSupport(str(i), value),), ()) for i, value in enumerate((1e16, 1.0, 1.0))
    )
    reach = DrainageReach(
        _ref("long"), tuple(node.xy_m for node in nodes), tuple(enumerate(node.node_id for node in nodes))
    )
    assert DrainageNetwork(BASIS, nodes, (reach,)).area_at_control("2").total_area_m2 == 10_000_000_000_000_002


def test_station_interpolation_preserves_exact_identity() -> None:
    """An exactly representable affine station survives division and scaling."""
    a = DrainageNode("A", (55, 2), (), ())
    b = DrainageNode("B", (55, -2), (), ())
    stream = DrainageReach(_ref("stream"), (a.xy_m, b.xy_m), ((0, "A"), (1, "B")))
    trace = _trace(((0, 0), (100, 0)), (0, 100))
    (hit,) = DrainageNetwork(BASIS, (a, b), (stream,)).screen(trace).occurrences
    assert hit.start.s_m == 55


def test_collinear_seam_preserves_oblique_angle() -> None:
    """Unequal segment lengths on an oblique line preserve its tangent angle."""
    a = DrainageNode("A", (0, 3), (), ())
    b = DrainageNode("B", (0, -3), (), ())
    stream = DrainageReach(_ref("stream"), (a.xy_m, b.xy_m), ((0, "A"), (1, "B")))
    network = DrainageNetwork(BASIS, (a, b), (stream,))
    trace = _trace(((-1, -1), (3, 3)), (0, 4))
    refined = _trace(((-1, -1), (0, 0), (3, 3)), (0, 1, 4))
    assert network.screen(trace) == network.screen(refined)
    (hit,) = network.screen(refined).occurrences
    assert hit.angle_rad == pytest.approx(pi / 4, rel=0, abs=RADIAN_ABS)


def test_distinguishable_near_parallel_crossing_is_transverse() -> None:
    """Angular classification must survive two bearings rounding identically."""
    stream_y = nextafter(3.0, inf)
    a = DrainageNode("A", (-1, -stream_y), (), ())
    b = DrainageNode("B", (1, stream_y), (), ())
    stream = DrainageReach(_ref("stream"), (a.xy_m, (0, 0), b.xy_m), ((0, "A"), (2, "B")))
    trace = _trace(((-1, -3), (0, 0), (1, 3)), (0, 4, 8))
    (hit,) = DrainageNetwork(BASIS, (a, b), (stream,)).screen(trace).occurrences
    assert hit.contact is ContactType.TRANSVERSE
    assert hit.start.s_m == 4
    assert hit.angle_rad is not None
    assert hit.angle_rad > 0
    assert hit.angle_rad == pytest.approx((stream_y - 3) / 10, rel=0, abs=RADIAN_ABS)


def test_skew_is_retained_when_angle_rounds_to_perpendicular() -> None:
    """Compute near-zero skew directly instead of subtracting rounded angles."""
    tilt = 2.0**-54
    a = DrainageNode("A", (-tilt, -1), (), ())
    b = DrainageNode("B", (tilt, 1), (), ())
    stream = DrainageReach(_ref("stream"), (a.xy_m, b.xy_m), ((0, "A"), (1, "B")))
    trace = _trace(((-1, 0), (1, 0)), (0, 2))
    (hit,) = DrainageNetwork(BASIS, (a, b), (stream,)).screen(trace).occurrences
    assert hit.contact is ContactType.TRANSVERSE
    assert hit.angle_rad == pi / 2
    assert hit.skew_rad == tilt
