"""Generate a synthetic LandXML control and companion for manual inspection."""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from alignment_checker.interchange import EditableAlignment, ExchangeTolerance
from alignment_checker.interchange_landxml import LandXMLArtifact, write_landxml

from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import GradeLine, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("synthetic", name, "1")


ROAD = _ref("road")
FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
LEVEL = _ref("subgrade")


def control() -> LandXMLArtifact:
    """Create the level 100 m tangent with one back station equation."""
    domain = AlignmentDomain(ROAD, FRAME.ref, 100)
    project = ProjectSnapshot(_ref("project"), (FRAME,), (domain,))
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
    return write_landxml(
        source, timestamp=datetime(2027, 1, 1, tzinfo=UTC), tolerance=ExchangeTolerance(1e-9, 1e-12, 1e-12)
    )


if __name__ == "__main__":
    artifact = control()
    directory = Path("native-control")
    directory.mkdir(exist_ok=False)
    (directory / "road.xml").write_bytes(artifact.data)
    metadata = {
        "evidence": asdict(artifact.binding.evidence),
        "frame": asdict(FRAME),
        "alignment": asdict(ROAD),
        "level_model": asdict(LEVEL),
        "kind": artifact.binding.kind,
        "component": artifact.binding.component_id,
        "profile_elements": artifact.binding.profile_element_ids,
        "branches": artifact.binding.branch_ids,
        "snapshot": asdict(artifact.binding.project.ref),
        "mapping_tolerances": asdict(artifact.binding.tolerance),
        "grade_breaks_m": artifact.binding.grade_breaks_m,
    }
    (directory / "control.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(artifact.binding.evidence.sha256)
