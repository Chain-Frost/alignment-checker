"""Bind reviewed hydrological peak evidence to a fixed culvert screening case."""

import json
import re
from dataclasses import dataclass
from enum import StrEnum, auto
from fractions import Fraction
from hashlib import sha256
from typing import TYPE_CHECKING, cast

from shapely import Point

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Criterion
from alignment_checker.formation import Coverage
from alignment_checker.waterways import (
    ContactType,
    ContributingArea,
    CrossingInventory,
    CrossingKey,
    CrossingOccurrence,
)

if TYPE_CHECKING:
    from alignment_checker.culvert_screen import DesignFlow

_MAX_JSON_BYTES = 1_048_576
_MAX_TEXT = 128
type _Record = dict[str, object]


def _check_refs(project: str, *refs: RevisionRef) -> None:
    if any(type(ref) is not RevisionRef or ref.project_id != project for ref in refs):
        raise ValueError("Expected same-project revision references")


def _check_digest(digest: str) -> None:
    if type(digest) is not str or re.fullmatch("[0-9a-f]{64}", digest) is None:
        raise ValueError("Expected a lowercase SHA-256 digest")


def _positive(value: object, name: str) -> float:
    number = finite_number(value, name)
    if number <= 0:
        raise ValueError(f"{name} must be positive")
    return number


@dataclass(frozen=True, slots=True)
class FlowScope:
    """Versioned location, design event and case on one frame and stage."""

    crossing: CrossingKey
    case: RevisionRef
    event: RevisionRef
    stage: RevisionRef
    scenario: RevisionRef
    frame: RevisionRef

    def __post_init__(self) -> None:
        """Validate the occurrence and same-project binding."""
        key = self.crossing
        if type(key) is not CrossingKey or type(key.ordinal) is not int or key.ordinal < 0:
            raise ValueError("Expected a crossing occurrence with a nonnegative integer ordinal")
        if type(key.graph) is not RevisionRef:
            raise ValueError("Expected a pinned crossing graph")
        _check_refs(
            key.graph.project_id, key.alignment, key.reach, self.case, self.event, self.stage, self.scenario, self.frame
        )


@dataclass(frozen=True, slots=True)
class ModelRun:
    """Expected run manifest, model release/configuration and model input digest."""

    scope: FlowScope
    request: RevisionRef
    model: RevisionRef
    run: RevisionRef
    inputs_sha256: str

    def __post_init__(self) -> None:
        """Validate versioned model lineage and input digest syntax."""
        if type(self.scope) is not FlowScope:
            raise ValueError("Expected a model run scope")
        _check_refs(self.scope.crossing.graph.project_id, self.request, self.model, self.run)
        _check_digest(self.inputs_sha256)


class ModelState(StrEnum):
    """Execution state declared by the model exporter."""

    COMPLETED = auto()
    FAILED = auto()
    CANCELLED = auto()
    UNSUPPORTED = auto()


class ModelQA(StrEnum):
    """Exporter QA status independent of project review."""

    PASSED = auto()
    FAILED = auto()
    UNKNOWN = auto()


@dataclass(frozen=True, slots=True)
class ModelPeak:
    """Imported forward peak in m³/s, with exporter claims and raw payload digest."""

    run: ModelRun
    result: RevisionRef
    state: ModelState
    qa: ModelQA
    coverage: Coverage
    discharge_m3_s: float
    payload_sha256: str


@dataclass(frozen=True, slots=True)
class ModelReview:
    """Trusted independent project acceptance of an exact portable model export."""

    approval: RevisionRef
    payload_sha256: str

    def __post_init__(self) -> None:
        """Require a revisioned approval and a valid digest."""
        if type(self.approval) is not RevisionRef:
            raise ValueError("Expected a revisioned model approval")
        _check_digest(self.payload_sha256)


@dataclass(frozen=True, slots=True)
class Tailwater:
    """Separate downstream water elevation in metres on the culvert invert datum."""

    scope: FlowScope
    source: RevisionRef
    datum: str
    elevation_m: float

    def __post_init__(self) -> None:
        """Validate the independent downstream source."""
        if type(self.scope) is not FlowScope:
            raise ValueError("Expected a downstream case scope")
        _check_refs(self.scope.crossing.graph.project_id, self.source)
        validate_identifier(self.datum)
        finite_number(self.elevation_m, "tailwater elevation")


def _unique(pairs: list[tuple[str, object]]) -> _Record:
    result: _Record = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Repeated JSON field: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> object:
    raise ValueError(f"Invalid JSON constant: {value}")


def _fields(value: object, names: str) -> _Record:
    if type(value) is not dict or set(cast(_Record, value)) != set(names.split()):
        raise ValueError(f"Expected fields: {names}")
    return cast(_Record, value)


def _short_text(value: object) -> str:
    if type(value) is not str or len(value) > _MAX_TEXT:
        raise ValueError("Expected bounded JSON text")
    validate_identifier(value)
    value.encode("utf-8")
    return value


