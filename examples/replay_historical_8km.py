"""Replay the recovered synthetic 8 km study without changing its original code.

The archive is a historical experiment, independent of the production kernels.
Run from a source checkout with Python 3.14 and the development dependencies.
The destination must be new; expensive original checks are opt-in.
"""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from collections.abc import Sequence
from html.parser import HTMLParser
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ARCHIVE = Path(__file__).absolute().parents[1] / "docs" / "research" / "archive" / "8km"
DIGESTS = {
    "Alignment-Screening.html": "c8bbb61ddb0499a9fa4eddcf5754cf774f1cf12629ddd8a4f9b0909cfacf63c2",
    "corridor.py.txt": "27faeb27855be1a6e8d20aca6468170f9e6950263a4375f0d7fe7c665561642e",
    "checks.py.txt": "a1877c91b257b03575fc780bb664688edece52c4247a4ec26e49825224171702",
    "original-options.json": "a40f896139004895a24424c192d59ca9184d3d4c7a5d635a96aaec52fe05390e",
}


class _Listings(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.active = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "pre":
            self.active = True
            self.parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "pre":
            self.blocks.append("".join(self.parts))
            self.active = False

    def handle_data(self, data: str) -> None:
        if self.active:
            self.parts.append(data)


def verify_archive(archive: Path = ARCHIVE) -> dict[str, str]:
    """Verify byte identity and faithful extraction before executing any listing.

    Parameters
    ----------
    archive : Path
        Directory containing the four immutable historical files.

    Returns
    -------
    dict[str, str]
        SHA-256 per archived file, after all identity checks pass.

    Raises
    ------
    ValueError
        If bytes, extracted listings or embedded result records differ.
    """
    for name, expected in DIGESTS.items():
        actual = hashlib.sha256((archive / name).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Historical archive digest mismatch: {name}")
    html = (archive / "Alignment-Screening.html").read_text(encoding="utf-8")
    parser = _Listings()
    parser.feed(html)
    if parser.blocks != [(archive / name).read_text(encoding="utf-8") for name in ("corridor.py.txt", "checks.py.txt")]:
        raise ValueError("Historical code extraction does not match the original HTML")
    records = next(line for line in html.splitlines() if line.startswith("const rows="))
    original: object = json.loads(records.removeprefix("const rows=").removesuffix(";"))
    extracted: object = json.loads((archive / "original-options.json").read_text(encoding="utf-8"))
    if original != extracted:
        raise ValueError("Historical result extraction does not match the original HTML")
    return dict(DIGESTS)


def _execute(script: str, destination: Path) -> subprocess.CompletedProcess[bytes]:
    # Both names are fixed by the caller and their source bytes are verified above.
    # -E ignores PYTHONOPTIMIZE/PYTHONPATH; original assertions remain enabled.
    stdout_path = destination / f"{script}.stdout.txt"
    stderr_path = destination / f"{script}.stderr.txt"
    try:
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-E", "-B", script],
            cwd=destination,
            check=False,
            capture_output=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        stdout_path.write_bytes(exc.stdout or b"")
        stderr_path.write_bytes(exc.stderr or b"")
        raise
    stdout_path.write_bytes(result.stdout)
    stderr_path.write_bytes(result.stderr)
    return result


def replay(destination: Path, *, full: bool = False) -> dict[str, object]:
    """Generate all 15 alternatives and compare every archived JSON value exactly.

    Parameters
    ----------
    destination : Path
        New directory for recovered listings, raw results and a replay report.
    full : bool, default=False
        Also execute the original flat-ground, mixed-section, geometry and
        doubled-resolution checks. This is a small study, not native validation.

    Returns
    -------
    dict[str, object]
        Environment, source hashes, process status and exact comparison outcome.

    Raises
    ------
    RuntimeError
        If the interpreter is outside Python 3.14.
    FileExistsError
        If the destination already exists, even if it is empty.
    ValueError
        If historical source verification fails.
    """
    if sys.version_info[:2] != (3, 14):
        raise RuntimeError("The supported replay environment is Python 3.14 only")
    digests = verify_archive()
    destination = destination.absolute()
    destination.mkdir(parents=True, exist_ok=False)
    report: dict[str, object] = {
        "schema_version": 1,
        "classification": "recovered_original_replay",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "dependencies": {},
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_sha256": digests,
        "historical_equality": "not_run",
        "historical_checks": "not_run" if full else "not_requested",
        "native_validation": "not_run",
    }
    try:
        report["dependencies"] = {name: version(name) for name in ("numpy", "scipy")}
        for name in ("corridor.py", "checks.py"):
            listing = f"{name}.txt"
            source = (ARCHIVE / listing).read_bytes()
            if hashlib.sha256(source).hexdigest() != digests[listing]:
                raise ValueError(f"Historical archive digest mismatch: {listing}")
            (destination / name).write_bytes(source)
        generated = _execute("corridor.py", destination)
        report["generator_exit_code"] = generated.returncode
        if generated.returncode:
            report["historical_equality"] = "generator_failed"
        else:
            expected: object = json.loads((ARCHIVE / "original-options.json").read_text(encoding="utf-8"))
            observed: object = json.loads((destination / "options.json").read_text(encoding="utf-8"))
            report["historical_equality"] = "pass" if observed == expected else "different"
            report["expected_alternatives"] = 15
    except PackageNotFoundError as exc:
        report["dependency_error"] = str(exc)
    except subprocess.TimeoutExpired as exc:
        report["execution_error"] = str(exc)
        report["historical_equality"] = "generator_timeout"
    except (OSError, ValueError) as exc:
        report["execution_error"] = str(exc)
        report["historical_equality"] = "execution_failed"
    if full and report["historical_equality"] in ("pass", "different"):
        try:
            checked = _execute("checks.py", destination)
        except subprocess.TimeoutExpired as exc:
            report["checks_error"] = str(exc)
            report["historical_checks"] = "timeout"
        except OSError as exc:
            report["checks_error"] = str(exc)
            report["historical_checks"] = "execution_failed"
        else:
            report["checks_exit_code"] = checked.returncode
            report["historical_checks"] = "pass" if checked.returncode == 0 else "failed"
    report["passed"] = report["historical_equality"] == "pass" and (not full or report["historical_checks"] == "pass")
    (destination / "replay-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    """Run the replay CLI and return nonzero on any requested failed observation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="new output directory")
    parser.add_argument("--full", action="store_true", help="also run the original independent checks")
    args = parser.parse_args(argv)
    output: Path = args.output
    full: bool = args.full
    report = replay(output, full=full)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
