"""Resolve a project criteria file for one scope and report its effective limits."""

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Literal, NoReturn

from alignment_checker.conditions import Context
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Scope, Severity
from alignment_checker.criteria_io import load_criteria
from alignment_checker.register import ProjectRegister


class _Arguments(argparse.Namespace):
    file: Path
    subject: str
    subject_revision: str
    scenario: str
    scenario_revision: str
    asset: str
    case: str
    stage: str
    as_of: date
    require_metric: list[str]
    chainage_m: float | None
    design_speed_kmh: float | None
    height_m: float | None
    earthwork: Literal["cut", "fill"] | None
    side: Literal["left", "right"] | None
    geology: str | None
    zone: str | None
    authority: str | None


def _write_error(code: str, message: str) -> None:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        _write_error("invalid_arguments", message)
        raise SystemExit(2)


def _parse_date(value: str) -> date:
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a calendar date in YYYY-MM-DD form") from exc
    if result.isoformat() != value:
        raise argparse.ArgumentTypeError("expected a calendar date in YYYY-MM-DD form")
    return result


def _parse_args(argv: list[str] | None) -> _Arguments:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", metavar="FILE", type=Path, help="project criteria TOML file")
    for name in ("subject", "subject-revision", "scenario", "scenario-revision", "asset", "case", "stage"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--as-of", type=_parse_date, required=True, metavar="YYYY-MM-DD")
    parser.add_argument(
        "--require-metric",
        action="append",
        default=[],
        metavar="METRIC",
        help="require an applicable hard rule for this metric (repeatable)",
    )
    for name in ("chainage-m", "design-speed-kmh", "height-m"):
        parser.add_argument(f"--{name}", type=float)
    parser.add_argument("--earthwork", choices=("cut", "fill"))
    parser.add_argument("--side", choices=("left", "right"))
    for name in ("geology", "zone", "authority"):
        parser.add_argument(f"--{name}")
    return parser.parse_args(argv, namespace=_Arguments())


def _rules(register: ProjectRegister) -> list[dict[str, object]]:
    weights = dict(register.weights)
    rules: list[dict[str, object]] = []
    for item in register.assess(()).report.results:
        rule = item.rule
        if rule.asset != register.scope.asset:
            continue
        departure = item.departure
        rules.append(
            {
                "rule_id": rule.ref.entity_id,
                "revision_id": rule.ref.revision_id,
                "metric": rule.metric,
                "unit": rule.unit,
                "direction": rule.direction,
                "severity": rule.severity,
                "original_limit": rule.limit,
                "effective_limit": departure.replacement if departure else rule.limit,
                "departure": asdict(departure.ref) if departure else None,
                "weight": weights.get(rule.ref),
                "source_approval": rule.source.approval,
            }
        )
    return rules


def _hard_bounds(register: ProjectRegister) -> dict[str, dict[str, str | float | None]]:
    units = {
        rule.metric: rule.unit
        for rule in register.basis.rules
        if rule.asset == register.scope.asset and rule.severity is Severity.HARD
    }
    bounds: dict[str, dict[str, str | float | None]] = {}
    for metric, unit in units.items():
        minimum, maximum = register.bounds(metric, unit)
        bounds[metric] = {"unit": unit, "minimum": minimum, "maximum": maximum}
    return bounds


def main(argv: list[str] | None = None) -> int:
    """Run the read-only criteria preflight and write its JSON result or diagnostic.

    Parameters
    ----------
    argv : list of str or None
        Command arguments, or process arguments when omitted.

    Returns
    -------
    int
        Exit code 0 for resolution, 2 for invalid input and 3 for file I/O errors.
    """
    args = _parse_args(argv)
    try:
        context = Context(
            chainage_m=args.chainage_m,
            design_speed_kmh=args.design_speed_kmh,
            height_m=args.height_m,
            earthwork=args.earthwork,
            side=args.side,
            geology=args.geology,
            zone=args.zone,
            authority=args.authority,
        )
        config = load_criteria(args.file.absolute())
        project = config.basis.ref.project_id
        scope = Scope(
            subject=RevisionRef(project, args.subject, args.subject_revision),
            scenario=RevisionRef(project, args.scenario, args.scenario_revision),
            stage=args.stage,
            case=args.case,
            asset=args.asset,
        )
        register = config.resolve(scope, args.as_of, context, required_metrics=tuple(args.require_metric))
        report = {
            "basis": asdict(register.basis.ref),
            "scope": asdict(register.scope),
            "as_of": register.as_of.isoformat(),
            "context": asdict(context),
            "rules": _rules(register),
            "hard_bounds": _hard_bounds(register),
        }
    except OSError as exc:
        _write_error("input_io_error", str(exc))
        return 3
    except (ValueError, TypeError, OverflowError) as exc:
        _write_error("invalid_criteria", str(exc))
        return 2
    print(json.dumps(report, allow_nan=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
