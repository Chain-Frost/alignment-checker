"""Check a complete 8 km replay against the retained Linux numerical evidence."""

import argparse
import json
from math import isclose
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
        if isclose(expected, cast(float, actual), rel_tol=0, abs_tol=1e-6 if accumulated else 1e-8):
            return
    elif expected == actual:
        return
    raise ValueError(f"Different 8 km result at {path}: {expected!r} versus {actual!r}")


def main() -> None:
    """Compare a new JSON result from the source checkout with the Linux reference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    args = parser.parse_args()
    candidate = Path(args.receipt)
    reference = Path(args.reference)
    if candidate.samefile(reference):
        raise ValueError("Supply an independent replay")
    compare(json.loads(reference.read_bytes()), json.loads(candidate.read_bytes()))
    print("8 km replay agrees with the Linux engineering results and discrete decisions.")


if __name__ == "__main__":
    main()
