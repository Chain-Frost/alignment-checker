"""Machine-readable plans, stable study reports and exact result replay."""

from dataclasses import asdict
from hashlib import sha256

from alignment_checker.profile_io import Record, encode_report
from alignment_checker.scenario import restore_study
from alignment_checker.study import screen_details

STUDY_BYTES = 16 * 1024 * 1024


def study_report(
    payload: bytes, *, expected_sha256: str, engine: str, operation: str, result_sha256: str | None = None
) -> Record:
    """Plan, execute or verify the pinned study without filesystem access.

    Parameters
    ----------
    payload, expected_sha256, engine
        Canonical archive, trusted catalogue digest and actual deployment SHA.
    operation
        One of plan, run or verify. Planning restores inputs without evaluation.
    result_sha256
        Independently stored digest of the complete encoded run output for verify.

    Returns
    -------
    dict
        Deterministic versioned response retaining every candidate and hard outcome.
    """

    def fail(code: str) -> Record:
        return {"schema_version": 1, "state": "failed", "code": code}

    if operation not in ("plan", "run", "verify") or (operation == "verify") != (result_sha256 is not None):
        return fail("INVALID_COMMAND")
    if len(payload) > STUDY_BYTES:
        return fail("INPUT_TOO_LARGE")
    if sha256(payload).hexdigest() != expected_sha256:
        return fail("DIGEST_CONFLICT")
    try:
        study = restore_study(payload, expected_sha256=expected_sha256, engine=engine)
    except ValueError, TypeError, ArithmeticError:
        return fail("INVALID_STUDY_OR_ENGINE")
    names = ("SAMPLED_FORMATION", "PROFILE_LIMITS", "PEAK_CLEARANCE")
    report: Record = {
        "schema_version": 1,
        "state": "planned",
        "input_sha256": expected_sha256,
        "engine": engine,
        "basis": asdict(study.basis),
        "budget": study.budget,
        "checks": [name.lower() for name in names],
        "objectives": [asdict(o) for o in study.scope().objectives],
        "candidates": [asdict(a.work.scenario) for a in study.alternatives],
    }
    if operation == "plan":
        return report
    try:
        scan, screens = screen_details(study)
    except ValueError, TypeError, ArithmeticError:
        return fail("ASSESSMENT_INPUT_CONFLICT")
    report.update(
        state=scan.stop.value,
        all_failed=scan.all_failed,
        frontier=[asdict(i) for i in scan.frontier],
        evaluated=[
            {
                "candidate": asdict(row.candidate),
                "status": row.status(scan.scope).value,
                "checks": [{"rule": asdict(rule), "status": status.value} for rule, status in row.checks],
                "values": [asdict(v) for v in row.values],
                "diagnostics": [
                    f"{name}_{status.name}"
                    for name, (_, status) in zip(names, row.checks, strict=True)
                    if status.value != "pass"
                ]
                + ([] if row.values else ["PLACEMENT_OR_QUANTITY_UNAVAILABLE"]),
                "hydraulics": {
                    "coverage": screens[row.candidate].inventory.coverage.value,
                    "trace_exact": screens[row.candidate].trace_exact,
                    "checks": [asdict(check) for check in screens[row.candidate].checks],
                },
            }
            for row in scan.evaluated
        ],
    )
    if operation == "verify":
        digest = sha256(encode_report(report)).hexdigest()
        if result_sha256 != digest:
            return fail("RESULT_CONFLICT")
        return {"schema_version": 1, "state": "verified", "result_sha256": digest, "input_sha256": expected_sha256}
    return report
