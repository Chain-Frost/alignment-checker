"""Check a complete 8 km replay against the retained Linux numerical evidence."""

import argparse
import json
from math import isclose, isfinite
from pathlib import Path
from typing import cast

REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "research" / "engine-8km-linux.json"


def compare(expected: object, actual: object, path: str = "") -> None:
    """Check all result fields, excluding machine details, elapsed time and revision metadata.

    Costs in cents, discrete decisions, reference inputs and inventory are exact.
    Float tolerances are absolute, 1e-6 for integrated quantities, K, accumulated
    objective and pairwise rates, and 1e-8 elsewhere. Kernel-specific checks
    are applied independently within each run before either receipt is written.
    """
    if type(actual) is not type(expected):
        raise ValueError(f"Changed type at {path}")
    if isinstance(expected, dict):
        left = cast(dict[str, object], expected)
        right = cast(dict[str, object], actual)
        if left.keys() != right.keys():
            raise ValueError(f"Changed fields at {path}")
        for key, value in left.items():
            if key not in ("environment", "elapsed_s", "sources_sha256_lf"):
                compare(value, right[key], f"{path}/{key}")
        return
    if isinstance(expected, list):
        for i, (a, b) in enumerate(zip(cast(list[object], expected), cast(list[object], actual), strict=True)):
            compare(a, b, f"{path}/{i}")
        return
    if isinstance(expected, float):
        accumulated = path.endswith(("_m3", "_m2", "/min_k_m_per_pct", "/objective_m", "/break_even_aud_per_m"))
        if isfinite(expected) and isclose(
            expected, cast(float, actual), rel_tol=0, abs_tol=1e-6 if accumulated else 1e-8
        ):
            return
    elif expected == actual:
        return
    raise ValueError(f"Different 8 km result at {path}: {expected!r} versus {actual!r}")


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("Expected a receipt object")
    return cast(dict[str, object], value)


def _rows(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise ValueError("Expected receipt rows")
    return [_mapping(r) for r in cast(list[object], value)]


def read_receipt(path: Path) -> dict[str, object]:
    """Require both complete catalogues and verify the published price controls."""
    data = _mapping(json.loads(path.read_bytes()))
    required = {
        "schema",
        "limits",
        "environment",
        "sources_sha256_lf",
        "archive_sha256",
        "checks_sha256",
        "coarse",
        "refined",
        "pricing",
        "grid_vs_published",
        "maximum_change_pct",
        "elapsed_s",
    }
    if data.keys() != required or data["schema"] != "synthetic-8km-v1":
        raise ValueError("Unsupported or incomplete 8 km receipt")
    if not _mapping(data["sources_sha256_lf"]).get("src/alignment_checker") or not _mapping(data["environment"]).get(
        "platform"
    ):
        raise ValueError("Missing source identity or environment")
    for name, step in (("coarse", 10), ("refined", 5)):
        mesh = _mapping(data[name])
        rows = _rows(mesh.get("rows"))
        probes = _rows(mesh.get("probes"))
        if (
            mesh.get("longitudinal_m") != step
            or mesh.get("lateral_m") != step / 20
            or [r.get("offset_m") for r in rows]
            != [-900, -750, -600, -450, -350, -300, -250, 0, 250, 300, 350, 450, 600, 750, 900]
            or [r.get("offset_m") for r in _rows(mesh.get("analytic_floors"))] != [-350, 350]
            or len(probes) < 10
        ):
            raise ValueError(f"Incomplete {name} catalogue")
        for field, count in (("search", 15), ("expanded_search", 15 + len(probes))):
            scans = _mapping(mesh.get(field))
            for rate in ("1000", "4000"):
                attempts = _rows(scans.get(rate))
                if not attempts or attempts[-1].get("stop") != "complete" or attempts[-1].get("budget") != count:
                    raise ValueError(f"Incomplete {name} {field}")
    # Independent anchors from historical-8km-checks.txt, with published amounts in AUD.
    for basis, south, north, threshold in (
        ("published", 19010284, 20475300, 1989.8503401360545),
        ("refined_published", 19010320, 20474382, 1986.6054421768708),
    ):
        case = _mapping(_mapping(data["pricing"]).get(basis))
        rate = case.get("break_even_aud_per_m")
        if not isinstance(rate, float) or not isclose(rate, threshold, abs_tol=1e-9, rel_tol=0):
            raise ValueError(f"Historical switch rate changed for {basis}")
        for wet, amount, winner in (("0", south, "S350"), ("1000", south + 514000, "S350"), ("4000", north, "N350")):
            ranked = _mapping(case.get("ranked_cents")).get(wet)
            if not isinstance(ranked, list) or not ranked or cast(list[object], ranked)[0] != [100 * amount, winner]:
                raise ValueError(f"Historical ranking changed for {basis} at {wet}")
    return data


def verify_pair(reference: Path, candidate: Path, *, same_source: bool = False) -> None:
    """Check numerical evidence, requiring source equality for parallel platform jobs."""
    if candidate.samefile(reference):
        raise ValueError("Supply an independent replay")
    left, right = read_receipt(reference), read_receipt(candidate)
    if same_source and left["sources_sha256_lf"] != right["sources_sha256_lf"]:
        raise ValueError("Platform jobs used different sources")
    compare(left, right)


def main() -> None:
    """Compare a new JSON result from the source checkout with the Linux reference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--same-source", action="store_true")
    args = parser.parse_args()
    candidate = Path(args.receipt)
    reference = Path(args.reference)
    verify_pair(reference, candidate, same_source=args.same_source)
    print("8 km replay agrees with the Linux engineering results and discrete decisions.")


if __name__ == "__main__":
    main()
