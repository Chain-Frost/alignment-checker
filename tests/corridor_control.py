"""Portable screening through an editable tangent and a defined earthworks strip."""

from datetime import UTC, datetime

from alignment_checker.contracts import RevisionRef
from alignment_checker.corridor import SectionInput
from alignment_checker.formation import (
    AssetKind,
    ComponentOperator,
    ComponentPlacement,
    ComponentSpec,
    HeightBand,
    HeightCondition,
    SectionPoint,
    SectionRequest,
    Side,
    StationSpan,
    TemplateRevision,
    TreatmentRule,
)
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.interchange import EditableAlignment, ExchangeTolerance
from alignment_checker.interchange_landxml import read_landxml, write_landxml
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import (
    HeightProbe,
    LayerBinding,
    QuantityScope,
    SectionModel,
    SideLeg,
    SideTreatment,
    TerrainProfile,
)
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import GradeLine, VerticalProfile


def ref(name: str) -> RevisionRef:
    """Build a project-local synthetic revision."""
    return RevisionRef("synthetic", name, "1")


ROAD = ref("road")
FRAME = SpatialContext(ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
LEVEL = ref("subgrade")
DEM = ref("ground")
STAGE = ref("build")
ASSET = AssetKind.ROAD


def round_trip() -> EditableAlignment:
    """Construct the fixed tangent through the LandXML adapter."""
    domain = AlignmentDomain(ROAD, FRAME.ref, 100)
    project = ProjectSnapshot(ref("project"), (FRAME,), (domain,))
    plan = HorizontalAlignment(domain, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 100, 0, 0, 0),), 0, 0)
    profile = VerticalProfile(
        ROAD,
        FRAME.ref,
        100,
        FRAME.vertical_datum,
        LEVEL,
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("level", 0, 100, 11, 0),),
    )
    stations = StationMap(ROAD, FRAME.ref, (StationBranch("back", 0, 50, 0), StationBranch("ahead", 50, 100, 40)))
    source = EditableAlignment(AlignmentGeometry(project, plan, profile), stations)
    artifact = write_landxml(
        source, timestamp=datetime(2027, 1, 1, tzinfo=UTC), tolerance=ExchangeTolerance(1e-9, 1e-12, 1e-12)
    )
    return read_landxml(artifact.data, artifact.binding)


def model_for(level: RevisionRef = LEVEL) -> SectionModel:
    """Bind synthetic formation rules to the selected profile revision."""
    placements = tuple(
        ComponentPlacement(op.value, ComponentSpec(ref(op.value), ref("schema"), op, (), (), ()), ())
        for op in (ComponentOperator.PLATFORM, ComponentOperator.BATTER, ComponentOperator.LAYER)
    )
    template = TemplateRevision(ref("template"), ref("criteria"), (ASSET,), placements)
    probe = HeightProbe(ref("probe"), level, 0, 0)
    treatment = SideTreatment(ref("embankment"), "platform", 2, (SideLeg("batter", 4, -2, True),))
    rules = tuple(
        TreatmentRule(
            ref(side.value),
            template.criteria,
            "batter",
            side,
            ASSET,
            STAGE,
            StationSpan(0, 100, True),
            probe.ref,
            level,
            HeightCondition.FILL,
            HeightBand(0, None),
            None,
            1,
            treatment.ref,
        )
        for side in Side
    )
    layer = LayerBinding("layer", QuantityScope(ref("base"), ref("placed")), 0.25)
    return SectionModel(
        template,
        ref("rules"),
        STAGE,
        ref("case"),
        ref("policy"),
        ref("method"),
        ref("tolerance"),
        (treatment,),
        (probe,),
        rules,
        (layer,),
        QuantityScope(ref("cut"), ref("bank")),
        QuantityScope(ref("fill"), ref("compacted")),
        (),
        None,
        None,
    )


def section_at(record: EditableAlignment, s: float, side: Approach) -> SectionInput:
    """Sample the chosen profile against the horizontal ground control."""
    level = record.geometry.profile.level_model
    model = model_for(level)
    loc = record.stations.location(s)
    query = SampleQuery(loc, level, ReferenceKind.SUBGRADE, "axis", FRAME.vertical_datum, side)
    sample = record.geometry.sample(query)
    terrain = TerrainProfile(DEM, sample, FRAME, ((SectionPoint(-8, 10), SectionPoint(8, 10)),))
    req = SectionRequest(
        loc,
        ASSET,
        level,
        SectionPoint(0, sample.elevation_m),
        0,
        DEM,
        ref("zones"),
        model.template.ref,
        model.rule_set,
        STAGE,
        model.operating_case,
        model.assessment_policy,
    )
    return SectionInput(req, terrain, ref(f"trace-{s}"))