def import_model_peak(payload: bytes) -> ModelPeak:
    """Decode one bounded, version 1 UTF-8 JSON forward peak in m³/s.

    The portable format is documented in ``docs/DESIGN_FLOWS.md``. Decoding
    retains incomplete or unreviewed exporter claims for inspection. It raises
    ValueError for invalid schema or values and performs no file I/O.
    """
    if type(payload) is not bytes or not 1 <= len(payload) <= _MAX_JSON_BYTES:
        raise ValueError("Expected a bounded model result payload")
    try:
        raw: object = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant)
    except RecursionError as exc:
        raise ValueError("Excessively nested model result") from exc
    data = _fields(
        raw,
        "schema_version project crossing case event stage scenario frame request model run inputs_sha256 "
        "result state qa coverage variable aggregation direction unit discharge_m3_s",
    )
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ValueError("Unsupported model result schema version")
    if (data["variable"], data["aggregation"], data["direction"], data["unit"]) != (
        "discharge",
        "event_peak",
        "downstream",
        "m3/s",
    ):
        raise ValueError("Expected downstream event peak discharge in m3/s")
    project = _short_text(data["project"])

    def ref(value: object) -> RevisionRef:
        parts = _fields(value, "entity revision")
        return RevisionRef(project, _short_text(parts["entity"]), _short_text(parts["revision"]))

    crossing = _fields(data["crossing"], "graph alignment reach ordinal")
    ordinal = crossing["ordinal"]
    if type(ordinal) is not int:
        raise ValueError("Expected an integer crossing ordinal")
    key = CrossingKey(ref(crossing["graph"]), ref(crossing["alignment"]), ref(crossing["reach"]), ordinal)
    scope = FlowScope(
        key, ref(data["case"]), ref(data["event"]), ref(data["stage"]), ref(data["scenario"]), ref(data["frame"])
    )
    run = ModelRun(
        scope, ref(data["request"]), ref(data["model"]), ref(data["run"]), _short_text(data["inputs_sha256"])
    )
    state = ModelState(_short_text(data["state"]))
    qa = ModelQA(_short_text(data["qa"]))
    value = data["discharge_m3_s"]
    if type(value) not in (int, float):
        raise ValueError("Expected a JSON discharge number")
    discharge = _positive(value, "discharge")
    return ModelPeak(
        run,
        ref(data["result"]),
        state,
        qa,
        Coverage(_short_text(data["coverage"])),
        discharge,
        sha256(payload).hexdigest(),
    )


def _screening_flow(
    scope: FlowScope, source: RevisionRef, discharge: float, tailwater: Tailwater, requirements: tuple[Criterion, ...]
) -> DesignFlow:
    if type(tailwater) is not Tailwater or tailwater.scope != scope:
        raise ValueError("Tailwater does not match the flow case")
    if type(requirements) is not tuple or any(type(rule) is not Criterion for rule in requirements):
        raise ValueError("Expected an immutable tuple of criteria")
    _check_refs(scope.crossing.graph.project_id, *(rule.ref for rule in requirements))
    from alignment_checker.culvert_screen import DesignFlow

    return DesignFlow(
        scope.crossing,
        scope.case,
        scope.event,
        source,
        discharge,
        tailwater.source,
        tailwater.elevation_m,
        tailwater.datum,
        requirements,
    )


def model_design_flow(
    payload: bytes,
    expected_run: ModelRun,
    review: ModelReview,
    tailwater: Tailwater,
    requirements: tuple[Criterion, ...],
) -> DesignFlow:
    """Bind a reviewed, complete model event peak to the existing screen input.

    The expected run and review must come from trusted project records, and
    the review digest must match the exact bytes. Supply downstream evidence
    and resolved freeboard criteria separately. Mismatches raise ValueError.
    """
    peak = import_model_peak(payload)
    if type(expected_run) is not ModelRun or peak.run != expected_run:
        raise ValueError("Model result does not match the expected run")
    if type(review) is not ModelReview or review.payload_sha256 != peak.payload_sha256:
        raise ValueError("Model result lacks a review of the exact payload")
    _check_refs(peak.run.scope.crossing.graph.project_id, review.approval)
    if (
        peak.state is not ModelState.COMPLETED
        or peak.qa is not ModelQA.PASSED
        or peak.coverage is not Coverage.COMPLETE
    ):
        raise ValueError("Model result requires completion, passed QA and complete coverage")
    return _screening_flow(peak.run.scope, peak.result, peak.discharge_m3_s, tailwater, requirements)


@dataclass(frozen=True, slots=True)
class RationalInputs:
    """Event-specific evidence for C, uniform intensity and travel time to outlet.

    Rainfall intensity is in mm/h. Duration and time of concentration are in s.
    The coefficient is dimensionless. Duration must equal time of concentration.
    """

    scope: FlowScope
    runoff_source: RevisionRef
    rainfall_source: RevisionRef
    concentration_source: RevisionRef
    coefficient: float
    intensity_mm_h: float
    duration_s: float
    concentration_s: float

    def __post_init__(self) -> None:
        """Reject missing provenance, invalid inputs and mismatched storm duration."""
        if type(self.scope) is not FlowScope:
            raise ValueError("Expected an event input scope")
        _check_refs(
            self.scope.crossing.graph.project_id, self.runoff_source, self.rainfall_source, self.concentration_source
        )
        if _positive(self.coefficient, "runoff coefficient") > 1:
            raise ValueError("Runoff coefficient must be at most one")
        _positive(self.intensity_mm_h, "rainfall intensity")
        if _positive(self.duration_s, "rainfall duration") != _positive(self.concentration_s, "time of concentration"):
            raise ValueError("Rainfall duration must equal the time of concentration")


