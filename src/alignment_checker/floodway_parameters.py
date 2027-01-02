"""Read floodway options and compare reviewed model results with event limits."""

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from alignment_checker import _toml
from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, DesignBasis, Observation, Report, Scope, Severity, Source
from alignment_checker.provider import AlignmentGeometry

_UNITS = {
    "depth_m": "m",
    "velocity_m_s": "m/s",
    "depth_velocity_m2_s": "m2/s",
    "overtopping_hours": "h",
    "afflux_m": "m",
}


@dataclass(frozen=True, slots=True)
class FloodwayEvent:
    """One pinned hydraulic load case with independently specified maxima."""

    ref: RevisionRef
    flow_m3_s: float
    tailwater_rl_m: float
    maxima: tuple[tuple[str, float], ...]

    def __post_init__(self) -> None:
        """Reject ambiguous units, repeated thresholds and missing depth policy."""
        if type(self.ref) is not RevisionRef or type(self.maxima) is not tuple:
            raise TypeError("Expected an immutable floodway event")
        if finite_number(self.flow_m3_s, "flow_m3_s") < 0:
            raise ValueError("Negative event flow")
        finite_number(self.tailwater_rl_m, "tailwater_rl_m")
        seen: set[str] = set()
        for pair in self.maxima:
            if type(pair) is not tuple or len(pair) != 2:
                raise ValueError("Expected named maxima")
            name, value = pair
            if name not in _UNITS or name in seen or finite_number(value, name) < 0:
                raise ValueError(f"Invalid floodway maximum: {name}")
            seen.add(name)
        if "depth_m" not in seen:
            raise ValueError("Require an explicit depth maximum")


@dataclass(frozen=True, slots=True)
class FloodwayParameters:
    """Proposed protected road extent, crest and apron dimensions in metres."""

    ref: RevisionRef
    alignment: RevisionRef
    datum: str
    start_m: float
    end_m: float
    crest_rl_m: float
    crest_width_m: float
    upstream_apron_m: float
    downstream_apron_m: float
    surface: str
    roughness: float
    source: Source
    events: tuple[FloodwayEvent, ...]

    def __post_init__(self) -> None:
        """Require approved provenance and project-local unique load cases."""
        if type(self.source) is not Source or self.source.approval is None:
            raise ValueError("Require approved floodway source")
        if type(self.events) is not tuple or not self.events or any(type(e) is not FloodwayEvent for e in self.events):
            raise ValueError("Require an immutable event inventory")
        refs = (self.ref, self.alignment, *(e.ref for e in self.events))
        if any(type(r) is not RevisionRef or r.project_id != self.ref.project_id for r in refs) or len(
            {r.entity_id for r in refs}
        ) != len(refs):
            raise ValueError("Duplicate or foreign floodway identity")
        for name in (self.surface, self.datum):
            validate_identifier(name)
        finite_number(self.crest_rl_m, "crest_rl_m")
        if not 0 <= finite_number(self.start_m, "start_m") < finite_number(self.end_m, "end_m"):
            raise ValueError("Invalid floodway station interval")
        if finite_number(self.crest_width_m, "crest_width_m") <= 0 or finite_number(self.roughness, "roughness") <= 0:
            raise ValueError("Require positive crest width and roughness")
        if (
            min(
                finite_number(self.upstream_apron_m, "upstream_apron_m"),
                finite_number(self.downstream_apron_m, "downstream_apron_m"),
            )
            < 0
        ):
            raise ValueError("Negative apron length")


def loads_floodway_parameters(text: str) -> FloodwayParameters:
    """Parse a complete schema 1 floodway TOML document."""
    root = _toml.table(
        tomllib.loads(text),
        "floodway",
        "schema project id revision alignment_id alignment_revision datum start_m end_m crest_rl_m crest_width_m upstream_apron_m downstream_apron_m surface roughness source events",
    )
    if _toml.field(root, "floodway", "schema", int) != 1:
        raise ValueError("Unsupported floodway schema")
    project = _toml.string(root, "floodway", "project")
    events: list[FloodwayEvent] = []
    for index, raw in enumerate(_toml.items(root, "events")):
        path = f"events[{index}]"
        event = _toml.table(
            raw, path, "id revision flow_m3_s tailwater_rl_m max_depth_m", " ".join("max_" + key for key in _UNITS)
        )
        maxima = tuple((key, _toml.number(event, path, "max_" + key)) for key in _UNITS if "max_" + key in event)
        events.append(
            FloodwayEvent(
                _toml.ref(project, event, path),
                _toml.number(event, path, "flow_m3_s"),
                _toml.number(event, path, "tailwater_rl_m"),
                maxima,
            )
        )
    return FloodwayParameters(
        _toml.ref(project, root, "floodway"),
        _toml.ref(project, root, "floodway", "alignment_"),
        _toml.string(root, "floodway", "datum"),
        _toml.number(root, "floodway", "start_m"),
        _toml.number(root, "floodway", "end_m"),
        _toml.number(root, "floodway", "crest_rl_m"),
        _toml.number(root, "floodway", "crest_width_m"),
        _toml.number(root, "floodway", "upstream_apron_m"),
        _toml.number(root, "floodway", "downstream_apron_m"),
        _toml.string(root, "floodway", "surface"),
        _toml.number(root, "floodway", "roughness"),
        _toml.source(root["source"], "source"),
        tuple(events),
    )


def load_floodway_parameters(path: Path) -> FloodwayParameters:
    """Read one floodway option from a UTF-8 TOML file."""
    return loads_floodway_parameters(path.read_text(encoding="utf-8"))


