"""A profile reader with no external actions and clear validation failures."""

import json
import sys
from hashlib import sha256
from io import BytesIO, TextIOWrapper
from pathlib import Path
from typing import cast

import pytest

from alignment_checker.__main__ import main
from alignment_checker.profile_io import INPUT_BYTES, encode_report, profile_report, profile_schema

SOURCE = (Path(__file__).parents[1] / "examples" / "profile.json").read_bytes()


def test_replay() -> None:
    """Preserve approach, units and the digest of the actual bytes."""
    report = profile_report(SOURCE, dry_run=False)
    assert report["state"] == "sampled"
    assert report["request_sha256"] == sha256(SOURCE).hexdigest()
    samples = cast(list[dict[str, object]], report["samples"])
    assert [s["element"] for s in samples] == ["crest", "crest", "out", "out"]
    assert [s["elevation_m"] for s in samples] == [10.5, 10, 10, 9.8]
    assert [s["grade_rate_per_m"] for s in samples] == [-0.0004, -0.0004, 0, 0]
    assert encode_report(report) == encode_report(profile_report(SOURCE, dry_run=False))
    assert profile_report(SOURCE + b" ", dry_run=False)["request_sha256"] != report["request_sha256"]


@pytest.mark.parametrize(
    "payload",
    [
        SOURCE.replace(b'"project":', b'"project":"duplicate","project":'),
        SOURCE.replace(b'"grade": 0.02', b'"grade": NaN'),
        SOURCE.replace(b'"grade": 0.02', b'"grade": 1e999'),
        SOURCE.replace(b'"s_m": 50', b'"s_m": 110'),
        SOURCE.replace(b'"s_m": 50', b'"s_m": true'),
        SOURCE.replace(b'"project":', b'"run":"sensitive","project":'),
        SOURCE.replace(b'"start_m": 100', b'"start_m": 101'),
        SOURCE.replace(b'"subgrade"', b'"unknown"'),
        SOURCE.replace(b'"local Z"', b'"bad"') + b"!",
        b"[" * 5000 + b"]" * 5000,
        bytes([255]),
    ],
)
def test_invalid(payload: bytes) -> None:
    """Reject malformed requests during preflight as well as sampling."""
    for dry in (True, False):
        result = profile_report(payload, dry_run=dry)
        assert result["state"] == "failed"
        assert "samples" not in result
        assert b"sensitive" not in encode_report(result)


def test_limits_and_version() -> None:
    """Protect version dispatch, input and escaped response size."""
    assert (
        profile_report(SOURCE.replace(b'"schema_version": 1', b'"schema_version": true'), dry_run=True)["code"]
        == "UNSUPPORTED_SCHEMA"
    )
    assert profile_report(b" " * (INPUT_BYTES + 1), dry_run=True)["code"] == "INPUT_LIMIT"
    request = cast(dict[str, object], json.loads(SOURCE))
    request["queries"] = [{"s_m": 50, "approach": "from_higher_s"}] * 4096
    data = json.dumps(request).replace('"crest"', '"' + "🚆" * 128 + '"').encode()
    assert profile_report(data, dry_run=False)["code"] == "OUTPUT_LIMIT"


@pytest.mark.parametrize(
    ("args", "status"),
    [
        (["plan"], 0),
        (["run", "--dry-run"], 0),
        (["sample"], 0),
        (["schema", "--operation", "profile"], 0),
        (["run"], 2),
    ],
)
def test_cli(args: list[str], status: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deliver a single report and leave the working directory unchanged."""
    monkeypatch.chdir(tmp_path)
    output = BytesIO()
    monkeypatch.setattr(sys, "argv", ["alignment_checker", *args])
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(SOURCE)))
    monkeypatch.setattr(sys, "stdout", TextIOWrapper(output))
    assert main() == status
    assert not list(tmp_path.iterdir())
    message = output.getvalue()
    assert message.count(b"\n") == 1
    if args[0] == "schema":
        assert json.loads(message) == profile_schema()
    elif status == 0:
        assert message == encode_report(profile_report(SOURCE, dry_run=args[0] != "sample"))
    else:
        assert json.loads(message)["code"] == "INVALID_COMMAND"
