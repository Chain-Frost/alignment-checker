"""Restore bounded profile scenarios and replay them from durable checkpoints."""

import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import cast

from alignment_checker.profile_io import ProfileRequest, Record, encode_report, parse_profile_request, profile_report
from alignment_checker.result_export import read_export


class ReplayError(ValueError):
    """Report a bounded failure without echoing paths or source bytes."""


@dataclass(frozen=True, slots=True)
class Archive:
    """Select one immutable v1 export by run ID and independently pinned digest."""

    run_id: str
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class Restored:
    """Carry verified source bytes and the expected original report digest."""

    request: ProfileRequest
    payload: bytes
    expected_sha256: str


def restore_profile(root: Path, archive: Archive) -> Restored:
    """Reconstruct the source profile and queries from a complete export.

    Use a trusted local archive root. Pin the SHA-256 of manifest.json
    independently of the stored export. The archive must remain immutable
    during verification. Other project sources are never executed.
    """
    manifest = read_export(root, archive.run_id)
    if sha256(encode_report(manifest)).hexdigest() != archive.manifest_sha256:
        raise ReplayError("MANIFEST_CONFLICT")
    source = next((item for item in cast(list[Record], manifest["sources"]) if item["role"] == "profile_request"), None)
    if source is None:
        raise ReplayError("NO_PROFILE")
    output = next(item for item in cast(list[Record], manifest["outputs"]) if item["path"] == "profile.json")
    try:
        payload = (root / archive.run_id / cast(str, source["path"])).read_bytes()
        request = parse_profile_request(payload)
    except OSError, ValueError, ArithmeticError, RecursionError, TypeError:
        raise ReplayError("INVALID_PROFILE") from None
    profile = request.profile
    frame = cast(Record, manifest["frame"])
    if (
        sha256(payload).hexdigest() != source["sha256"]
        or manifest["project_id"] != profile.alignment.project_id
        or frame["vertical_datum"] != profile.vertical_datum
        or any(
            raw != {"entity": ref.entity_id, "revision": ref.revision_id}
            for raw, ref in (
                (manifest["snapshot"], request.snapshot),
                (manifest["scenario"], request.scenario),
                (manifest["alignment"], profile.alignment),
                (manifest["reference_level"], profile.level_model),
                (frame["ref"], profile.spatial_context),
            )
        )
    ):
        raise ReplayError("SCOPE_CONFLICT")
    return Restored(request, payload, cast(str, output["sha256"]))


@dataclass(frozen=True, slots=True)
class Replay:
    """Verified report bytes in scenario order and current attempt information."""

    complete: bool
    attempt: int
    reused: int
    reports: tuple[bytes, ...]


