"""Stateless standard-stream interface to the profile evaluator."""

import sys

from alignment_checker.profile_io import INPUT_BYTES, encode_report, profile_report, profile_schema


def main() -> int:
    """Read one bounded request and deliver exactly one JSON record."""
    args = sys.argv[1:]
    report: dict[str, object]
    if args == ["schema", "--operation", "profile"]:
        report = profile_schema()
    elif args in (["plan"], ["sample"], ["run", "--dry-run"]):
        try:
            payload = sys.stdin.buffer.read(INPUT_BYTES + 1)
        except OSError:
            sys.stdout.buffer.write(encode_report({"schema_version": 1, "state": "failed", "code": "INPUT_IO"}))
            return 3
        report = profile_report(payload, dry_run=args != ["sample"])
    else:
        report = {"schema_version": 1, "state": "failed", "code": "INVALID_COMMAND"}
    sys.stdout.buffer.write(encode_report(report))
    return 2 if report.get("state") == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
