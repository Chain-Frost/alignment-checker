"""Synthetic 60 km earthworks screening with a local survey and profile revision."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from alignment_checker.contracts import RevisionRef
from alignment_checker.formation import (
    AssetKind,
    ComponentOperator,
    ComponentPlacement,
    ComponentSpec,
    HeightBand,
    HeightCondition,
    Side,
    StationSpan,
    TemplateRevision,
    TreatmentRule,
)
from alignment_checker.incremental import Consumer, recalculate
from alignment_checker.review import Patch, Terrain, Window
from alignment_checker.review_demo import FRAME, road
from alignment_checker.sections import HeightProbe, LayerBinding, QuantityScope, SectionModel, SideLeg, SideTreatment
from alignment_checker.terrain import RasterGrid, RasterSource, RasterSurface, RasterTile
from alignment_checker.terrain_formation import FormationPlan, resolve_reaches
from alignment_checker.workspace import ProjectWorkspace, Stage

_LENGTH = 60_000
_START = 24_000
_CENTRE = 25_500
_END = 27_000
_STEP = 250


def _ref(entity: str, revision: str = "1") -> RevisionRef:
    return RevisionRef(FRAME.ref.project_id, f"workspace-demo/{entity}", revision)


def _surface(*, detailed: bool = False, gap: bool = False) -> RasterSurface:
    step = 10 if detailed else 100
    start, end = (_START, _END) if detailed else (0, _LENGTH)
    station = np.arange(start, end + step, step)
    rows = 1 + 200 // step
    level = np.full(station.shape, 100.0)
    if detailed:
        level += 1 - np.abs(station - _CENTRE) / (_CENTRE - _START)
    values = np.broadcast_to(level, (rows, len(station)))
    valid = np.ones(values.shape, dtype=np.bool_)
    if gap:
        valid[rows // 2, (_CENTRE - start) // step] = False
    key = "survey" if detailed else "regional"
    revision = "gap" if gap else "1"
    source = RasterSource(_ref(key, revision), "ground", "existing", "initial", "synthetic", "control")
    grid = RasterGrid(rows, len(station), (start, -100), (step, 0), (0, step))
    return RasterSurface(source, FRAME, grid, (RasterTile(_ref(f"{key}-tile", revision), 0, 0, values, valid),))


def _formation(level: RevisionRef) -> FormationPlan:
    components = tuple(
        ComponentPlacement(op.value, ComponentSpec(_ref(op.value), _ref("component-schema"), op, (), (), ()), ())
        for op in (ComponentOperator.PLATFORM, ComponentOperator.BATTER, ComponentOperator.LAYER)
    )
    template = TemplateRevision(_ref("template"), _ref("criteria"), (AssetKind.ROAD,), components)
    stage = _ref("build")
    probe = HeightProbe(_ref("axis-probe"), level, 0, 0)
    treatments: list[SideTreatment] = []
    rules: list[TreatmentRule] = []
    for side, width, fill_run, cut_run in ((Side.LEFT, 3, 24, 18), (Side.RIGHT, 4, 36, 24)):
        for condition, run, rise in (
            (HeightCondition.FILL, fill_run, -12),
            (HeightCondition.CUT, cut_run, 12),
            (HeightCondition.LEVEL, fill_run, -12),
        ):
            name = f"{side.value}-{condition.value}"
            treatment = SideTreatment(
                _ref(f"{name}-treatment"), "platform", width, (SideLeg("batter", run, rise, True),)
            )
            treatments.append(treatment)
            rules.append(
                TreatmentRule(
                    _ref(f"{name}-rule"),
                    template.criteria,
                    "batter",
                    side,
                    AssetKind.ROAD,
                    stage,
                    StationSpan(0, _LENGTH, True),
                    probe.ref,
                    level,
                    condition,
                    None if condition is HeightCondition.LEVEL else HeightBand(0, None),
                    None,
                    1,
                    treatment.ref,
                )
            )
    model = SectionModel(
        template,
        _ref("rules"),
        stage,
        _ref("case"),
        _ref("policy"),
        _ref("method"),
        _ref("tolerance"),
        tuple(treatments),
        (probe,),
        tuple(rules),
        (LayerBinding("layer", QuantityScope(_ref("base"), _ref("placed")), 0.25),),
        QuantityScope(_ref("cut"), _ref("bank")),
        QuantityScope(_ref("fill"), _ref("compacted")),
        (),
        None,
        None,
    )
    return FormationPlan(
        model=model,
        asset=AssetKind.ROAD,
        zone_context=_ref("zones"),
        owner_namespace=_ref("reach"),
        sampling_method=_ref("raster-transect"),
        start_m=0,
        end_m=_LENGTH,
        sample_stations_m=tuple(range(0, _LENGTH + 1, _STEP)),
        offsets_m=tuple(range(-40, 41, 10)),
        crossfall=0,
        max_candidates=3,
        area_tolerance_m2=1e-9,
        split_stations_m=(
            *range(1_000, _START, 1_000),
            *range(_START, _END, 750),
            *range(_END, _LENGTH, 1_000),
        ),
    )


@dataclass(frozen=True, slots=True)
class WorkspaceDemo:
    """Retain the accepted stages and an unresolved survey preview."""

    baseline: Stage
    survey: Stage
    design: Stage
    missing: Stage


def _verify_full_assessment(stage: Stage) -> None:
    full = recalculate(
        stage.geometry,
        resolve_reaches(stage.geometry, stage.terrain, stage.plan),
        start_m=stage.plan.start_m,
        end_m=stage.plan.end_m,
    )
    if full.assessments != stage.result.assessments or full.volumes != stage.result.volumes:
        raise RuntimeError(f"Full earthworks reassessment differs at {stage.revision}")


def demo(path: Path) -> WorkspaceDemo:
    """Run the synthetic sequence in a fresh local SQLite workspace.

    The 60 km tangent begins on a flat 100 m regional grid with 100 m
    spacing. A 10 m grid from 24 to 27 km adds a triangular rise reaching
    1 m at 25.5 km. Adopt that survey with the design held at 105 m,
    then lower the profile by up to 3 m on the same terrain. A separate
    preview uses a masked centre cell of the refined grid.

    Formation uses 3 m and 4 m platform half-widths and 2:1 and 3:1
    horizontal-to-vertical fill batters, with explicit bounded cut and
    level treatments. Screening quantities use 250 m station spacing
    and a separate 0.25 m layer. Compare all revised and unresolved
    reach assessments and totals exactly against independent full runs.
    """
    parent = road()
    plan = _formation(parent.profile.level_model)
    regional = Terrain(_surface())
    surveyed = regional.refine(Patch(_START, _END, _surface(detailed=True)))
    missing = regional.refine(Patch(_START, _END, _surface(detailed=True, gap=True)))
    window = Window(_START, _END, context_m=500)
    workspace = ProjectWorkspace(path)
    baseline = workspace.initialise(
        "regional",
        parent,
        regional,
        plan,
        author="Designer",
        reason="Screen the fixed road on regional terrain",
        consumers=(Consumer("crossings"), Consumer("mass haul"), Consumer("ranking", ("crossings", "mass haul"))),
    )
    survey = workspace.update(
        "survey",
        base_revision=baseline.revision,
        window=window,
        terrain=surveyed,
        author="Survey lead",
        reason="Refine ground over the 3 km survey strip",
    )
    design = workspace.update(
        "grade",
        base_revision=survey.revision,
        window=Window(_START, _END, context_m=500, editable=((_START, _END),)),
        geometry=road(lowered=True),
        author="Designer",
        reason="Lower the grade while retaining both tie-ins",
    )
    preview = workspace.preview(base_revision=design.revision, window=window, terrain=missing)
    for stage in (survey, design, preview):
        _verify_full_assessment(stage)
    return WorkspaceDemo(baseline, survey, design, preview)