def _execute(
    db: sqlite3.Connection, key: str, inputs: tuple[Restored, ...], resume: bool, cancelled: Callable[[], bool] | None
) -> Replay:
    # Keep the exclusive file lock across checkpoint commits. SQLite releases
    # it when this connection closes or the owning process exits.
    db.execute("PRAGMA locking_mode=EXCLUSIVE")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("BEGIN EXCLUSIVE")
    if not resume:
        db.execute("CREATE TABLE run (identity TEXT, completed INTEGER, count INTEGER)")
        db.execute("CREATE TABLE attempts (id INTEGER PRIMARY KEY, state TEXT)")
        db.execute("CREATE TABLE samples (ordinal INTEGER PRIMARY KEY, report BLOB)")
        db.execute("INSERT INTO run VALUES (?,0,0)", (key,))
    rows = db.execute("SELECT identity,completed,count,rowid FROM run").fetchmany(2)
    if len(rows) != 1:
        raise ReplayError("CHECKPOINT_CONFLICT")
    row = rows[0]
    if row[0] != key:
        raise ReplayError("REQUEST_CONFLICT")
    if row[1]:
        raise ReplayError("ALREADY_COMPLETE")
    reports: list[bytes] = []
    for i, (ordinal, report) in enumerate(db.execute("SELECT ordinal,report FROM samples ORDER BY ordinal")):
        if (
            i >= len(inputs)
            or ordinal != i
            or type(report) is not bytes
            or sha256(report).hexdigest() != inputs[i].expected_sha256
        ):
            raise ReplayError("CHECKPOINT_CONFLICT")
        reports.append(report)
    reused = len(reports)
    if row[2] != reused:
        raise ReplayError("CHECKPOINT_CONFLICT")
    db.execute("UPDATE attempts SET state='interrupted' WHERE state='running'")
    attempt = db.execute("INSERT INTO attempts(state) VALUES ('running')").lastrowid
    if attempt is None:
        raise ReplayError("INVALID_STATE")
    db.commit()
    for i in range(reused, len(inputs)):
        if cancelled is not None and cancelled():
            db.execute("UPDATE attempts SET state='cancelled' WHERE id=?", (attempt,))
            db.commit()
            return Replay(False, attempt, reused, tuple(reports))
        item = inputs[i]
        report = encode_report(profile_report(item.payload, dry_run=False))
        if sha256(report).hexdigest() != item.expected_sha256:
            raise ReplayError("REPLAY_MISMATCH")
        db.execute("INSERT INTO samples VALUES (?,?)", (i, report))
        db.execute("UPDATE run SET count=? WHERE rowid=?", (i + 1, row[3]))
        db.commit()
        reports.append(report)
    db.execute("UPDATE run SET completed=1 WHERE rowid=?", (row[3],))
    db.execute("UPDATE attempts SET state='completed' WHERE id=?", (attempt,))
    db.commit()
    return Replay(True, attempt, reused, tuple(reports))


def replay_profiles(
    root: Path,
    archives: tuple[Archive, ...],
    database: Path,
    *,
    code_revision: str,
    resume: bool = False,
    cancelled: Callable[[], bool] | None = None,
) -> Replay:
    """Run or explicitly resume a small, ordered profile scenario catalogue.

    Parameters
    ----------
    root, archives
        Trusted local export root and one to sixteen pinned exports from
        the same project snapshot with distinct scenario revisions.
    database
        Unique trusted local SQLite path for this run. No network shares.
    code_revision
        Exact lowercase Git SHA of the replay engine.
    resume
        Permit reuse only of verified checkpoints from an incomplete run.
    cancelled
        Cooperative cancellation callback evaluated between scenarios.

    Returns
    -------
    Replay
        Complete or cancelled status and checked profile reports. Each
        report must match its archived counterpart byte for byte by digest.
    """
    if (
        type(resume) is not bool
        or type(archives) is not tuple
        or not 1 <= len(archives) <= 16
        or any(type(a) is not Archive for a in archives)
    ):
        raise ReplayError("INVALID_REQUEST")
    if (
        type(code_revision) is not str
        or len(code_revision) != 40
        or any(c not in "0123456789abcdef" for c in code_revision)
    ):
        raise ReplayError("INVALID_REVISION")
    inputs = tuple(restore_profile(root, a) for a in archives)
    if len({i.request.snapshot for i in inputs}) != 1 or len({i.request.scenario for i in inputs}) != len(inputs):
        raise ReplayError("INVALID_SCENARIOS")
    key = sha256(
        encode_report(
            {
                "v": 1,
                "engine": code_revision,
                "platform": sys.platform,
                "python": sys.version,
                "sqlite": sqlite3.sqlite_version,
                "sources": [a.manifest_sha256 for a in archives],
            }
        )
    ).hexdigest()
    try:
        if resume:
            if database.is_symlink() or not database.is_file():
                raise ReplayError("MISSING_RUN")
        else:
            database.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
            return _execute(db, key, inputs, resume, cancelled)
    except InterruptedError:
        raise
    except FileExistsError:
        raise ReplayError("RUN_CONFLICT") from None
    except OSError, sqlite3.Error:
        raise ReplayError("BUSY_OR_INVALID_STORE") from None
