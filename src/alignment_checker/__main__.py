"""Stateless standard-stream interface for profiles and screening studies."""

import sys

from alignment_checker.profile_io import INPUT_BYTES, encode_report, profile_report, profile_schema


def main() -> int:
    """Read one bounded request and deliver exactly one JSON record."""
    args = sys.argv[1:]
    report: dict[str, object]
    if args and args[0] == "study":
        if len(args) not in (4, 5):
            report = {"schema_version": 1, "state": "failed", "code": "INVALID_COMMAND"}
        else:
            try:
                from alignment_checker.study_io import STUDY_BYTES, study_report

                report = study_report(
                    sys.stdin.buffer.read(STUDY_BYTES + 1),
                    operation=args[1],
                    engine=args[2],
                    expected_sha256=args[3],
                    result_sha256=args[4] if len(args) == 5 else None,
                )
            except ImportError:
                report = {"schema_version": 1, "state": "failed", "code": "MISSING_STUDY_DEPENDENCIES"}
            except OSError:
                report = {"schema_version": 1, "state": "failed", "code": "INPUT_IO"}
    elif args == ["schema", "--operation", "profile"]:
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
