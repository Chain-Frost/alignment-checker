"""Strict field readers shared by human-editable project documents."""

from typing import cast

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Source

type Table = dict[str, object]


def table(value: object, path: str, required: str = "", optional: str = "") -> Table:
    """Validate a table and its required and optional keys."""
    if type(value) is not dict:
        raise ValueError(f"{path} must be a table")
    data = cast(Table, value)
    required_fields = set(required.split())
    missing = required_fields - data.keys()
    unknown = data.keys() - required_fields - set(optional.split())
    if missing:
        raise ValueError(f"{path} is missing fields: {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"{path} contains unknown fields: {', '.join(sorted(unknown))}")
    return data


def items(data: Table, key: str) -> list[object]:
    """Read an optional array of records."""
    value = data.get(key, [])
    if type(value) is not list:
        raise ValueError(f"{key} must be an array of tables")
    return cast(list[object], value)


def field[T](data: Table, path: str, key: str, expected: type[T]) -> T:
    """Require the exact TOML value type."""
    value = data[key]
    if not isinstance(value, expected) or type(value) is not expected:
        raise ValueError(f"{path}.{key} must be {expected.__name__}")
    return value


def string(data: Table, path: str, key: str) -> str:
    """Read a string without coercion."""
    return field(data, path, key, str)


def number(data: Table, path: str, key: str) -> float:
    """Read a finite losslessly representable scalar."""
    try:
        return finite_number(data[key], f"{path}.{key}")
    except TypeError as exc:
        raise ValueError(str(exc)) from exc


def ref(project: str, data: Table, path: str, prefix: str = "") -> RevisionRef:
    """Read a project-local identifier and revision."""
    return RevisionRef(project, string(data, path, f"{prefix}id"), string(data, path, f"{prefix}revision"))


def source(value: object, path: str) -> Source:
    """Read a complete rule source including optional approval."""
    fields = table(value, path, "authority document edition clause derivation", "approval")
    return Source(
        authority=string(fields, path, "authority"),
        document=string(fields, path, "document"),
        edition=string(fields, path, "edition"),
        clause=string(fields, path, "clause"),
        derivation=string(fields, path, "derivation"),
        approval=string(fields, path, "approval") if "approval" in fields else None,
    )