@dataclass(frozen=True, slots=True)
class FloodwayDesign:
    """Inputs covered by an external hydraulic model and its independent review."""

    option: FloodwayParameters
    geometry: AlignmentGeometry
    formation: RevisionRef
    terrain: RevisionRef
    scenario: RevisionRef
    stage: str
    model: RevisionRef

    def __post_init__(self) -> None:
        """Require one project and an explicit stage."""
        validate_identifier(self.stage)
        if type(self.geometry) is not AlignmentGeometry:
            raise TypeError("Require the modelled geometry")
        if type(self.option) is not FloodwayParameters or any(
            type(r) is not RevisionRef or r.project_id != self.option.ref.project_id
            for r in (self.geometry.profile.level_model, self.formation, self.terrain, self.scenario, self.model)
        ):
            raise ValueError("Invalid floodway design scope")


@dataclass(frozen=True, slots=True)
class FloodwayResult:
    """External event maxima across the protected extent and complete event."""

    design: FloodwayDesign
    event: RevisionRef
    result: RevisionRef
    depth_m: float
    velocity_m_s: float | None = None
    depth_velocity_m2_s: float | None = None
    overtopping_hours: float | None = None
    afflux_m: float | None = None

    def __post_init__(self) -> None:
        """Require event identity, finite values and physical signs."""
        if (
            type(self.design) is not FloodwayDesign
            or type(self.event) is not RevisionRef
            or self.event not in {e.ref for e in self.design.option.events}
        ):
            raise ValueError("Unknown floodway event")
        if type(self.result) is not RevisionRef or self.result.project_id != self.event.project_id:
            raise ValueError("Foreign floodway result")
        for name in _UNITS:
            value = getattr(self, name)
            if value is None and name != "depth_m":
                continue
            if finite_number(value, name) < 0 and name != "afflux_m":
                raise ValueError(f"Negative {name}")


@dataclass(frozen=True, slots=True)
class FloodwayReview:
    """Independent approval of an exact, complete external model result."""

    ref: RevisionRef
    approved: FloodwayResult

    def __post_init__(self) -> None:
        """Reject misbound review references."""
        if (
            type(self.approved) is not FloodwayResult
            or type(self.ref) is not RevisionRef
            or self.ref.project_id != self.approved.result.project_id
        ):
            raise ValueError("Invalid floodway review")


@dataclass(frozen=True, slots=True)
class FloodwayAssessment:
    """Preserve effective measurements and the reviews used for each event."""

    design: FloodwayDesign
    reports: tuple[Report, ...]
    reviews: tuple[FloodwayReview, ...]

    @property
    def status(self) -> RuleStatus:
        """A known violation dominates missing or unreviewed data."""
        if any(item.effective.status is RuleStatus.FAIL for report in self.reports for item in report.results):
            return RuleStatus.FAIL
        if not self.reports or not all(r.eligible for r in self.reports):
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS


def assess_floodway(
    geometry: AlignmentGeometry,
    design: FloodwayDesign,
    as_of: date,
    *,
    results: tuple[FloodwayResult, ...],
    reviews: tuple[FloodwayReview, ...],
) -> FloodwayAssessment:
    """Screen each mandatory event using only current, independently reviewed outputs.

    The design review covers crest and formation compatibility, datum,
    hydraulic boundary conditions, QA and full event and spatial coverage.
    Missing or changed evidence cannot supply an observation.
    """
    option = design.option
    profile = geometry.profile
    if (
        geometry != design.geometry
        or profile.alignment != option.alignment
        or profile.vertical_datum != option.datum
        or option.end_m > profile.plan_length_m
    ):
        raise ValueError("Floodway design does not match the candidate profile, alignment, datum or extent")
    if (
        type(results) is not tuple
        or type(reviews) is not tuple
        or any(type(r) is not FloodwayResult for r in results)
        or any(type(v) is not FloodwayReview for v in reviews)
    ):
        raise TypeError("Require immutable floodway results and reviews")
    current = {r.event: r for r in results}
    if (
        len(current) != len(results)
        or len({r.result for r in results}) != len(results)
        or any(r.design != design for r in results)
    ):
        raise ValueError("Duplicate or stale floodway evidence")
    approved = {review.approved: review for review in reviews}
    if len(approved) != len(reviews) or len({review.ref for review in reviews}) != len(reviews):
        raise ValueError("Duplicate floodway review")
    reports: list[Report] = []
    used: list[FloodwayReview] = []
    for event in option.events:
        scope = Scope(option.ref, design.scenario, design.stage, event.ref.entity_id, "floodway")
        rules = tuple(
            Criterion(
                RevisionRef(
                    option.ref.project_id,
                    f"{option.ref.entity_id}/{event.ref.entity_id}/{name}",
                    option.ref.revision_id,
                ),
                option.source,
                "floodway",
                name,
                _UNITS[name],
                Bound.MAXIMUM,
                limit,
                Severity.HARD,
            )
            for name, limit in event.maxima
        )
        result = current.get(event.ref)
        observations: list[Observation] = []
        if result is not None and result in approved:
            used.append(approved[result])
            for rule in rules:
                value = getattr(result, rule.metric)
                if value is not None:
                    observations.append(Observation(result.result, scope, rule.metric, rule.unit, value, value))
        reports.append(DesignBasis(option.ref, rules).assess(scope, as_of, tuple(observations)))
    return FloodwayAssessment(design, tuple(reports), tuple(used))
