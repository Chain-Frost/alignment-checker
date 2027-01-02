"""Resolve declarative design criteria selectors against local evidence."""

from dataclasses import dataclass
from typing import Literal

from alignment_checker._validation import finite_number, validate_identifier


def _validate_categories(
    geology: str | None,
    zone: str | None,
    side: str | None,
    earthwork: str | None,
    authority: str | None,
) -> None:
    for value in (geology, zone, side, earthwork, authority):
        if value is not None:
            validate_identifier(value)
    if side is not None and side not in ("left", "right"):
        raise ValueError("side must be left or right")
    if earthwork is not None and earthwork not in ("cut", "fill"):
        raise ValueError("earthwork must be cut or fill")


def _validate_quantity(value: float | None, name: str) -> None:
    if value is not None and finite_number(value, name) < 0:
        raise ValueError(f"{name} must be nonnegative")


@dataclass(frozen=True, slots=True)
class Context:
    """Local evidence for evaluating applicability at one position or feature.

    Parameters
    ----------
    chainage_m : float or None
        Canonical engineering distance in metres along the alignment from
        its origin.
    geology, zone : str or None
        Resolved, case-sensitive classification identifiers.
    design_speed_kmh : float or None
        Resolved design speed in kilometres per hour.
    side : {"left", "right"} or None
        Side in the canonical alignment direction.
    earthwork : {"cut", "fill"} or None
        Resolved earthwork class at the assessed feature.
    height_m : float or None
        Nonnegative height in metres of that feature.
    authority : str or None
        Identifier of the active authority.

    Notes
    -----
    Omitted fields represent unavailable evidence.
    """

    chainage_m: float | None = None
    geology: str | None = None
    zone: str | None = None
    design_speed_kmh: float | None = None
    side: Literal["left", "right"] | None = None
    earthwork: Literal["cut", "fill"] | None = None
    height_m: float | None = None
    authority: str | None = None

    def __post_init__(self) -> None:
        """Validate all supplied evidence."""
        _validate_categories(self.geology, self.zone, self.side, self.earthwork, self.authority)
        _validate_quantity(self.chainage_m, "chainage_m")
        _validate_quantity(self.design_speed_kmh, "design_speed_kmh")
        _validate_quantity(self.height_m, "height_m")


@dataclass(frozen=True, slots=True)
class Condition:
    """Conjunction of exact categories and half-open quantitative intervals.

    A supplied categorical selector requires an exact match in the
    corresponding local context. Quantitative lower bounds are inclusive and
    upper bounds are exclusive. Omitted selectors and bounds impose no
    constraint. Quantities have the same units and meanings as in Context.
    """

    min_chainage_m: float | None = None
    max_chainage_m: float | None = None
    geology: str | None = None
    zone: str | None = None
    min_design_speed_kmh: float | None = None
    max_design_speed_kmh: float | None = None
    side: Literal["left", "right"] | None = None
    earthwork: Literal["cut", "fill"] | None = None
    min_height_m: float | None = None
    max_height_m: float | None = None
    authority: str | None = None

    def __post_init__(self) -> None:
        """Validate all declared categories and intervals."""
        _validate_categories(self.geology, self.zone, self.side, self.earthwork, self.authority)
        for name, lower, upper in (
            ("chainage_m", self.min_chainage_m, self.max_chainage_m),
            ("design_speed_kmh", self.min_design_speed_kmh, self.max_design_speed_kmh),
            ("height_m", self.min_height_m, self.max_height_m),
        ):
            _validate_quantity(lower, f"min_{name}")
            _validate_quantity(upper, f"max_{name}")
            if lower is not None and upper is not None and lower >= upper:
                raise ValueError(f"min_{name} must be less than max_{name}")

    def matches(self, context: Context) -> bool:
        """Resolve applicability from all relevant evidence.

        Returns
        -------
        bool
            True when all selectors match, or False when any supplied
            context value proves a selector does not match.

        Raises
        ------
        ValueError
            A required context field is absent and there is no known mismatch.
        """
        if type(context) is not Context:
            raise TypeError("Expected a Context")
        missing: list[str] = []
        for name, selector, value in (
            ("geology", self.geology, context.geology),
            ("zone", self.zone, context.zone),
            ("side", self.side, context.side),
            ("earthwork", self.earthwork, context.earthwork),
            ("authority", self.authority, context.authority),
        ):
            if selector is not None:
                if value is None:
                    missing.append(name)
                elif value != selector:
                    return False

        for name, lower, upper, value in (
            ("chainage_m", self.min_chainage_m, self.max_chainage_m, context.chainage_m),
            ("design_speed_kmh", self.min_design_speed_kmh, self.max_design_speed_kmh, context.design_speed_kmh),
            ("height_m", self.min_height_m, self.max_height_m, context.height_m),
        ):
            if lower is not None or upper is not None:
                if value is None:
                    missing.append(name)
                elif (lower is not None and value < lower) or (upper is not None and value >= upper):
                    return False

        if missing:
            raise ValueError(f"Missing condition context: {', '.join(missing)}")
        return True
