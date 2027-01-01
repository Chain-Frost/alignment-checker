"""Shared scalar checks for portable records."""

from math import isfinite


def validate_identifier(value: object) -> None:
    """Reject missing or untrimmed identifiers without altering their identity."""
    if type(value) is not str:
        raise TypeError("Identifiers must be strings")
    if not value or value != value.strip():
        raise ValueError("Identifiers must be nonempty and trimmed")


def finite_number(value: object, name: str) -> float:
    """Return a finite built-in number without silently rounding an integer."""
    if type(value) is not int and type(value) is not float:
        raise TypeError(f"{name} must be a built-in float or int")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} is outside the finite float range") from exc
    if not isfinite(number) or number != value:
        raise ValueError(f"{name} must be finite and representable without loss")
    return number
