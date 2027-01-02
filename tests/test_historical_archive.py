"""Guard original source identity and replay failure reporting without full solves."""

import json
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest

from examples import replay_historical_8km as historical


def test_source_extraction_and_embedded_values_match() -> None:
    """The preserved scripts and data are faithful to the original bytes."""
    assert historical.verify_archive() == historical.DIGESTS


def test_changed_listing_is_rejected(tmp_path: Path) -> None:
    """A modified listing cannot be executed as original evidence."""
    archive = tmp_path / "archive"
    shutil.copytree(historical.ARCHIVE, archive)
    (archive / "corridor.py.txt").write_text("raise RuntimeError('altered')", encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        historical.verify_archive(archive)


def test_existing_destination_is_preserved(tmp_path: Path) -> None:
    """Even an empty existing directory is not an implicit overwrite target."""
    with pytest.raises(FileExistsError):
        historical.replay(tmp_path)


def test_failed_generator_cannot_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed child leaves an explicit failed report."""

    def fail(script: str, destination: Path) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([script], returncode=1, stdout=b"", stderr=b"fixture failure")

    monkeypatch.setattr(historical, "_execute", fail)
    report = historical.replay(tmp_path / "out", full=True)
    assert report["passed"] is False
    assert report["historical_equality"] == "generator_failed"
    assert report["historical_checks"] == "not_run"
    saved = json.loads((tmp_path / "out" / "replay-report.json").read_text(encoding="utf-8"))
    assert saved == report


def test_different_rows_cannot_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Successful execution alone does not establish historical reproduction."""

    def mismatch(script: str, destination: Path) -> subprocess.CompletedProcess[bytes]:
        (destination / "options.json").write_text("[]", encoding="utf-8")
        return subprocess.CompletedProcess([script], returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(historical, "_execute", mismatch)
    report = historical.replay(tmp_path / "out")
    assert report["passed"] is False
    assert report["historical_equality"] == "different"
    assert report["historical_checks"] == "not_requested"


def test_checks_timeout_preserves_comparison_and_partial_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checks timeout leaves the exact baseline comparison and child logs available."""

    def run(
        args: list[str], *, cwd: Path, check: bool, capture_output: bool, timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        if args[-1] == "corridor.py":
            shutil.copyfile(historical.ARCHIVE / "original-options.json", cwd / "options.json")
            return subprocess.CompletedProcess(args, returncode=0, stdout=b"generated\n", stderr=b"")
        raise subprocess.TimeoutExpired(args, timeout, output=b"partial output\n", stderr=b"partial error\n")

    monkeypatch.setattr(historical.subprocess, "run", run)
    destination = tmp_path / "out"
    report = historical.replay(destination, full=True)
    assert report["passed"] is False
    assert report["historical_equality"] == "pass"
    assert report["historical_checks"] == "timeout"
    assert (destination / "checks.py.stdout.txt").read_bytes() == b"partial output\n"
    assert (destination / "checks.py.stderr.txt").read_bytes() == b"partial error\n"


def test_missing_dependency_leaves_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A preflight failure creates a report before either historical listing runs."""

    def missing(name: str) -> str:
        raise PackageNotFoundError(name)

    monkeypatch.setattr(historical, "version", missing)
    destination = tmp_path / "out"
    report = historical.replay(destination, full=True)
    assert report["passed"] is False
    assert report["historical_equality"] == "not_run"
    assert report["historical_checks"] == "not_run"
    assert report["dependency_error"] == "No package metadata was found for numpy"
    assert not (destination / "corridor.py").exists()
    assert (destination / "replay-report.json").is_file()
