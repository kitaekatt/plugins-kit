"""Keep bulky worktree history out of the files that every maintenance pass reads.

Trigger: maintenance and status must stay fast when the journal and terminal records
hold megabytes of evidence. Run: uv run --extra dev pytest tests/git-kit/test_worktree_history.py
"""

import json
import os

from test_worktree_lifecycle import lifecycle, write_json  # noqa: F401

import worktree_history as history


def _evidence(count: int) -> dict:
    return {"safe": True, "at": 1.0, "blockers": [], "reproducible": [f"out/{n}" for n in range(count)]}


def _seed(obj) -> dict:
    obj.initialize()
    records = {
        "w-0001": {"id": "w-0001", "state": "removed", "path": "/gone/1", "safety": _evidence(50), "discard": {"files": ["a", "b"]}},
        "w-0002": {"id": "w-0002", "state": "retired-duplicate", "path": "/gone/2", "safety": _evidence(50)},
        "w-0003": {"id": "w-0003", "state": "parked", "path": "/kept/3", "safety": _evidence(50)},
    }
    for record in records.values():
        write_json(obj.record_file(record["id"]), record)
    journal = {"version": 1, "remote": obj.url, "phase": "complete", "candidates": [
        {"id": rid, "path": r["path"], "phase": r["state"], "safety": r["safety"]} for rid, r in records.items()]}
    write_json(obj.state / "migration.json", journal)
    return records


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_compaction_archives_history_and_keeps_live_evidence(lifecycle):
    obj = lifecycle
    records = _seed(obj)
    original_journal = _read(obj.state / "migration.json")

    result = history.compact_history(obj)

    assert result == {"journal_archived": True, "records_archived": ["w-0001", "w-0002"]}
    journal = _read(obj.state / "migration.json")
    assert all("safety" not in row for row in journal["candidates"])
    assert [row["phase"] for row in journal["candidates"]] == ["removed", "retired-duplicate", "parked"]
    archives = list((obj.state / "migration-history").glob("*.json"))
    assert len(archives) == 1 and _read(archives[0]) == original_journal
    removed = obj.get("w-0001")
    assert removed["safety"]["reproducible_count"] == 50 and "reproducible" not in removed["safety"]
    assert removed["discard"] == {"files_count": 2}
    assert _read(obj.state / "records-history" / "w-0001.json") == records["w-0001"]
    assert obj.get("w-0003") == records["w-0003"]
    assert not (obj.state / "records-history" / "w-0003.json").exists()

    before = {path: path.stat().st_mtime_ns for path in obj.state.rglob("*.json")}
    assert history.compact_history(obj) == {"journal_archived": False, "records_archived": []}
    assert {path: path.stat().st_mtime_ns for path in obj.state.rglob("*.json")} == before


def test_compaction_leaves_cut_text_alone_on_a_later_pass(lifecycle):
    # Live failure: a cut text is longer than the limit, so each pass cut it again and
    # tried to archive the slim record over the full one.
    obj = lifecycle
    _seed(obj)
    full = obj.get("w-0001")
    full["discard"] = {"proposal": {"tracked_status": " M file\n" * 200}}
    write_json(obj.record_file("w-0001"), full)
    history.compact_history(obj)
    slim = obj.get("w-0001")

    assert history.compact_history(obj) == {"journal_archived": False, "records_archived": []}
    assert obj.get("w-0001") == slim
    assert _read(obj.state / "records-history" / "w-0001.json") == full


def test_compaction_refuses_to_replace_a_different_archive(lifecycle):
    obj = lifecycle
    _seed(obj)
    write_json(obj.state / "records-history" / "w-0001.json", {"id": "w-0001", "other": True})
    try:
        history.compact_history(obj)
    except ValueError as exc:
        assert "w-0001" in str(exc)
    else:
        raise AssertionError("a different archive must not be replaced")
    assert obj.get("w-0001")["safety"]["reproducible"]


def test_get_reads_only_the_requested_record(lifecycle):
    obj = lifecycle
    _seed(obj)
    (obj.record_file("w-0002")).write_text("{not json", encoding="utf-8")
    assert obj.get("w-0003")["state"] == "parked"
    os.remove(obj.record_file("w-0003"))
    try:
        obj.get("w-0003")
    except ValueError as exc:
        assert "w-0003" in str(exc)
    else:
        raise AssertionError("a missing record must raise")
