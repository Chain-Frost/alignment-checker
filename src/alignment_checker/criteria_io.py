"""Load versioned project criteria from UTF-8 TOML."""

import tomllib
from datetime import date
from pathlib import Path

from alignment_checker import _toml
from alignment_checker.conditional_register import CriteriaConfig
from alignment_checker.conditions import Condition
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Bound, Criterion, Departure, DesignBasis, Scope, Severity

_SCHEMA_VERSION = 1
_CONDITION_FIELDS = (
    "geology zone side earthwork authority min_chainage_m max_chainage_m min_design_speed_kmh "
    "max_design_speed_kmh min_height_m max_height_m"
)


def _condition(value: object, path: str) -> Condition:
    fields = _toml.table(value, path, optional=_CONDITION_FIELDS)

    def name(key: str) -> str | None:
        return _toml.string(fields, path, key) if key in fields else None

    def endpoint(key: str) -> float | None:
        return _toml.number(fields, path, key) if key in fields else None

    side = name("side")
    if side is not None and side != "left" and side != "right":
        raise ValueError(f"{path}.side must be left or right")
    earthwork = name("earthwork")
    if earthwork is not None and earthwork != "cut" and earthwork != "fill":
        raise ValueError(f"{path}.earthwork must be cut or fill")
    return Condition(
        geology=name("geology"),
        zone=name("zone"),
        side=side,
        earthwork=earthwork,
        authority=name("authority"),
        min_chainage_m=endpoint("min_chainage_m"),
        max_chainage_m=endpoint("max_chainage_m"),
        min_design_speed_kmh=endpoint("min_design_speed_kmh"),
        max_design_speed_kmh=endpoint("max_design_speed_kmh"),
        min_height_m=endpoint("min_height_m"),
        max_height_m=endpoint("max_height_m"),
    )


def _rule(project: str, data: _toml.Table, path: str) -> Criterion:
    return Criterion(
        ref=_toml.ref(project, data, path),
        source=_toml.source(data["source"], f"{path}.source"),
        asset=_toml.string(data, path, "asset"),
        metric=_toml.string(data, path, "metric"),
        unit=_toml.string(data, path, "unit"),
        direction=Bound(_toml.string(data, path, "direction")),
        limit=_toml.number(data, path, "limit"),
        severity=Severity(_toml.string(data, path, "severity")),
    )


def _departure(project: str, value: object, path: str) -> Departure:
    data = _toml.table(
        value,
        path,
        "id revision target_id target_revision authority approval rationale start end replacement scope",
        "revoked",
    )
    scope_path = f"{path}.scope"
    fields = _toml.table(
        data["scope"],
        scope_path,
        "subject_id subject_revision scenario_id scenario_revision stage case asset",
    )
    scope = Scope(
        subject=_toml.ref(project, fields, scope_path, "subject_"),
        scenario=_toml.ref(project, fields, scope_path, "scenario_"),
        stage=_toml.string(fields, scope_path, "stage"),
        case=_toml.string(fields, scope_path, "case"),
        asset=_toml.string(fields, scope_path, "asset"),
    )
    return Departure(
        ref=_toml.ref(project, data, path),
        target=_toml.ref(project, data, path, "target_"),
        scope=scope,
        authority=_toml.string(data, path, "authority"),
        approval=_toml.string(data, path, "approval"),
        rationale=_toml.string(data, path, "rationale"),
        start=_toml.field(data, path, "start", date),
        end=_toml.field(data, path, "end", date),
        replacement=_toml.number(data, path, "replacement"),
        revoked=_toml.field(data, path, "revoked", bool) if "revoked" in data else False,
    )


def _parse(raw: _toml.Table) -> CriteriaConfig:
    data = _toml.table(raw, "criteria", "schema project id revision rules", "departures")
    if _toml.field(data, "criteria", "schema", int) != _SCHEMA_VERSION:
        raise ValueError("Unsupported criteria schema version")
    project = _toml.string(data, "criteria", "project")
    basis_ref = _toml.ref(project, data, "criteria")
    rules: list[Criterion] = []
    conditions: list[tuple[RevisionRef, Condition]] = []
    weights: list[tuple[RevisionRef, float]] = []
    for index, value in enumerate(_toml.items(data, "rules")):
        path = f"rules[{index}]"
        fields = _toml.table(
            value, path, "id revision asset metric unit direction severity limit source", "when weight"
        )
        rule = _rule(project, fields, path)
        rules.append(rule)
        if "when" in fields:
            conditions.append((rule.ref, _condition(fields["when"], f"{path}.when")))
        if "weight" in fields:
            weights.append((rule.ref, _toml.number(fields, path, "weight")))
    departures = tuple(
        _departure(project, value, f"departures[{index}]")
        for index, value in enumerate(_toml.items(data, "departures"))
    )
    return CriteriaConfig(DesignBasis(basis_ref, tuple(rules), departures), tuple(conditions), tuple(weights))


def loads_criteria(text: str) -> CriteriaConfig:
    """Parse an entire version 1 criteria document from TOML text.

    Numeric fields accept finite real scalars in their declared units.
    Integer scalars must be exactly representable as binary64. Departures
    use unquoted TOML local dates. Unweighted soft criteria are advisory.

    Raises
    ------
    ValueError
        If the TOML is malformed, the schema is invalid or the model
        rejects the decoded criteria.
    """
    return _parse(tomllib.loads(text))


def load_criteria(path: Path) -> CriteriaConfig:
    """Read and validate a version 1 criteria document from a UTF-8 TOML file.

    File access and decoding errors propagate to the caller.
    """
    with path.open("rb") as stream:
        return _parse(tomllib.load(stream))
