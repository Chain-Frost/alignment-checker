"""Load versioned project criteria from UTF-8 TOML."""

import tomllib
from datetime import date
from pathlib import Path
from typing import cast

from alignment_checker._validation import finite_number
from alignment_checker.conditional_register import CriteriaConfig
from alignment_checker.conditions import Condition
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Bound, Criterion, Departure, DesignBasis, Scope, Severity, Source

type _Table = dict[str, object]

_SCHEMA_VERSION = 1
_CONDITION_FIELDS = (
    "geology zone side earthwork authority min_chainage_m max_chainage_m min_design_speed_kmh "
    "max_design_speed_kmh min_height_m max_height_m"
)


def _table(value: object, path: str, required: str = "", optional: str = "") -> _Table:
    if type(value) is not dict:
        raise ValueError(f"{path} must be a table")
    data = cast(_Table, value)
    required_fields = set(required.split())
    missing = required_fields - data.keys()
    unknown = data.keys() - required_fields - set(optional.split())
    if missing:
        raise ValueError(f"{path} is missing fields: {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"{path} contains unknown fields: {', '.join(sorted(unknown))}")
    return data


def _items(data: _Table, key: str) -> list[object]:
    value = data.get(key, [])
    if type(value) is not list:
        raise ValueError(f"{key} must be an array of tables")
    return cast(list[object], value)


def _field[T](data: _Table, path: str, key: str, expected: type[T]) -> T:
    value = data[key]
    if not isinstance(value, expected) or type(value) is not expected:
        raise ValueError(f"{path}.{key} must be {expected.__name__}")
    return value


def _string(data: _Table, path: str, key: str) -> str:
    return _field(data, path, key, str)


def _number(data: _Table, path: str, key: str) -> float:
    try:
        return finite_number(data[key], f"{path}.{key}")
    except TypeError as exc:
        raise ValueError(str(exc)) from exc


def _ref(project: str, data: _Table, path: str, prefix: str = "") -> RevisionRef:
    return RevisionRef(project, _string(data, path, f"{prefix}id"), _string(data, path, f"{prefix}revision"))


def _source(value: object, path: str) -> Source:
    fields = _table(value, path, "authority document edition clause derivation", "approval")
    return Source(
        authority=_string(fields, path, "authority"),
        document=_string(fields, path, "document"),
        edition=_string(fields, path, "edition"),
        clause=_string(fields, path, "clause"),
        derivation=_string(fields, path, "derivation"),
        approval=_string(fields, path, "approval") if "approval" in fields else None,
    )


def _condition(value: object, path: str) -> Condition:
    fields = _table(value, path, optional=_CONDITION_FIELDS)

    def name(key: str) -> str | None:
        return _string(fields, path, key) if key in fields else None

    def endpoint(key: str) -> float | None:
        return _number(fields, path, key) if key in fields else None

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


def _rule(project: str, data: _Table, path: str) -> Criterion:
    return Criterion(
        ref=_ref(project, data, path),
        source=_source(data["source"], f"{path}.source"),
        asset=_string(data, path, "asset"),
        metric=_string(data, path, "metric"),
        unit=_string(data, path, "unit"),
        direction=Bound(_string(data, path, "direction")),
        limit=_number(data, path, "limit"),
        severity=Severity(_string(data, path, "severity")),
    )


def _departure(project: str, value: object, path: str) -> Departure:
    data = _table(
        value,
        path,
        "id revision target_id target_revision authority approval rationale start end replacement scope",
        "revoked",
    )
    scope_path = f"{path}.scope"
    fields = _table(
        data["scope"],
        scope_path,
        "subject_id subject_revision scenario_id scenario_revision stage case asset",
    )
    scope = Scope(
        subject=_ref(project, fields, scope_path, "subject_"),
        scenario=_ref(project, fields, scope_path, "scenario_"),
        stage=_string(fields, scope_path, "stage"),
        case=_string(fields, scope_path, "case"),
        asset=_string(fields, scope_path, "asset"),
    )
    return Departure(
        ref=_ref(project, data, path),
        target=_ref(project, data, path, "target_"),
        scope=scope,
        authority=_string(data, path, "authority"),
        approval=_string(data, path, "approval"),
        rationale=_string(data, path, "rationale"),
        start=_field(data, path, "start", date),
        end=_field(data, path, "end", date),
        replacement=_number(data, path, "replacement"),
        revoked=_field(data, path, "revoked", bool) if "revoked" in data else False,
    )


def _parse(raw: _Table) -> CriteriaConfig:
    data = _table(raw, "criteria", "schema project id revision rules", "departures")
    if _field(data, "criteria", "schema", int) != _SCHEMA_VERSION:
        raise ValueError("Unsupported criteria schema version")
    project = _string(data, "criteria", "project")
    basis_ref = _ref(project, data, "criteria")
    rules: list[Criterion] = []
    conditions: list[tuple[RevisionRef, Condition]] = []
    weights: list[tuple[RevisionRef, float]] = []
    for index, value in enumerate(_items(data, "rules")):
        path = f"rules[{index}]"
        fields = _table(value, path, "id revision asset metric unit direction severity limit source", "when weight")
        rule = _rule(project, fields, path)
        rules.append(rule)
        if "when" in fields:
            conditions.append((rule.ref, _condition(fields["when"], f"{path}.when")))
        if "weight" in fields:
            weights.append((rule.ref, _number(fields, path, "weight")))
    departures = tuple(
        _departure(project, value, f"departures[{index}]") for index, value in enumerate(_items(data, "departures"))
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