@dataclass(frozen=True, slots=True)
class RationalApproval:
    """Scoped project decision approving a rational peak for specific inputs.

    The method revision identifies the adopted edition and clause. Applicability
    identifies the review of physical assumptions for this occurrence and event.
    The engineer supplies the inclusive area range in m². The source revision
    identifies this calculation and its complete evidence record.
    """

    source: RevisionRef
    method: RevisionRef
    applicability: RevisionRef
    approval: RevisionRef
    occurrence: CrossingOccurrence
    inputs: RationalInputs
    min_area_m2: float
    max_area_m2: float


def estimate_rational_peak(evidence: RationalApproval, *, inventory: CrossingInventory) -> float:
    """Calculate Q = C i A / 3,600,000 in m³/s for approved complete evidence.

    Raise ValueError when evidence is missing, out of scope or unsupported.
    The approved area range is inclusive and the physical applicability
    decision belongs to the project engineer. Supply the trusted, current
    network inventory independently of the approval record.
    """
    if type(evidence) is not RationalApproval or type(evidence.inputs) is not RationalInputs:
        raise ValueError("Expected an approved rational method evidence record")
    inputs = evidence.inputs
    scope = inputs.scope
    _check_refs(
        scope.crossing.graph.project_id, evidence.source, evidence.method, evidence.applicability, evidence.approval
    )
    occurrence = evidence.occurrence
    if (
        type(inventory) is not CrossingInventory
        or inventory.alignment != scope.crossing.alignment
        or inventory.basis.ref != scope.crossing.graph
        or inventory.basis.stage != scope.stage
        or inventory.basis.scenario != scope.scenario
        or inventory.basis.stream_coverage.frame.ref != scope.frame
    ):
        raise ValueError("Trusted crossing inventory does not match the case scope")
    matches = tuple(row for row in inventory.occurrences if row.key == scope.crossing)
    if len(matches) != 1 or matches[0] != occurrence:
        raise ValueError("Approved occurrence does not match the trusted crossing inventory")
    if (
        type(occurrence) is not CrossingOccurrence
        or occurrence.key != scope.crossing
        or occurrence.contact is not ContactType.TRANSVERSE
        or occurrence.exact_stream_point is not True
        or occurrence.start != occurrence.end
        or occurrence.start_xy_m != occurrence.end_xy_m
        or occurrence.start.alignment != scope.crossing.alignment
        or occurrence.start.spatial_context != scope.frame
    ):
        raise ValueError("Expected the exact transverse crossing occurrence of this case")
    area = occurrence.contributing_area
    if (
        type(area) is not ContributingArea
        or area.basis.ref != scope.crossing.graph
        or area.basis.stage != scope.stage
        or area.basis.scenario != scope.scenario
        or area.basis.stream_coverage.frame.ref != scope.frame
        or area.coverage is not Coverage.COMPLETE
        or area.position_resolved is not True
        or area.frontier_ids != ()
        or area.known_area_m2 is None
    ):
        raise ValueError("Expected complete, resolved upstream area on the case graph, stage and frame")
    east_m, north_m = occurrence.start_xy_m
    if not area.basis.stream_coverage.geometry.covers(
        Point(finite_number(east_m, "crossing easting"), finite_number(north_m, "crossing northing"))
    ):
        raise ValueError("Crossing lies outside the registered stream coverage")
    total = _positive(area.known_area_m2, "upstream area")
    minimum = finite_number(evidence.min_area_m2, "minimum area")
    maximum = finite_number(evidence.max_area_m2, "maximum area")
    if not 0 <= minimum <= total <= maximum:
        raise ValueError("Upstream area is outside the approved applicability range")
    # Round once to binary64 so intermediate underflow or overflow does not affect Q.
    discharge = Fraction(inputs.coefficient) * Fraction(inputs.intensity_mm_h) * Fraction(total) / 3_600_000
    try:
        return _positive(float(discharge), "estimated discharge")
    except OverflowError as exc:
        raise ValueError("Estimated discharge exceeds the finite float range") from exc


def catchment_design_flow(
    evidence: RationalApproval,
    tailwater: Tailwater,
    requirements: tuple[Criterion, ...],
    *,
    inventory: CrossingInventory,
) -> DesignFlow:
    """Bind a separately approved rational estimate and downstream case for screening."""
    discharge = estimate_rational_peak(evidence, inventory=inventory)
    return _screening_flow(evidence.inputs.scope, evidence.source, discharge, tailwater, requirements)
