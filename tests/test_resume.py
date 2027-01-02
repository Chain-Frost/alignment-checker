"""Restart controls for pinned profile catalogues."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import cast

import pytest
from test_result_export import request_data as request_data

from alignment_checker.profile_io import Record, encode_report
from alignment_checker.result_export import ExportRequest, publish_export
from alignment_checker.resume import Archive, ReplayError, replay_profiles, restore_profile

CODE = "a" * 40


def _archives(root: Path, request: ExportRequest) -> tuple[Archive, ...]:
    archives: list[Archive] = []
    for name in ("one", "two"):
        source = request.sources[0]
        raw = cast(Record, json.loads(source.data))
        raw["scenario"] = {"entity": "scenario", "revision": name}
        payload = encode_report(raw)
        updated = replace(
            source, ref=replace(source.ref, revision_id=name), data=payload, sha256=sha256(payload).hexdigest()
        )
        path = publish_export(
            root, name, replace(request, scenario=replace(request.scenario, revision_id=name), sources=(updated,))
        )
        archives.append(Archive(name, sha256(path.read_bytes()).hexdigest()))
    return tuple(archives)


def test_resume(tmp_path: Path, request_data: ExportRequest) -> None:
    """Resume the missing suffix, preserving verified bytes and attempt history."""
    archives = _archives(tmp_path, request_data)
    db = tmp_path / "run.sqlite"
    request = restore_profile(tmp_path, archives[0]).request
    assert request.scenario.revision_id == "one"
    assert request.profile.elements[0].z_start_m == 11
    checks = iter((False, True))
    result = replay_profiles(tmp_path, archives, db, code_revision=CODE, cancelled=lambda: next(checks))
    assert not result.complete
    assert len(result.reports) == 1
    with pytest.raises(ReplayError, match="REQUEST_CONFLICT"):
        replay_profiles(tmp_path, archives[::-1], db, code_revision=CODE, resume=True)
    with pytest.raises(ReplayError, match="REQUEST_CONFLICT"):
        replay_profiles(tmp_path, archives, db, code_revision="b" * 40, resume=True)
    done = replay_profiles(tmp_path, archives, db, code_revision=CODE, resume=True)
    assert done.complete
    assert (done.attempt, done.reused) == (2, 1)
    assert done.reports == tuple((tmp_path / a.run_id / "profile.json").read_bytes() for a in archives)
    with pytest.raises(ReplayError, match="ALREADY_COMPLETE"):
        replay_profiles(tmp_path, archives, db, code_revision=CODE, resume=True)
    with pytest.raises(ReplayError, match="RUN_CONFLICT"):
        replay_profiles(tmp_path, archives, db, code_revision=CODE)


def test_interrupt(tmp_path: Path, request_data: ExportRequest) -> None:
    """An abandoned attempt releases its lock. A live one cannot be stolen."""
    archives = _archives(tmp_path, request_data)
    db = tmp_path / "run.sqlite"
    counter = 0

    def interrupt() -> bool:
        nonlocal counter
        counter += 1
        if counter == 1:
            return False
        with pytest.raises(ReplayError, match="BUSY_OR_INVALID_STORE"):
            replay_profiles(tmp_path, archives, db, code_revision=CODE, resume=True)
        raise InterruptedError

    with pytest.raises(InterruptedError):
        replay_profiles(tmp_path, archives, db, code_revision=CODE, cancelled=interrupt)
    done = replay_profiles(tmp_path, archives, db, code_revision=CODE, resume=True)
    assert done.reused == 1
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT state FROM attempts ORDER BY id").fetchall() == [("interrupted",), ("completed",)]


@pytest.mark.parametrize(
    "damage",
    ["INSERT INTO run SELECT * FROM run", "DELETE FROM run", "DELETE FROM samples", "UPDATE samples SET report=x'00'"],
)
def test_damage(tmp_path: Path, request_data: ExportRequest, damage: str) -> None:
    """No completion after a modified or missing checkpoint."""
    archives = _archives(tmp_path, request_data)
    db = tmp_path / "run.sqlite"
    calls = iter((False, True))
    replay_profiles(tmp_path, archives, db, code_revision=CODE, cancelled=lambda: next(calls))
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(damage)
        conn.commit()
    with pytest.raises(ReplayError, match="CHECKPOINT_CONFLICT"):
        replay_profiles(tmp_path, archives, db, code_revision=CODE, resume=True)
    with pytest.raises(ReplayError, match="MANIFEST_CONFLICT"):
        restore_profile(tmp_path, replace(archives[0], manifest_sha256="0" * 64))
