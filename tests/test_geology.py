"""Check exact layered earthwork volumes and refusal of incomplete geometry."""

from collections.abc import Callable
from dataclasses import replace
from fractions import Fraction as F

import pytest
from corridor_control import ref

from alignment_checker.contracts import RevisionRef
from alignment_checker.geology import GeologicalBalance, GeologicalLayer, GeologicalSurface, classify_geology
from alignment_checker.materials import MaterialRef, MaterialState
from alignment_checker.project import DistanceBasis, SpatialContext
from alignment_checker.stripping import GroundClass
from alignment_checker.survey_volumes import GrossMeasures

FRAME = SpatialContext(ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
SOIL = MaterialRef(ref("soil"), "topsoil")
CLAY = MaterialRef(ref("clay"), "unsuitable")
ROCK = MaterialRef(ref("rock"), "rock")
FILL = MaterialRef(ref("fill"), "design fill")
REPLACEMENT = MaterialRef(ref("gravel"), "replacement")
APPROVAL = ref("geotechnical-review")
GROSS = GrossMeasures(F(8), F(4), F(4))


def surface(name: str, level: Callable[[int, int], float], *, alternate: bool = False) -> GeologicalSurface:
    """Mesh a rectangular 4 m by 2 m footprint with either diagonal."""
    a, b, c, d = tuple((x, y, level(x, y)) for x, y in ((0, 0), (4, 0), (4, 2), (0, 2)))
    triangles = ((a, b, d), (b, c, d)) if alternate else ((a, b, c), (a, c, d))
    return GeologicalSurface(ref(name), FRAME, triangles)


GROUND = surface("ground", lambda _, y: 10 + y / 2)
DESIGN = surface("formation", lambda x, y: 8 + y / 2 + x, alternate=True)
LAYERS = (
    GeologicalLayer(surface("soil-base", lambda x, y: 10 + y / 2 - x / 4), SOIL, GroundClass.STRIP),
    GeologicalLayer(surface("clay-base", lambda x, y: 9 + y / 2 - x / 2, alternate=True), CLAY, GroundClass.UNSUITABLE),
    GeologicalLayer(surface("rock-base", lambda _, y: 6 + y / 2), ROCK, GroundClass.COMPETENT),
)


def run(
    ground: GeologicalSurface = GROUND,
    design: GeologicalSurface = DESIGN,
    layers: tuple[GeologicalLayer, ...] = LAYERS,
    gross: GrossMeasures = GROSS,
) -> GeologicalBalance:
    """Reconcile with independent gross quantities for the fixture."""
    return classify_geology(ground, design, layers, gross=gross, approval=APPROVAL, fill=FILL, replacement=REPLACEMENT)


def test_variable_strip_and_overexcavation() -> None:
    """Integrate variable thickness exactly across opposing seams and signs."""
    result = run()
    assert result.gross == GROSS
    assert (result.approval, result.ground, result.design, result.frame) == (
        APPROVAL,
        GROUND.ref,
        DESIGN.ref,
        FRAME.ref,
    )
    assert result.bases == tuple(layer.base.ref for layer in LAYERS)
    # Soil depth is x/4 and clay thickness is 1+x/4. Rock is cut
    # from x=0 to 2/3 with depth 1-3x/2. Soil beyond design starts at x=8/5.
    assert [row.bank_m3 for row in result.removals] == [4, 12, F(2, 3)]
    assert [row.additional_m3 for row in result.removals] == [F(16, 5), F(142, 15), 0]
    assert result.replacement_m3 == F(38, 3)
    assert [m.volume_m3 for m in result.measures] == [4, 12, float(F(2, 3)), 4, float(F(38, 3))]
    assert [m.state for m in result.measures] == [MaterialState.BANK] * 3 + [MaterialState.COMPACTED] * 2
    assert [m.material for m in result.measures] == [SOIL, CLAY, ROCK, FILL, REPLACEMENT]


def test_winding_and_face_order() -> None:
    """Shared seams and quantities are independent of triangle traversal."""
    reordered = replace(GROUND, triangles=tuple((c, b, a) for a, b, c in reversed(GROUND.triangles)))
    assert run(ground=reordered) == run()


def test_noncoplanar_design() -> None:
    """Respect a formation breakline without fitting a single plane to the mesh."""
    low, east, high, north = (0, 0, 9), (4, 0, 10), (4, 2, 13), (0, 2, 11)
    design = replace(DESIGN, triangles=((low, east, high), (low, high, north)))
    horizon = surface("competent-base", lambda _, y: 6 + y / 2)
    layers = (GeologicalLayer(horizon, ROCK, GroundClass.COMPETENT),)
    # Relative to ground, both triangles have corner differences -1, 0, +2.
    # The cut and fill subtriangles occupy 1/3 and 2/3 of each face respectively.
    gross = GrossMeasures(F(8), F(8, 9), F(32, 9))
    result = run(design=design, layers=layers, gross=gross)
    assert result.replacement_m3 == 0
    assert len(result.removals) == 1
    assert result.removals[0].bank_m3 == F(8, 9)


def test_positive_bearing_below_exact_contact() -> None:
    """A contact with a competent base requires deeper competent material."""
    design = surface("formation", lambda _, y: 9 + y / 2)
    base = surface("upper-rock-base", lambda _, y: 9 + y / 2)
    deeper = surface("lower-rock-base", lambda _, y: 7 + y / 2)
    layers = (GeologicalLayer(base, ROCK, GroundClass.COMPETENT), GeologicalLayer(deeper, CLAY, GroundClass.UNSUITABLE))
    gross = GrossMeasures(F(8), F(8), F(0))
    with pytest.raises(ValueError, match="bearing"):
        run(design=design, layers=layers, gross=gross)
    qualified = (
        *layers,
        GeologicalLayer(surface("deep-rock-base", lambda _, y: 5 + y / 2), ROCK, GroundClass.COMPETENT),
    )
    result = run(design=design, layers=qualified, gross=gross)
    assert [row.additional_m3 for row in result.removals] == [0, 16]
    assert result.replacement_m3 == 16


def test_point_only_loss_of_bearing() -> None:
    """A zero-depth boundary support cannot prove a bearing horizon."""
    base = surface("pinching-rock", lambda x, y: 8 + y / 2 + x / 4)
    layers = (GeologicalLayer(base, ROCK, GroundClass.COMPETENT),)
    with pytest.raises(ValueError, match="bearing"):
        run(layers=layers)


def test_surfaces_fail_closed() -> None:
    """Reject gaps, intersections, malformed faces and conflicting seam heights."""
    first, second = GROUND.triangles
    a, b, c = second
    for triangles, reason in (
        ((first,), "coverage"),
        ((first, first, second), "Overlapping"),
        ((first, (a, a, c)), "Degenerate"),
        ((first, ((a[0], a[1], a[2] + 1), b, c)), "seam"),
        ((first, ((a[0], a[1], float("nan")), b, c)), "finite"),
    ):
        with pytest.raises(ValueError, match=reason):
            run(ground=replace(GROUND, triangles=triangles))
    crossed = replace(LAYERS[0], base=surface("crossed", lambda x, y: 11 - x + y / 2))
    with pytest.raises(ValueError, match="Crossed"):
        run(layers=(crossed, *LAYERS[1:]))
    with pytest.raises(ValueError, match="coverage"):
        run(layers=(*LAYERS[:2], replace(LAYERS[2], base=replace(LAYERS[2].base, triangles=(first,)))))


def test_provenance_and_gross_control() -> None:
    """Matching totals cannot override provenance or a mismatched control."""
    with pytest.raises(ValueError, match="gross controls"):
        run(gross=replace(GROSS, cut_m3=F(5)))
    for frame in (
        replace(FRAME, vertical_datum="different datum"),
        replace(FRAME, horizontal_unit="ft"),
        replace(FRAME, distance_basis=DistanceBasis.GRID),
    ):
        with pytest.raises(ValueError, match="frame"):
            run(ground=replace(GROUND, frame=frame))
    with pytest.raises(ValueError, match="surface revisions"):
        run(ground=replace(GROUND, ref=DESIGN.ref))
    foreign = replace(LAYERS[0], material=MaterialRef(RevisionRef("foreign", "soil", "v1"), "soil"))
    with pytest.raises(ValueError, match="material revisions"):
        run(layers=(foreign, *LAYERS[1:]))
