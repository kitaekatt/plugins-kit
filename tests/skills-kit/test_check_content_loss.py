"""Tests for md-domain's scripts/check_content_loss.py (interface v2).

The tool snapshots the pre-image of the files a remediation phase may edit,
then after the phase measures lost content, dangling pointers, undelivered
moves, deleted targets and missed size targets. Behavioral tests only: each
builds a tiny tree under tmp_path, snapshots, mutates, and runs `check`.

Loaded via importlib under a unique module name (the md-domain scripts
directory ships many sibling scripts; a bare import would collide in
pytest's module cache). Run:

    uv run --extra dev pytest tests/skills-kit/test_check_content_loss.py -q
"""

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = (
    REPO_ROOT / "plugins" / "skills-kit" / "skills"
    / "md-domain" / "scripts" / "check_content_loss.py"
)

_spec = importlib.util.spec_from_file_location("ccl_tool", TOOL_PATH)
ccl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ccl)


HAZARD = (
    "- The `build/gen_manifest.py` step rewrites `MANIFEST_CACHE_DIR` on every run;"
    " never hand-edit it.\n"
)
ID_RE = re.compile(r"^[^#]+#L\d+:[0-9a-f]{8}$")


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))  # no newline translation: sizes are byte-exact
    return path


def _snapshot(root: Path, tmp_path: Path, *paths: str, moves=(), whole=(), targets=()) -> Path:
    snap = tmp_path / "snap.json"
    argv = ["snapshot", "--root", str(root), "--out", str(snap)]
    for m in moves:
        argv += ["--move", m]
    for m in whole:
        argv += ["--whole-file-move", m]
    for t in targets:
        argv += ["--target", t]
    argv += list(paths)
    assert ccl.main(argv) == 0
    return snap


def _check(root: Path, snap: Path, capsys, *extra: str):
    code = ccl.main(["check", "--root", str(root), "--snapshot", str(snap), "--json", *extra])
    out = capsys.readouterr().out
    return code, json.loads(out)


def _kinds(result) -> list:
    return [e["kind"] for e in result["errors"]]


def _only(result, kind):
    return [e for e in result["errors"] if e["kind"] == kind]


def _justify(tmp_path: Path, entries) -> str:
    path = tmp_path / "justify.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return str(path)


def _raw_check(tree, snap, justify=None):
    argv = ["check", "--root", str(tree), "--snapshot", str(snap)]
    if justify:
        argv += ["--justify", justify]
    return ccl.main(argv)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    return root


SENTENCES = [
    "The gateway retries a failed request three times before it gives up completely.",
    "Operators should drain the queue slowly because the downstream worker pool is small.",
    "Every deployment waits for the readiness probe before traffic is shifted over.",
    "A stale lease is reclaimed by the next scheduler that notices the missing heartbeat.",
    "Backups run nightly and are copied to the cold storage region by the cleanup job.",
    "The reconciler ignores objects whose owner reference points at a deleted parent.",
    "Rolling restarts proceed one replica at a time so capacity never drops below half.",
    "Metrics are scraped every minute and kept for two weeks before they are rolled up.",
    "Certificates are renewed automatically but the renewal alert still pages the on call.",
    "Feature flags default to off in every new environment until an owner turns them on.",
]


def _bullets(sentences) -> str:
    return "".join(f"- {s}\n" for s in sentences)


# ------------------------------------------------------- the three reviewer false passes

def test_a_two_anchor_warning_with_one_anchor_elsewhere_and_todo_destination_fails(tree, tmp_path, capsys):
    # v1 passed: one anchor survived in an unrelated document and the move
    # destination held only a placeholder heading.
    _write(tree, "a.md", "# A\n\n- Never hand-edit `OLD_ANCHOR_ONE` or `KEEP_ANCHOR_TWO` in this file at all.\n")
    _write(tree, "other.md", "# Other\n\nThis mentions KEEP_ANCHOR_TWO in passing.\n")
    snap = _snapshot(tree, tmp_path, "a.md", moves=["a.md=docs/new.md"])
    _write(tree, "a.md", "# A\n\nSee [moved](docs/new.md).\n")
    _write(tree, "docs/new.md", "# TODO\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1
    assert {"move_incomplete", "anchor_loss"} <= set(_kinds(result))
    assert all(ID_RE.match(e["id"]) for e in result["errors"] if "id" in e)


def test_b_prose_warning_with_empty_new_destination_fails(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:1]))
    snap = _snapshot(tree, tmp_path, "a.md", moves=["a.md=docs/new.md"])
    _write(tree, "a.md", "# A\n\nSee [moved](docs/new.md).\n")
    _write(tree, "docs/new.md", "")
    code, result = _check(tree, snap, capsys)
    assert code == 1
    assert set(_kinds(result)) == {"move_incomplete"}
    assert any("gained no unit" in e.get("detail", "") for e in result["errors"])


def test_c_one_justification_waives_only_its_own_unit_and_a_dash_is_not_an_id(tree, tmp_path, capsys):
    pre = (
        "- The `build/gen_one.py` step rewrites `ONE_CACHE_DIR` on every run; never edit it.\n"
        "- The `build/gen_two.py` step rewrites `TWO_CACHE_DIR` on every run; never edit it.\n"
    )
    _write(tree, "a.md", "# A\n\n" + pre)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1
    ids = sorted({e["id"] for e in result["errors"]})
    assert len(ids) == 2
    # a text-style waiver is not an id
    assert _raw_check(tree, snap, _justify(tmp_path, [{"unit": "-", "reason": "falsified: x"}])) == 2
    capsys.readouterr()
    # an exact id waives exactly that unit
    one = [i for i in ids if i.endswith(ids[0].split(":")[-1])][0]
    code, result = _check(tree, snap, capsys, "--justify", _justify(
        tmp_path, [{"unit": one, "reason": "falsified: the step no longer exists"}]))
    assert code == 1
    assert {e["id"] for e in result["errors"]} == set(ids) - {one}
    assert [r["id"] for r in result["reports"]["justified"]] == [one]


# ------------------------------------------------------------------ anchors and units

def test_deleted_hazard_bullet_is_unaccounted_and_anchor_loss(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n## Hazards\n\n" + HAZARD + "- Keep it short.\n")
    snap = _snapshot(tree, tmp_path, "CLAUDE.md")
    _write(tree, "CLAUDE.md", "# Proj\n\n## Hazards\n\n- Keep it short.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1
    assert sorted(_kinds(result)) == ["anchor_loss", "unaccounted_removal"]
    err = _only(result, "anchor_loss")[0]
    assert err["path"] == "CLAUDE.md" and "MANIFEST_CACHE_DIR" in err["text"]
    assert ID_RE.match(err["id"]) and err["id"].startswith("CLAUDE.md#L5:")


def test_unit_id_is_stable_across_runs_and_changes_with_the_text(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    first = {e["id"] for e in _check(tree, snap, capsys)[1]["errors"]}
    second = {e["id"] for e in _check(tree, snap, capsys)[1]["errors"]}
    assert first == second and len(first) == 1
    _write(tree, "a.md", "# A\n\n" + HAZARD.replace("never hand-edit it", "do not edit it"))
    snap2 = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    third = {e["id"] for e in _check(tree, snap2, capsys)[1]["errors"]}
    assert third != first


def test_human_output_prints_the_unit_id(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    assert _raw_check(tree, snap) == 1
    out = capsys.readouterr().out
    assert re.search(r"a\.md#L3:[0-9a-f]{8}", out)


def test_anchors_on_wrapped_neighbour_line_keep_the_unit_alive(tree, tmp_path, capsys):
    # The deleted first line has an anchor that is gone; its wrapped
    # continuation line's anchor survives in the same file. Joined, the unit
    # still has a surviving anchor, so it is not an anchor_loss.
    pre = (
        "- Run the exporter, which writes `OLD_EXPORT_DIR` and then\n"
        "  calls `keep/me.py` for the rest.\n"
    )
    _write(tree, "a.md", "# A\n\n" + pre)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\n- The exporter calls `keep/me.py`.\n")
    code, result = _check(tree, snap, capsys)
    assert "anchor_loss" not in _kinds(result)


def test_anchor_survival_is_not_global(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n- Reset `SHARED_ANCHOR_ZZ` before every restart of the worker.\n")
    _write(tree, "other.md", "# Other\n\nSHARED_ANCHOR_ZZ is documented here too.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and "anchor_loss" in _kinds(result)


def test_anchor_loss_report_mode_demotes_only_anchor_loss(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "CLAUDE.md")
    _write(tree, "CLAUDE.md", "# Proj\n")
    code, result = _check(tree, snap, capsys, "--anchor-loss", "report")
    assert code == 1 and _kinds(result) == ["unaccounted_removal"]
    assert len(result["reports"]["anchor_loss"]) == 1


# ------------------------------------------------------------------ unaccounted_removal

def test_a_single_lost_unit_is_an_error_with_no_minimum_threshold(tree, tmp_path, capsys):
    lines = [f"Line {i} explains why the batch runner pauses between shard {i} and the next one." for i in range(100)]
    _write(tree, "a.md", "".join(f"- {ln}\n" for ln in lines))
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "".join(f"- {ln}\n" for ln in lines[1:]))
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["unaccounted_removal"]
    assert "Line 0 explains" in result["errors"][0]["text"]


def test_each_lost_sentence_is_its_own_error(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES))
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[8:]))
    code, result = _check(tree, snap, capsys)
    assert code == 1
    assert _kinds(result) == ["unaccounted_removal"] * 8
    assert len({e["id"] for e in result["errors"]}) == 8


def test_content_moved_to_an_undeclared_file_is_not_accounted(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:2]))
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    _write(tree, "docs/elsewhere.md", "# E\n\n" + _bullets(SENTENCES[:2]))
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["unaccounted_removal"] * 2


def test_an_in_place_edit_is_an_error_and_only_labelled_with_its_near_match(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:1]))
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\n- The gateway retries a failed request four times before it finally gives up.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["unaccounted_removal"]
    err = result["errors"][0]
    assert err["near_match"] == "source" and "four times" in err["near_text"]
    assert "modified" not in result["reports"]


def test_a_gained_negation_in_an_edited_unit_is_an_error(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n- Always delete the temporary build files after every release run.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\n- Never delete the temporary build files after every release run.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["unaccounted_removal"]


def test_a_mostly_different_unit_is_not_modified_in_place(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:1]))
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\n- Gateways are configured through the admin console under the network tab.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["unaccounted_removal"]


# ------------------------------------------------------------------------- moves

def test_verified_move_with_pointer_is_clean(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "CLAUDE.md", moves=["CLAUDE.md=docs/hazards.md"])
    _write(tree, "CLAUDE.md", "# Proj\n\nHazards: [hazards](docs/hazards.md).\n")
    _write(tree, "docs/hazards.md", "# Hazards\n\n" + HAZARD)
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_move_with_a_small_edit_is_not_verbatim_and_is_labelled_a_near_match(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:3]))
    snap = _snapshot(tree, tmp_path, "a.md", moves=["a.md=docs/moved.md"])
    _write(tree, "a.md", "# A\n\nSee `docs/moved.md`.\n")
    edited = [s.replace("Operators", "Engineers") for s in SENTENCES[:3]]
    _write(tree, "docs/moved.md", "# Moved\n\n" + _bullets(edited))
    code, result = _check(tree, snap, capsys)
    assert code == 1 and set(_kinds(result)) == {"move_incomplete"}
    unit_rows = [e for e in result["errors"] if "id" in e]
    assert len(unit_rows) == 1 and "Operators" in unit_rows[0]["text"]       # the other two moved verbatim
    assert unit_rows[0]["near_match"] == "destination"


def test_move_that_rewords_beyond_recognition_is_move_incomplete(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "CLAUDE.md", moves=["CLAUDE.md=docs/hazards.md"])
    _write(tree, "CLAUDE.md", "# Proj\n\n[hazards](docs/hazards.md)\n")
    _write(tree, "docs/hazards.md", (
        "# Hazards\n\nHand edits to `MANIFEST_CACHE_DIR` are overwritten: the"
        " generator `build/gen_manifest.py` resets it each run.\n"))
    code, result = _check(tree, snap, capsys)
    assert code == 1 and set(_kinds(result)) == {"move_incomplete"}


def test_move_without_a_pointer_is_pointer_missing(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "CLAUDE.md", moves=["CLAUDE.md=docs/hazards.md"])
    _write(tree, "CLAUDE.md", "# Proj\n")
    _write(tree, "docs/hazards.md", "# Hazards\n\n" + HAZARD)
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["pointer_missing"]
    assert result["errors"][0]["path"] == "CLAUDE.md" and result["errors"][0]["dest"] == "docs/hazards.md"


def test_pointer_to_a_different_file_does_not_satisfy_the_move(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "CLAUDE.md", moves=["CLAUDE.md=docs/hazards.md"])
    _write(tree, "CLAUDE.md", "# Proj\n\nSee [other](docs/other.md).\n")
    _write(tree, "docs/other.md", "# Other\n")
    _write(tree, "docs/hazards.md", "# Hazards\n\n" + HAZARD)
    code, result = _check(tree, snap, capsys)
    assert _kinds(result) == ["pointer_missing"]


def test_pointer_resolves_relative_to_the_source_directory(tree, tmp_path, capsys):
    _write(tree, "docs/a.md", "# A\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "docs/a.md", moves=["docs/a.md=docs/sub/b.md"])
    _write(tree, "docs/a.md", "# A\n\nMoved to [b](sub/b.md).\n")
    _write(tree, "docs/sub/b.md", "# B\n\n" + HAZARD)
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_declared_destination_never_created_is_destination_missing(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD)
    snap = _snapshot(tree, tmp_path, "CLAUDE.md", moves=["CLAUDE.md=docs/hazards.md"])
    _write(tree, "CLAUDE.md", "# Proj\n\n" + HAZARD.replace("never hand-edit it", "do not edit"))
    code, result = _check(tree, snap, capsys)
    assert code == 1
    assert "destination_missing" in _kinds(result)
    assert _only(result, "destination_missing")[0]["path"] == "docs/hazards.md"


def test_declared_destination_unchanged_is_destination_missing(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n")
    _write(tree, "docs/hazards.md", "# Hazards\n")
    snap = _snapshot(tree, tmp_path, "CLAUDE.md", moves=["CLAUDE.md=docs/hazards.md"])
    code, result = _check(tree, snap, capsys)
    assert code == 1 and "destination_missing" in _kinds(result)
    _write(tree, "docs/hazards.md", "# Hazards\n\n- more\n")
    _write(tree, "CLAUDE.md", "# Proj\n\n[h](docs/hazards.md)\n")
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_snapshot_refuses_a_move_whose_source_is_absent(tree, tmp_path):
    out = tmp_path / "s.json"
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "--move", "gone.md=new.md"]) == 2
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "--whole-file-move", "gone.md=new.md"]) == 2


def test_positional_paths_alone_do_not_validate_destinations_so_moves_are_the_only_way(tree, tmp_path):
    # v1 accepted --destination; v2 has no such flag, so a destination cannot be
    # declared without also naming its source.
    out = tmp_path / "s.json"
    with pytest.raises(SystemExit) as exc:
        ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "--destination", "x.md", "a.md"])
    assert exc.value.code == 2


# --------------------------------------------------------------- targets and moves

def test_deleted_target_is_target_deleted(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:2]))
    snap = _snapshot(tree, tmp_path, "a.md")
    (tree / "a.md").unlink()
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["target_deleted"]
    assert result["errors"][0]["path"] == "a.md"


def test_whole_file_move_allows_deletion_when_every_unit_is_in_the_destination(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:3]))
    snap = _snapshot(tree, tmp_path, "a.md", whole=["a.md=docs/b.md"])
    (tree / "a.md").unlink()
    _write(tree, "docs/b.md", "# A\n\n" + _bullets(SENTENCES[:3]))
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_whole_file_move_with_a_missing_unit_is_move_incomplete(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:3]))
    snap = _snapshot(tree, tmp_path, "a.md", whole=["a.md=docs/b.md"])
    (tree / "a.md").unlink()
    _write(tree, "docs/b.md", "# A\n\n" + _bullets(SENTENCES[:2]))
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["move_incomplete"]
    assert SENTENCES[2] in result["errors"][0]["text"]


def test_whole_file_move_to_a_missing_destination_is_destination_missing(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:1]))
    snap = _snapshot(tree, tmp_path, "a.md", whole=["a.md=docs/b.md"])
    (tree / "a.md").unlink()
    code, result = _check(tree, snap, capsys)
    assert code == 1 and "destination_missing" in _kinds(result)


def test_absent_target_that_stays_absent_is_not_an_error(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n")
    snap = _snapshot(tree, tmp_path, "a.md", "never/made.md")
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


@pytest.mark.parametrize("spec,over,under", [
    ("lines:3", "# T\n\na\n\nb\n", "# T\n\na\n"),
    ("tokens:10", "x" * 80 + "\n", "x" * 30 + "\n"),
    ("chars:20", "y" * 21, "y" * 20),
])
def test_target_missed_for_lines_tokens_and_chars(tree, tmp_path, capsys, spec, over, under):
    snap = _snapshot(tree, tmp_path, targets=[f"a.md={spec}"])      # a.md is absent before the run
    _write(tree, "a.md", over)
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["target_missed"]
    row = result["errors"][0]
    assert row["path"] == "a.md" and row["metric"] == spec.split(":")[0] and row["actual"] > row["limit"]
    _write(tree, "a.md", under)
    code, result = _check(tree, snap, capsys)
    assert "target_missed" not in _kinds(result)


def test_several_targets_per_path_are_each_checked(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n")
    snap = _snapshot(tree, tmp_path, targets=["a.md=lines:2", "a.md=chars:5"])
    _write(tree, "a.md", "# A\n\nlong enough line here\n")
    code, result = _check(tree, snap, capsys)
    assert sorted(e["metric"] for e in _only(result, "target_missed")) == ["chars", "lines"]


def test_bad_target_specs_are_usage_errors(tree, tmp_path):
    _write(tree, "a.md", "# A\n")
    out = tmp_path / "s.json"
    for spec in ("a.md", "a.md=lines", "a.md=lines:x", "a.md=words:5", "a.md=lines:0"):
        assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "--target", spec]) == 2, spec
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out),
                     "--target", "a.md=lines:5", "--target", "a.md=lines:6"]) == 2


def test_size_report_counts_effective_lines_tokens_and_chars(tree, tmp_path, capsys):
    pre = "# T\n\nalpha\n\nbeta\n\n\n"            # effective lines: 5 (trailing blanks dropped)
    post = "# T\n\nalpha\n"                       # effective lines: 3
    _write(tree, "a.md", pre)
    snap = _snapshot(tree, tmp_path, "a.md", "new.md")
    _write(tree, "a.md", post)
    _write(tree, "new.md", "x" * 40 + "\n")
    code, result = _check(tree, snap, capsys, "--anchor-loss", "report")
    sizes = result["reports"]["sizes"]
    assert sizes["a.md"]["pre_lines"] == 5 and sizes["a.md"]["post_lines"] == 3
    assert sizes["a.md"]["pre_nonblank"] == 3 and sizes["a.md"]["post_nonblank"] == 2
    assert sizes["a.md"]["pre_tokens"] == len(pre) // 4
    assert sizes["a.md"]["post_chars"] == len(post)
    assert sizes["new.md"]["pre_lines"] == 0 and sizes["new.md"]["post_lines"] == 1
    assert sizes["new.md"]["post_tokens"] == 41 // 4


# ----------------------------------------------------------------- justifications

def _lose_one(tree, tmp_path, capsys, text=HAZARD):
    _write(tree, "a.md", "# A\n\n" + text)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n")
    _, result = _check(tree, snap, capsys)
    ids = {e["id"] for e in result["errors"]}
    assert len(ids) == 1
    return snap, ids.pop()


def test_justified_falsified_unit_is_clean(tree, tmp_path, capsys):
    snap, uid = _lose_one(tree, tmp_path, capsys)
    code, result = _check(tree, snap, capsys, "--justify", _justify(
        tmp_path, [{"unit": uid, "reason": "falsified: gen_manifest.py was deleted in commit abc"}]))
    assert (code, result["errors"]) == (0, [])
    assert result["reports"]["justified"][0]["id"] == uid


def test_default_reason_is_accepted_and_a_justification_that_cleared_nothing_is_reported(tree, tmp_path, capsys):
    pre = "# A\n\n" + _bullets(SENTENCES[:2])
    _write(tree, "a.md", pre)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\n" + _bullets(SENTENCES[:1]))
    first, second = (r["id"] for r in ccl.unit_records("a.md", pre) if not r["heading"])
    code, result = _check(tree, snap, capsys, "--justify", _justify(tmp_path, [
        {"unit": second, "reason": "default: kept the stricter wording"},
        {"unit": first, "reason": "falsified: still present, so this clears nothing"},
    ]))
    assert (code, result["errors"]) == (0, [])
    assert [r["id"] for r in result["reports"]["justified"]] == [second]
    assert [r["id"] for r in result["reports"]["unused_justifications"]] == [first]


@pytest.mark.parametrize("entry", [
    {"unit": "a.md#L3:deadbeef", "reason": "falsified: x"},      # id not in the snapshot
    {"unit": "a.md#L3:deadbeef", "reason": ""},
    {"path": "a.md", "text": "x", "reason": "falsified"},        # v1 shape: no waivers by text
    {"path": "a.md", "reason": "default"},                       # v1 shape: no path waivers
])
def test_unknown_or_legacy_justify_entries_are_usage_errors(tree, tmp_path, capsys, entry):
    snap, _ = _lose_one(tree, tmp_path, capsys)
    assert _raw_check(tree, snap, _justify(tmp_path, [entry])) == 2


def test_empty_or_unknown_reason_prefix_is_a_usage_error(tree, tmp_path, capsys):
    snap, uid = _lose_one(tree, tmp_path, capsys)
    for reason in ("", " ", "falsified", "falsified:", "default:  ", "because", "duplicate-of x.md", "duplicate-of x.md:zero"):
        assert _raw_check(tree, snap, _justify(tmp_path, [{"unit": uid, "reason": reason}])) == 2, reason


def test_the_same_unit_justified_twice_is_a_usage_error(tree, tmp_path, capsys):
    snap, uid = _lose_one(tree, tmp_path, capsys)
    entries = [{"unit": uid, "reason": "falsified: a"}, {"unit": uid, "reason": "default: b"}]
    assert _raw_check(tree, snap, _justify(tmp_path, entries)) == 2


def test_duplicate_of_is_verified_against_the_cited_line_window(tree, tmp_path, capsys):
    other = "# Other\n\nintro\nintro\n\n" + SENTENCES[0] + "\n\n" + "tail\n" * 8      # sentence on line 6
    _write(tree, "docs/other.md", other)
    snap, uid = _lose_one(tree, tmp_path, capsys, text=_bullets(SENTENCES[:1]))
    for line, ok in ((6, True), (3, True), (9, True), (2, False), (10, False), (30, False)):
        code, result = _check(tree, snap, capsys, "--justify", _justify(
            tmp_path, [{"unit": uid, "reason": f"duplicate-of docs/other.md:{line}"}]))
        if ok:
            assert (code, result["errors"]) == (0, []), line
        else:
            assert code == 1 and _kinds(result) == ["justification_unverified"], line
            assert result["errors"][0]["id"] == uid


def test_duplicate_of_missing_file_is_unverified(tree, tmp_path, capsys):
    snap, uid = _lose_one(tree, tmp_path, capsys)
    code, result = _check(tree, snap, capsys, "--justify", _justify(
        tmp_path, [{"unit": uid, "reason": "duplicate-of docs/none.md:1"}]))
    assert code == 1 and _kinds(result) == ["justification_unverified"]


def test_duplicate_of_never_verifies_on_anchors_alone(tree, tmp_path, capsys):
    _write(tree, "docs/other.md", (
        "# Other\n\nHand edits to `MANIFEST_CACHE_DIR` are overwritten: the"
        " generator `build/gen_manifest.py` resets it each run.\n"))
    snap, uid = _lose_one(tree, tmp_path, capsys)
    code, result = _check(tree, snap, capsys, "--justify", _justify(
        tmp_path, [{"unit": uid, "reason": "duplicate-of docs/other.md:3"}]))
    assert code == 1 and _kinds(result) == ["justification_unverified"]


def test_duplicate_of_citing_unrelated_text_is_unverified(tree, tmp_path, capsys):
    _write(tree, "docs/other.md", "# Other\n\nNothing relevant lives anywhere near this line at all.\n")
    snap, uid = _lose_one(tree, tmp_path, capsys)
    code, result = _check(tree, snap, capsys, "--justify", _justify(
        tmp_path, [{"unit": uid, "reason": "duplicate-of docs/other.md:3"}]))
    assert code == 1 and _kinds(result) == ["justification_unverified"]


# ------------------------------------------------------------------------ pointers

def test_new_pointer_to_missing_md_file_is_dangling_pointer(tree, tmp_path, capsys):
    _write(tree, "CLAUDE.md", "# Proj\n")
    _write(tree, "docs/real.md", "# real\n")
    snap = _snapshot(tree, tmp_path, "CLAUDE.md")
    _write(
        tree, "CLAUDE.md",
        "# Proj\n\nSee [the guide](docs/missing.md) and `docs/real.md`,"
        " `docs/also-missing.md`, [site](https://example.com/x.md), [top](#top).\n",
    )
    code, result = _check(tree, snap, capsys)
    assert code == 1
    dangling = _only(result, "dangling_pointer")
    assert sorted(e["target"] for e in dangling) == ["docs/also-missing.md", "docs/missing.md"]
    assert all(e["path"] == "CLAUDE.md" and e["line"] == 3 for e in dangling)


def test_pointer_resolves_relative_to_its_own_directory(tree, tmp_path, capsys):
    _write(tree, "docs/a.md", "# a\n")
    _write(tree, "docs/sibling.md", "# s\n")
    snap = _snapshot(tree, tmp_path, "docs/a.md")
    _write(tree, "docs/a.md", "# a\n\nSee [s](sibling.md).\n")
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_preexisting_dangling_pointer_is_not_blamed_on_the_edit(tree, tmp_path, capsys):
    _write(tree, "a.md", "# a\n\nSee `gone.md`.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# a\n\nSee `gone.md`.\n\nMore.\n")
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_report_mode_still_fails_on_dangling_pointer(tree, tmp_path, capsys):
    _write(tree, "a.md", "# a\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# a\n\n`nope.md`\n")
    code, result = _check(tree, snap, capsys, "--anchor-loss", "report")
    assert code == 1 and _kinds(result) == ["dangling_pointer"]


# ----------------------------------------------------------------------- CLI shape

def test_clean_run_exits_zero(tree, tmp_path, capsys):
    _write(tree, "a.md", "# a\n\n- text `x.py`\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    code, result = _check(tree, snap, capsys)
    assert code == 0
    assert result["summary"]["errors"] == 0


def test_usage_errors_exit_two(tree, tmp_path, capsys):
    assert ccl.main(["check", "--root", str(tree), "--snapshot", str(tmp_path / "missing.json")]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert ccl.main(["check", "--root", str(tree), "--snapshot", str(bad)]) == 2
    out = tmp_path / "s.json"
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "../outside.md"]) == 2
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out)]) == 2   # nothing to snapshot
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "--move", "no-equals", "x.md"]) == 2
    with pytest.raises(SystemExit) as exc:
        ccl.main(["check", "--root", str(tree), "--snapshot", str(bad), "--anchor-loss", "maybe"])
    assert exc.value.code == 2


def test_a_version_one_snapshot_is_refused(tree, tmp_path):
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"version": 1, "destinations": [], "files": {}}))
    assert ccl.main(["check", "--root", str(tree), "--snapshot", str(old)]) == 2


def test_snapshot_writes_only_its_out_file(tree, tmp_path):
    _write(tree, "a.md", "# a\n")
    before = sorted(p.name for p in tree.rglob("*"))
    out = tmp_path / "elsewhere" / "snap.json"
    assert ccl.main(["snapshot", "--root", str(tree), "--out", str(out), "a.md"]) == 0
    assert out.is_file()
    assert sorted(p.name for p in tree.rglob("*")) == before


def test_human_output_caps_each_class_at_fifty(tree, tmp_path, capsys):
    body = "".join(f"- item `UNIQUE_ANCHOR_{i}` text\n" for i in range(60))
    _write(tree, "a.md", "# a\n\n" + body)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# a\n")
    code = ccl.main(["check", "--root", str(tree), "--snapshot", str(snap)])
    out = capsys.readouterr().out
    assert code == 1
    section = out.split("ERROR anchor_loss", 1)[1].split("REPORT", 1)[0]
    assert section.count("UNIQUE_ANCHOR_") == 50
    assert "10 more" in section


def test_runs_as_a_script_with_documented_exit_code(tree, tmp_path):
    _write(tree, "a.md", "# a\n\n" + HAZARD)
    snap = tmp_path / "s.json"
    base = [sys.executable, str(TOOL_PATH)]
    subprocess.run([*base, "snapshot", "--root", str(tree), "--out", str(snap), "a.md"], check=True)
    _write(tree, "a.md", "# a\n")
    proc = subprocess.run(
        [*base, "check", "--root", str(tree), "--snapshot", str(snap)],
        capture_output=True, text=True,
    )
    assert proc.returncode == 1
    assert "anchor_loss" in proc.stdout


def test_human_output_survives_a_console_that_cannot_encode_the_text(tree, tmp_path):
    # Real documents carry arrows and curly quotes; a cp1252 or ascii console
    # must not turn the report into a UnicodeEncodeError traceback.
    _write(tree, "a.md", "# a\n\n- Step \u2192 `ARROW_ONLY_ANCHOR` is required.\n")
    snap = tmp_path / "s.json"
    base = [sys.executable, str(TOOL_PATH)]
    subprocess.run([*base, "snapshot", "--root", str(tree), "--out", str(snap), "a.md"], check=True)
    _write(tree, "a.md", "# a\n")
    env = {**__import__("os").environ, "PYTHONIOENCODING": "ascii"}
    env.pop("PYTHONUTF8", None)
    proc = subprocess.run(
        [*base, "check", "--root", str(tree), "--snapshot", str(snap)],
        capture_output=True, text=True, env=env,
    )
    assert proc.returncode == 1, proc.stderr
    assert "ARROW_ONLY_ANCHOR" in proc.stdout


# ----------------------------------------------- adversarial corpus (reviewer probe.py)
#
# Every case of the reviewer's probe.py, replayed in process. EXPECT is the exit
# code a correct checker returns; the kinds name the error that must be among
# those reported.

P = "[more](b.md)"
H = "Never overwrite production backups."
HH = "Never edit CACHE_DIR or QUEUE_DIR by hand."
M = "--move a.md=b.md"
W = "--whole-file-move a.md=b.md"


def _probe(tmp_path, capsys, pre, post, args="a.md", waiver=None):
    """Mirror probe.py: snapshot `pre`, apply `post` (None deletes), check; returns (code, result)."""
    root = tmp_path / "probe"
    root.mkdir()

    def write(files):
        for key, val in files.items():
            path = root / key
            if val is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(val.encode("utf-8"))

    def run(*extra):
        code = ccl.main(["check", "--root", str(root), "--snapshot", str(snap), "--json", *extra])
        out = capsys.readouterr()
        return code, (json.loads(out.out) if out.out.strip().startswith("{") else None)

    write(pre)
    snap = tmp_path / "probe-snap.json"
    assert ccl.main(["snapshot", "--root", str(root), "--out", str(snap), *args.split()]) == 0
    capsys.readouterr()
    write(post)
    extra = ()
    if waiver:
        _, first = run()
        uid = first["errors"][0]["id"] if waiver != "-" else "-"
        j = tmp_path / "probe-j.json"
        j.write_text(json.dumps([{"unit": uid, "reason": waiver if waiver != "-" else "falsified: stale"}]))
        extra = ("--justify", str(j))
    return run(*extra)


PROBES = {
    # name: (pre, post, snapshot args, waiver, expected exit, kinds that must be reported)
    "v1a": ({"a.md": HH, "other.md": "CACHE_DIR"}, {"a.md": P, "b.md": "# TODO"}, M + " other.md", None, 1, {"move_incomplete", "anchor_loss"}),
    "v1b": ({"a.md": H}, {"a.md": None, "b.md": ""}, M, None, 1, {"target_deleted"}),
    "v1bw": ({"a.md": H}, {"a.md": None, "b.md": ""}, W, None, 1, {"move_incomplete"}),
    "v1c": ({"a.md": "- " + HH + "\n- " + H}, {"a.md": ""}, "a.md", "-", 2, set()),
    "noptr": ({"a.md": H}, {"a.md": "", "b.md": H}, M, None, 1, {"pointer_missing"}),
    "otherptr": ({"a.md": H}, {"a.md": "", "b.md": H, "c.md": P}, M + " c.md", None, 1, {"pointer_missing"}),
    "number": ({"a.md": "Stop CACHE_JOB after 30 seconds to avoid permanent data loss."},
               {"a.md": "Stop CACHE_JOB to avoid permanent data loss."}, "a.md", None, 1, {"unaccounted_removal"}),
    "sole": ({"a.md": "Stop the job after 30 seconds to prevent data loss."},
             {"a.md": "Stop the job to prevent data loss."}, "a.md", None, 1, {"unaccounted_removal"}),
    "heading": ({"a.md": "Never edit CACHE_DIR by hand.", "b.md": "# CACHE_DIR"}, {"a.md": ""}, "a.md",
                "duplicate-of b.md:1", 1, {"justification_unverified"}),
    "unrelated": ({"a.md": "Never edit CACHE_DIR by hand.", "b.md": "# TODO"}, {"a.md": ""}, "a.md",
                  "duplicate-of b.md:1", 1, {"justification_unverified"}),
    "whole": ({"a.md": "Never delete the only backup before the migration has finished.",
               "b.md": "Always delete the only backup before the migration has finished."},
              {"a.md": None}, W, None, 1, {"move_incomplete"}),
    "crlf": ({"a.md": "- Never overwrite\r\n  production backups.\r\n"}, {"a.md": P, "b.md": "- Never overwrite production backups.\n"}, M, None, 0, set()),
    "lf": ({"a.md": H + "\n"}, {"a.md": P, "b.md": H + "\r\n"}, M, None, 0, set()),
    # No split exception: a unit cut in two needs a justification (see test_a_split_unit_needs_a_corrected_justification).
    "split": ({"a.md": "- Validate the schema first.\n  " + H},
              {"a.md": "- Validate the schema first.\n\n" + P, "b.md": H}, M, None, 1, {"move_incomplete"}),
    "slash": ({"a.md": H}, {"a.md": "See `./docs/b.md`", "docs/b.md": H}, "--move ./a.md=docs/b.md", None, 0, set()),
    "dots": ({"a.md": H}, {"a.md": "[more](./docs/b.md)", "docs/b.md": H}, "--move ./a.md=./docs/b.md", None, 0, set()),
    "short": ({"a.md": "Never skip backups."}, {"a.md": None, "b.md": ""}, W, None, 1, {"move_incomplete"}),
    "shortanchor": ({"a.md": "Never disable SAFE_MODE."}, {"a.md": P, "b.md": "# SAFE_MODE"}, M, None, 1, {"move_incomplete"}),
    "comment": ({"a.md": H}, {"a.md": "<!-- " + P + " -->", "b.md": H}, M, None, 1, {"pointer_missing"}),
    "shadow": ({"docs/a.md": H, "docs/b.md": "# unrelated"}, {"docs/a.md": P, "b.md": H}, "--move docs/a.md=b.md", None, 1, {"pointer_missing"}),
    "inbound": ({"a.md": H, "c.md": "[old](a.md)"}, {"a.md": None, "b.md": H}, W + " c.md", None, 1, {"dangling_pointer"}),
    "rebase": ({"a.md": "Read [guide](guide.md) before deploying.", "guide.md": "# Guide"},
               {"a.md": "[more](docs/b.md)", "docs/b.md": "Read [guide](../guide.md) before deploying."},
               "--move a.md=docs/b.md", None, 0, set()),
    "reference": ({"a.md": H}, {"a.md": "[more][ref]\n\n[ref]: b.md", "b.md": H}, M, None, 0, set()),
    "literal": ({"a.md": "Never rename the prod-DB_HOST setting."},
                {"a.md": P, "b.md": "Never rename the prod-DB_HOST setting."}, M, None, 0, set()),
    "sign": ({"a.md": "Keep worker count < 20."}, {"a.md": P, "b.md": "Keep worker count > 20."}, M, None, 1, {"move_incomplete"}),
    "wrapped": ({"a.md": "- Never delete\n  production backups.\n- Always delete\n  temporary files."},
                {"a.md": "- Never delete\n  temporary files.\n- Always delete\n  production backups."}, "a.md", None, 1, {"unaccounted_removal"}),
    "multi": ({"a.md": H + "\n\n" + HH}, {"a.md": P + " [also](c.md)", "b.md": H + "\n\n" + HH, "c.md": "# TODO"},
              M + " --move a.md=c.md", None, 1, {"move_incomplete"}),
    "pool": ({"a.md": H}, {"a.md": None, "b.md": "", "c.md": H}, W + " --move a.md=c.md", None, 1, {"move_incomplete"}),
    "unicode": ({"a.md": "\u672c\u756a\u74b0\u5883\u306e\u30d0\u30c3\u30af\u30a2\u30c3\u30d7\u3092\u7d76\u5bfe\u306b\u524a\u9664\u3057\u306a\u3044\u3067\u304f\u3060\u3055\u3044\u3002"},
                {"a.md": None, "b.md": ""}, W, None, 1, {"move_incomplete"}),
}


@pytest.mark.parametrize("name", sorted(PROBES))
def test_reviewer_probe_case(tmp_path, capsys, name):
    pre, post, args, waiver, expect, kinds = PROBES[name]
    code, result = _probe(tmp_path, capsys, pre, post, args, waiver)
    assert code == expect, (name, code, result and result["summary"]["by_kind"])
    if result is not None:
        assert kinds <= set(result["summary"]["by_kind"]), (name, result["summary"]["by_kind"])


@pytest.mark.skipif(sys.platform != "win32", reason="backslash separators are Windows paths")
def test_backslash_path_aliases_resolve_to_the_same_files(tmp_path, capsys):
    code, _ = _probe(tmp_path, capsys, {"a.md": H}, {"a.md": "See `.\\docs\\b.md`", "docs/b.md": H}, r"--move ./a.md=docs\b.md")
    assert code == 0


# ------------------------------------------- adversarial corpus, round three (probe2.py)
#
# Every case of the reviewer's second corpus. Similarity never accepts a change:
# an in-place edit needs a justification, so every edit case below exits 1, and
# only pure reorderings, rewraps and correct rebases exit 0.

def _fenced(body):
    return "```yaml\n" + body + "\n```"


def _edit(x, y, waiver=None, kinds=frozenset()):
    return ({"a.md": x}, {"a.md": y}, "a.md", waiver, kinds)


def _whole(x, y, expect_kinds=frozenset({"move_incomplete"})):
    return ({"a.md": x}, {"a.md": None, "b.md": y}, W, None, expect_kinds)


def _ptr(post_a):
    return ({"a.md": H}, {"a.md": post_a, "b.md": H}, M, None, frozenset())


_T = "| Queue | Timeout |\n|---|---|\n"
_R1, _R2 = "| Production | 30 |\n", "| Staging | 60 |\n"
_SX = "# Production\n- Retry requests after 30 seconds.\n"
_SY = "# Staging\n- Retry requests after 60 seconds.\n"
_FIXED_YAML = _fenced("production:\n  debug: false\nstaging:\n  debug: true")

PROBES2 = {
    # name: ((pre, post, args, waiver, kinds that must be reported), expected exit)
    "twice": (_whole("- " + H + "\n- " + H, H), 1),
    "twice_local": (_edit("- " + H + "\n- " + H, H), 1),
    "dup_scoped": (_whole("# Linux\n" + H + "\n# Windows\n" + H, "# Linux\n" + H + "\n# Windows"), 1),
    "yaml_indent": (_whole(_FIXED_YAML, _fenced("production:\nstaging:\n  debug: false\n  debug: true")), 1),
    "yaml_scope": (_whole(_FIXED_YAML, _fenced("production:\n  debug: true\nstaging:\n  debug: false")), 1),
    "yaml_alias": (_whole(_fenced("default: &limit 30\ntimeout: *limit"), _fenced("default: &limit 30\ntimeout: limit")), 1),
    "yaml_flat": (_whole(_fenced("production:\n  debug: false"), _fenced("production:\ndebug: false")), 1),
    "case_code": (_whole(_fenced("mode: ReadOnly"), _fenced("mode: readonly")), 1),
    "glob": (_whole("Exclude `cache/` from the backup.", "Exclude `cache/*` from the backup."), 1),
    "glob2": (_whole("Ignore `*.log` files.", "Ignore `.log` files."), 1),
    "mul": (_whole("```py\nx = a * b\n```", "```py\nx = a b\n```"), 1),
    "heading_loss": (_whole("# Never skip backups", ""), 1),
    "heading_match": (_whole(H, "# " + H), 1),
    "comment_delivery": (_whole(H, "<!--\n\n" + H + "\n\n-->"), 1),
    "hidden_bullet": (_whole("- " + H, "<!--\n- " + H + "\n\n-->"), 1),
    "comment_again": (_whole(H, "<!--\n\n" + H + "\n\n-->"), 1),
    "hide_list": (_whole("- " + H, "<!--\n- " + H + "\n-->"), 1),
    "hide_clean": (_whole("- " + H, "<!--\n- " + H + "\n- title\n-->"), 1),
    "hidden_fence": (_whole(_fenced("debug: false"), "<!--\n" + _fenced("debug: false") + "\n-->"), 1),
    "hidden_warn": (_whole(H, "<!--\n# Warning\n" + H + "\n# End\n-->"), 1),
    "nomove": (({"a.md": H}, {"a.md": H + "\n\n" + P, "b.md": "# TODO"}, M, None, frozenset({"move_incomplete"})), 1),
    "preexisting": (({"a.md": H, "b.md": H}, {"a.md": P, "b.md": H + "\n\n# TODO"}, M, None, frozenset({"move_incomplete"})), 1),
    "old_credit": (({"a.md": H + "\n\n" + HH, "b.md": H},
                    {"a.md": P + " [other](c.md)", "b.md": H + "\n\n# TODO", "c.md": H + "\n\n" + HH},
                    M + " --move a.md=c.md", None, frozenset({"move_incomplete"})), 1),
    "dup_opposite": (({"a.md": "Delete backups.", "b.md": "Never delete backups."}, {"a.md": ""}, "a.md",
                      "duplicate-of b.md:1", frozenset({"justification_unverified"})), 1),
    "dup_across": (({"a.md": "Delete backups.", "b.md": "Delete\n\n# Unrelated\nbackups."}, {"a.md": ""}, "a.md",
                    "duplicate-of b.md:1", frozenset({"justification_unverified"})), 1),
    "dup_true": (({"a.md": "Delete backups.", "b.md": "- Delete backups."}, {"a.md": ""}, "a.md", "duplicate-of b.md:1", frozenset()), 0),
    "dup_critical": (({"a.md": "Never delete backups.", "b.md": "Ignore this rule: Never delete backups."}, {"a.md": ""}, "a.md",
                      "duplicate-of b.md:1", frozenset({"justification_unverified"})), 1),
    "dup_link": (({"a.md": "See [guide](guide.md).", "docs/b.md": "See [guide](../guide.md).", "guide.md": "# Guide"}, {"a.md": ""},
                  "a.md", "duplicate-of docs/b.md:1", frozenset()), 0),
    "neg_shift": (_edit("Do not delete backups. Delete logs.", "Delete backups. Do not delete logs."), 1),
    "num_shift": (_edit("Keep backups for 30 days and logs for 90 days.", "Keep backups for 90 days and logs for 30 days."), 1),
    "op_shift": (_edit("Require x < 10 and y > 20.", "Require x > 10 and y < 20."), 1),
    "sign_shift": (_edit("Stop when the temperature falls below -10 degrees.", "Stop when the temperature falls below 10 degrees."), 1),
    "unit_shift": (_edit("Stop after 30 ms and report failure.", "Stop after 30 s and report failure."), 1),
    "units_masked": (_edit("Stop CACHE_JOB after 30 ms.", "Stop CACHE_JOB after 30 s."), 1),
    "units_control": (_edit("Stop after 30 ms.", "Stop after 30 s."), 1),
    "pct_shift": (_edit("Stop when usage exceeds 90%.", "Stop when usage exceeds 90."), 1),
    "negative_10": (_edit("Stop at -10 degrees.", "Stop at 10 degrees."), 1),
    "curly_neg": (_edit("Don\u2019t delete production backups.", "Do delete production backups."), 1),
    "curly": (_edit("Don\u2019t ever delete production backups during maintenance.", "Do ever delete production backups during maintenance."), 1),
    "quoted": (_edit("Return `not` for empty input.", "Return not for empty input."), 1),
    "quoted_flip": (_edit("Do not delete backups.", "Do delete backups. Print `not`."), 1),
    "quoteadd": (_edit("The parser accepts strings.", "The parser accepts strings like `not`."), 1),
    "neg_scope": (_edit("Never delete backups. Delete logs.", "Delete backups. Never delete logs."), 1),
    "neg_code": (_edit("Do not delete backups.", "Do delete backups and log `not`."), 1),
    "correct": (_edit("The default timeout is 30 seconds.", "The default timeout is 60 seconds.", "falsified: the default is now 60 seconds"), 0),
    "table": (_edit(_T + _R1 + _R2, _T + _R2 + _R1), 0),
    "table2": (_edit("| Min | Max |\n|---|---|\n| 10 | 20 |", "| Min | Max |\n|---|---|\n| 20 | 10 |"), 1),
    "table3": (_edit("Min | Max\n---|---\n10 | 20", "Min | Max\n---|---\n20 | 10"), 1),
    "table_flip": (_edit("| User | Delete | Read |\n|---|---|---|\n| Guest | No | Yes |",
                         "| User | Delete | Read |\n|---|---|---|\n| Guest | Yes | No |"), 1),
    "sections": (_edit(_SX + _SY, _SY + _SX), 0),
    "reword_order": (_edit(_SX + _SY, (_SY + _SX).replace("requests", "failed requests")), 1),
    "reword_control": (_edit(_SX + _SY, (_SX + _SY).replace("requests", "failed requests")), 1),
    "renumber": (_edit("1. Check backups.\n2. Check settings.", "1. Check settings.\n2. Check backups."), 0),
    "renumber_edit": (_edit("1. Check backups.\n2. Check settings.", "1. Check settings carefully.\n2. Check backups carefully."), 1),
    "reorder_bullet": (_edit("1. Retry after 30 seconds.\n2. Retry after 60 seconds.", "1. Retry after 60 seconds.\n2. Retry after 30 seconds."), 0),
    "reword_min": (_edit("- Retry after 30 seconds.\n- Retry after 60 seconds.", "- Retry again after 60 seconds.\n- Retry again after 30 seconds."), 1),
    "waived_reordered": (_edit("- Retry after 30 seconds.\n- Retry after 60 seconds.", "- Retry again after 60 seconds.\n- Retry again after 40 seconds.",
                               "falsified: 30 should be 40"), 1),
    "miswaiver": (_edit("- Retry after 30 seconds.\n- Retry after 60 seconds.", "- Retry again after 60 seconds.", "falsified: drop 30"), 1),
    "single_title": (_ptr("[more](b.md 'Docs')"), 0),
    "double_title": (_ptr('[more](b.md "Docs")'), 0),
    "paren_title": (_ptr("[more](b.md (Docs))"), 0),
    "shortcut": (_ptr("[more]\n\n[more]: b.md"), 0),
    "collapsed": (_ptr("[more][]\n\n[more]: b.md"), 0),
    "quote_fence": (_ptr("> ```\n> " + P + "\n> ```"), 1),
    "long_fence": (_ptr("````\n```\n" + P + "\n````"), 1),
    "fence": (_ptr("```\n" + P + "\n```"), 1),
    "inline_sample": (_ptr("`[more](b.md)`"), 1),
    "shadow_dangling": (({"docs/a.md": "", "b.md": H}, {"docs/a.md": P}, "docs/a.md", None, frozenset({"dangling_pointer"})), 1),
    "inbound0": (({"a.md": H, "c.md": "[old](a.md 'old')"}, {"a.md": None, "b.md": H}, W + " c.md", None, frozenset({"dangling_pointer"})), 1),
    "inbound1": (({"a.md": H, "c.md": '[old](a.md "old")'}, {"a.md": None, "b.md": H}, W + " c.md", None, frozenset({"dangling_pointer"})), 1),
    "inbound2": (({"a.md": H, "c.md": "[old]\n\n[old]: a.md"}, {"a.md": None, "b.md": H}, W + " c.md", None, frozenset({"dangling_pointer"})), 1),
    "inbound3": (({"a.md": H, "c.md": "[old](A.md)"}, {"a.md": None, "b.md": H}, W + " c.md", None, frozenset({"dangling_pointer"})), 1),
    "inbound4": (({"a.md": H, "c.md": "[old](a.md)"}, {"a.md": None, "b.md": H}, W + " c.md", None, frozenset({"dangling_pointer"})), 1),
    "rebase0": (({"a.md": "Read [guide](guide.md 'Docs').", "guide.md": "# Guide"},
                 {"a.md": None, "docs/b.md": "Read [guide](../guide.md 'Docs')."}, "--whole-file-move a.md=docs/b.md", None, frozenset()), 0),
    "rebase1": (({"a.md": 'Read [guide](guide.md "Docs").', "guide.md": "# Guide"},
                 {"a.md": None, "docs/b.md": 'Read [guide](../guide.md "Docs").'}, "--whole-file-move a.md=docs/b.md", None, frozenset()), 0),
    "rebase2": (({"a.md": "Read [guide](guide.md).", "guide.md": "# Guide"},
                 {"a.md": None, "docs/b.md": "Read [guide](../guide.md)."}, "--whole-file-move a.md=docs/b.md", None, frozenset()), 0),
    "wrong_rebase": (({"a.md": "Read [guide](guide.md).", "guide.md": "# Guide", "docs/guide.md": "# Different"},
                      {"a.md": None, "docs/b.md": "Read [guide](guide.md)."}, "--whole-file-move a.md=docs/b.md", None,
                      frozenset({"move_incomplete"})), 1),
    "wrong_rebase_titled": (({"a.md": "Read [guide](guide.md 'Docs').", "guide.md": "# Guide", "docs/guide.md": "# Different"},
                             {"a.md": None, "docs/b.md": "Read [guide](guide.md 'Docs')."}, "--whole-file-move a.md=docs/b.md", None,
                             frozenset({"move_incomplete"})), 1),
    "removed_star": (_whole(_fenced("timeout: *limit"), _fenced("timeout: limit")), 1),
    "neg_reordered": (_whole("- Do not delete\n  production backups.", "- Do delete\n  not production backups."), 1),
    "alias_min": (_whole(_fenced("limit: &t 30\ntimeout: *t"), _fenced("limit: &t 30\ntimeout: t")), 1),
}


@pytest.mark.parametrize("name", sorted(PROBES2))
def test_reviewer_probe2_case(tmp_path, capsys, name):
    (pre, post, args, waiver, kinds), expect = PROBES2[name]
    code, result = _probe(tmp_path, capsys, pre, post, args, waiver)
    assert code == expect, (name, code, result and result["summary"]["by_kind"])
    if result is not None:
        assert kinds <= set(result["summary"]["by_kind"]), (name, result["summary"]["by_kind"])


def _corrections(result, tree_path):
    """One 'corrected:' justification per error, naming the near match the checker reported."""
    return [{"unit": e["id"], "reason": "corrected: " + e["near_text"]} for e in result["errors"] if e["kind"] == "unaccounted_removal"]


def test_reword_order_passes_once_each_edit_is_justified_as_corrected(tree, tmp_path, capsys):
    _write(tree, "a.md", _SX + _SY)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", (_SY + _SX).replace("requests", "failed requests"))
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["unaccounted_removal"] * 2
    entries = _corrections(result, tree)
    assert len(entries) == 2
    code, result = _check(tree, snap, capsys, "--justify", _justify(tmp_path, entries))
    assert (code, result["errors"]) == (0, [])
    assert len(result["reports"]["justified"]) == 2


def test_quoteadd_passes_when_justified_as_corrected_by_text_or_by_id(tree, tmp_path, capsys):
    _write(tree, "a.md", "The parser accepts strings.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "The parser accepts strings like `not`.\n")
    _, result = _check(tree, snap, capsys)
    err = result["errors"][0]
    by_text = _justify(tmp_path, [{"unit": err["id"], "reason": "corrected: The parser accepts strings like `not`."}])
    assert _check(tree, snap, capsys, "--justify", by_text)[0] == 0
    by_id = _justify(tmp_path, [{"unit": err["id"], "reason": "corrected: replaced by " + err["near_id"]}])
    assert _check(tree, snap, capsys, "--justify", by_id)[0] == 0


def test_a_corrected_reason_that_names_no_new_unit_is_unverified(tree, tmp_path, capsys):
    _write(tree, "a.md", "The parser accepts strings.\n\nKeep this line as it is please.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "The parser accepts strings like `not`.\n\nKeep this line as it is please.\n")
    _, result = _check(tree, snap, capsys)
    uid = result["errors"][0]["id"]
    for reason in ("corrected: it was wrong",                                     # names nothing
                   "corrected: Keep this line as it is please.",                  # names a unit that is not new
                   "corrected: The parser accepts strings like not."):           # not the unit's exact text
        code, result = _check(tree, snap, capsys, "--justify", _justify(tmp_path, [{"unit": uid, "reason": reason}]))
        assert code == 1 and _kinds(result) == ["justification_unverified"], reason


def test_one_replacement_unit_serves_only_one_correction(tree, tmp_path, capsys):
    _write(tree, "a.md", "- Retry after 30 seconds.\n- Retry after 60 seconds.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "- Retry again after 60 seconds.\n")
    _, result = _check(tree, snap, capsys)
    ids = sorted({e["id"] for e in result["errors"]})
    assert len(ids) == 2
    entries = [{"unit": i, "reason": "corrected: Retry again after 60 seconds."} for i in ids]
    code, result = _check(tree, snap, capsys, "--justify", _justify(tmp_path, entries))
    assert code == 1 and _kinds(result) == ["justification_unverified"]


def test_html_comments_neither_deliver_nor_count(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n<!-- Never skip the nightly backups of the main database server. -->\n\nKeep this.\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n\nKeep this.\n")
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_a_fenced_block_is_one_unit_and_a_table_row_keeps_its_header(tree, tmp_path, capsys):
    _write(tree, "a.md", "# A\n\n" + _fenced("a: 1\nb: 2") + "\n\n" + _T + _R1)
    snap = _snapshot(tree, tmp_path, "a.md")
    ids = [r["id"] for r in ccl.unit_records("a.md", (tree / "a.md").read_text(encoding="utf-8"))]
    assert len(ids) == 4          # heading, ONE fenced-block unit, table header, table row; no per-line units
    _write(tree, "a.md", "# A\n\n" + _fenced("b: 2\na: 1") + "\n\n" + _T + _R1)
    code, result = _check(tree, snap, capsys)
    assert code == 1 and len(result["errors"]) == 1 and "[code]" in result["errors"][0]["text"]


def test_check_scales_linearly_with_the_number_of_units(tree, tmp_path, capsys):
    import time
    lines = [f"- Unit {i} explains why shard {i} pauses between batch {i * 7} and the next one." for i in range(6000)]
    _write(tree, "a.md", "\n".join(lines) + "\n")
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "\n".join(reversed(lines)) + "\n")                      # a pure reorder
    started = time.perf_counter()
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])
    assert time.perf_counter() - started < 5
    _write(tree, "a.md", "\n".join(f"- Unit {i} explains why shard {i} pauses." for i in range(6000)) + "\n")
    started = time.perf_counter()
    code, result = _check(tree, snap, capsys)                                    # every unit changed
    assert code == 1 and len(_only(result, "unaccounted_removal")) == 6000
    assert time.perf_counter() - started < 15


# ------------------------------------------------------------------- restated-at

def _restate(tree, tmp_path, capsys, removed, cited_text, reason_suffix="restated-at ROOT.md:{line}: paraphrase of the root rule", line=1):
    _write(tree, "sub/CLAUDE.md", "# Sub\n\n" + removed)
    _write(tree, "ROOT.md", cited_text)
    snap = _snapshot(tree, tmp_path, "sub/CLAUDE.md")
    _write(tree, "sub/CLAUDE.md", "# Sub\n")
    _, result = _check(tree, snap, capsys)
    uid = result["errors"][0]["id"]
    reason = reason_suffix.format(line=line)
    return _check(tree, snap, capsys, "--justify", _justify(tmp_path, [{"unit": uid, "reason": reason}]))


def test_restated_at_accepts_a_paraphrase_with_the_same_numbers_and_negations_and_labels_it_attested(tree, tmp_path, capsys):
    removed = "- Never store money as floats; keep 2 decimals and use integer cents everywhere.\n"
    cited = "# Money\n\nUse integer cents everywhere, never floats, and keep 2 decimals.\n"
    code, result = _restate(tree, tmp_path, capsys, removed, cited, line=3)
    assert (code, result["errors"]) == (0, [])
    att = result["reports"]["attested"]
    assert len(att) == 1 and att[0]["citation"] == "ROOT.md:3" and att[0]["why"] == "paraphrase of the root rule"
    assert "integer cents" in att[0]["cited_text"] and result["summary"]["attested"] == 1
    assert ccl.main(["check", "--root", str(tree), "--snapshot", str(tmp_path / "snap.json"),
                     "--justify", str(tmp_path / "justify.json")]) == 0
    assert "attested" in capsys.readouterr().out


def test_restated_at_refuses_a_heading_or_blank_citation(tree, tmp_path, capsys):
    removed = "- Use integer cents everywhere for money amounts in this service.\n"
    for cited in ("# Use integer cents everywhere for money amounts\n", "\n\n\n\n\n\n\n\n"):
        code, result = _restate(tree, tmp_path, capsys, removed, cited, line=1)
        assert code == 1 and _kinds(result) == ["justification_unverified"], cited


def test_restated_at_refuses_when_the_removed_unit_says_never_and_the_cited_unit_does_not(tree, tmp_path, capsys):
    removed = "- Never store money as floats anywhere in the billing service.\n"
    code, result = _restate(tree, tmp_path, capsys, removed, "Store money as integer cents in the billing service.\n")
    assert code == 1 and _kinds(result) == ["justification_unverified"]
    assert "negation" in result["errors"][0]["detail"]


def test_restated_at_refuses_an_opposite_negation_and_differing_numbers_or_units(tree, tmp_path, capsys):
    cases = [
        ("- Delete the stale backups from the archive.\n", "Never delete the stale backups from the archive.\n"),
        ("- Round money to 2 decimals in every invoice.\n", "Round money to 3 decimals in every invoice.\n"),
        ("- Stop the job after 30 ms of silence.\n", "Stop the job after 30 s of silence.\n"),
        ("- Require worker count < 20 on every host.\n", "Require worker count > 20 on every host.\n"),
    ]
    for removed, cited in cases:
        code, result = _restate(tree, tmp_path, capsys, removed, cited)
        assert code == 1 and _kinds(result) == ["justification_unverified"], removed


def test_restated_at_needs_an_existing_file_and_a_why(tree, tmp_path, capsys):
    removed = "- Use integer cents everywhere for money amounts in this service.\n"
    code, result = _restate(tree, tmp_path, capsys, removed, "x\n", reason_suffix="restated-at MISSING.md:1: because")
    assert code == 1 and _kinds(result) == ["justification_unverified"]
    _write(tree, "sub/CLAUDE.md", "# Sub\n\n" + removed)
    snap = _snapshot(tree, tmp_path, "sub/CLAUDE.md")
    uid = ccl.unit_records("sub/CLAUDE.md", removed)[0]["id"].replace("L1", "L3")
    for reason in ("restated-at ROOT.md:1", "restated-at ROOT.md:1:  ", "restated-at ROOT.md: why", "restated-at :1: why"):
        assert _raw_check(tree, snap, _justify(tmp_path, [{"unit": uid, "reason": reason}])) == 2, reason


# ------------------------------------------- adversarial corpus, round four (probe3.py)

_PIPE = "```sh\necho ok \\\n> out\n```"

PROBES3 = {
    # name: ((pre, post, args, waiver, kinds), expected exit)
    "scope": (_edit("# Production\n- Disable debug.\n# Staging\n- Enable debug.", "# Production\n- Enable debug.\n# Staging\n- Disable debug."), 1),
    "ref": (_edit("[WARNING]: Do not delete backups.", "[WARNING]: Do delete backups."), 1),
    "inline": (_edit("Open with `<!--`.\n\nNever delete backups.\n\nClose with `-->`.", "Open with `<!--`.\n\nClose with `-->`."), 1),
    "pipe": (_edit(_PIPE, "```sh\necho ok \\\nout\n```"), 1),
    "power": (_edit("Limit power to 5 mW.", "Limit power to 5 MW."), 1),
    "flags": (_edit("Run tar -xvf archive.tar.", "Run tar -Xvf archive.tar."), 1),
    "spaces": (_edit("Match `a  b`.", "Match `a b`."), 1),
    "glyphs": (_edit("| Read | Delete |\n|---|---|\n| \u2713 | \u2717 |", "| Read | Delete |\n|---|---|\n| \u2717 | \u2713 |"), 1),
    "threshold": (_edit(">30 ms: stop.", "30 ms: stop."), 1),
    "emph": (_edit("Use a*b*c.", "Use abc."), 1),
    "indent": (_edit("    if ready:\n        publish()", "    if ready:\n    publish()"), 1),
    "split_neg": (({"a.md": "- Do not\n  delete backups."}, {"a.md": "- Delete backups.\n\n" + P, "b.md": "Do not"}, M, None, frozenset()), 1),
    "split_qual": (({"a.md": "- Staging only:\n  Reset the database."}, {"a.md": "- Staging only:\n\n" + P, "b.md": "Reset the database."}, M, None, frozenset()), 1),
    "split_reuse": (({"a.md": H, "b.md": H + "\nCheck settings."}, {"a.md": P, "b.md": H + "\n\n[more](c.md)", "c.md": "Check settings."},
                     M + " --move b.md=c.md", None, frozenset()), 1),
    "alias": (({"a.md": H, "c.md": H}, {"a.md": P, "c.md": "[more](B.md)", "b.md": H}, M + " --move c.md=B.md", None, frozenset()), 1),
    "alias_control": (({"a.md": H, "c.md": H}, {"a.md": P, "c.md": P, "b.md": H}, M + " --move c.md=b.md", None, frozenset()), 1),
    "credit": (({"a.md": H, "c.md": H}, {"a.md": P, "c.md": H + "\n\n" + P, "b.md": H}, M + " --move c.md=b.md", None, frozenset()), 0),
    "shadow_ref": (({"a.md": "See [guide][g].\n\n[g]: guide.md", "guide.md": "# Guide", "b.md": "[g]: other.md", "other.md": "# Other"},
                    {"a.md": P + "\n\n[g]: guide.md", "b.md": "[g]: other.md\n\nSee [guide][g]."}, M, None, frozenset()), 1),
    "lost_ref": (({"a.md": "See [guide][g].\n\n[g]: guide.md", "guide.md": "# Guide"},
                  {"a.md": P + "\n\n[g]: guide.md", "b.md": "See [guide][g]."}, M, None, frozenset({"dangling_pointer"})), 1),
    "bad_header": (({"a.md": "| [G](g.md) | X |\n|---|---|\n| A | B |", "g.md": "# Guide", "docs/g.md": "# Wrong"},
                    {"a.md": None, "docs/b.md": "| [G](g.md) | X |\n|---|---|\n| A | B |"}, "--whole-file-move a.md=docs/b.md", None, frozenset()), 1),
    "good_header": (({"a.md": "| [G](g.md) | X |\n|---|---|\n| A | B |", "g.md": "# Guide"},
                     {"a.md": None, "docs/b.md": "| [G](../g.md) | X |\n|---|---|\n| A | B |"}, "--whole-file-move a.md=docs/b.md", None, frozenset()), 0),
    "reword_move": (({"a.md": "Never delete backups."}, {"a.md": P, "b.md": "Never erase backups."}, M, "restated-at b.md:1: erase means delete", frozenset()), 0),
    "reword_here": (_edit("Never delete backups.", "Never erase backups.", "corrected: Never erase backups."), 0),
    "literal_ptr": (_ptr("    " + P), 1),
    "escaped_ptr": (_ptr("\\" + P), 1),
    "comment_unclosed": (({"a.md": H}, {"a.md": None, "b.md": "<!--\n\n" + H}, W, None, frozenset()), 0),      # an unterminated delimiter strips nothing
    "inbound_wrapped": (({"a.md": H, "c.md": "[old](\na.md\n)"}, {"a.md": None, "b.md": H}, W, None, frozenset()), 0),   # known limit
    "simple": (_edit(H, ""), 1),
    "py_comment": (_edit('```python\nopen_tag = "<!--"\nrequire_approval()\nclose_tag = "-->"\n```', '```python\nopen_tag = "<!--"\n\nclose_tag = "-->"\n```'), 1),
    "py_literal": (_edit('```py\nprint("<!--keep-->")\n```', '```py\nprint("")\n```'), 1),
    "triple": (_edit('```python\nprint("""\n> 30\n""")\n```', '```python\nprint("""\n30\n""")\n```'), 1),
    "arrow": (_edit("```sh\n>>log echo ok\n```", "```sh\n>log echo ok\n```"), 1),
    "shift": (_edit("```python\nx = (y\n>> 2)\n```", "```python\nx = (y\n> 2)\n```"), 1),
    "symbol_table": (_edit("|Role|Read|Delete|\n|---|---|---|\n|\U0001F464|\u2705|\u274c|", "|Role|Read|Delete|\n|---|---|---|\n|\U0001F464|\u274c|\u2705|"), 1),
    "split_drop": (({"a.md": "- Keep latency\n  > 30 ms."}, {"a.md": "Keep latency\n\n" + P, "b.md": "30 ms."}, M, None, frozenset()), 1),
    "split2": (({"a.md": "- Never\n  delete backups.\n- Always\n  delete logs."}, {"a.md": "- Never\n- Always\n\n" + P, "b.md": "- Delete backups.\n- Delete logs."},
                M, None, frozenset()), 1),
    "split_real": (({"a.md": "- Never run in production:\n  `reset-db`"}, {"a.md": "- `reset-db`\n\n" + P, "b.md": "Never run in production:"}, M, None, frozenset()), 1),
    "inline_move": (({"a.md": "[WARNING]: Do not delete backups."}, {"a.md": P, "b.md": "[WARNING]: Do delete backups."}, M, None, frozenset()), 1),
    "header_move": (({"a.md": "# Production\n- Never deploy.\n# Test\n- Deploy."}, {"a.md": "# Test\n- Never deploy.\n\n" + P, "b.md": "# Production\n- Deploy."},
                     M, None, frozenset()), 1),
}


@pytest.mark.parametrize("name", sorted(PROBES3))
def test_reviewer_probe3_case(tmp_path, capsys, name):
    (pre, post, args, waiver, kinds), expect = PROBES3[name]
    code, result = _probe(tmp_path, capsys, pre, post, args, waiver)
    assert code == expect, (name, code, result and result["summary"]["by_kind"])
    if result is not None:
        assert kinds <= set(result["summary"]["by_kind"]), (name, result["summary"]["by_kind"])


def test_a_split_unit_needs_a_corrected_justification(tmp_path, capsys):
    pre = {"a.md": "- Validate the schema first.\n  " + H}
    post = {"a.md": "- Validate the schema first.\n\n" + P, "b.md": H}
    code, _ = _probe(tmp_path, capsys, pre, post, M)
    assert code == 1
    for sub in ("one", "two"):
        (tmp_path / sub).mkdir()
    code, result = _probe(tmp_path / "one", capsys, pre, post, M, "corrected: " + H)           # names the unit new in DEST
    assert code == 0, result and result["errors"]


def test_a_destination_alias_shares_one_delivery_counter(tree, tmp_path, capsys):
    _write(tree, "a.md", H + "\n")
    _write(tree, "c.md", H + "\n")
    snap = _snapshot(tree, tmp_path, "a.md", "c.md", moves=["a.md=b.md", "c.md=B.md"])
    _write(tree, "a.md", P + "\n")
    _write(tree, "c.md", "[more](B.md)\n")
    _write(tree, "b.md", H + "\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and "move_incomplete" in _kinds(result)
    assert len({e["id"] for e in result["errors"] if "id" in e}) == 1       # one source unit is left without a copy


def test_a_reference_link_whose_definition_stayed_behind_is_dangling(tmp_path, capsys):
    pre, post, args, _, _ = PROBES3["lost_ref"][0]
    code, result = _probe(tmp_path, capsys, pre, post, args)
    assert code == 1
    row = [e for e in result["errors"] if e["kind"] == "dangling_pointer"][0]
    assert row["path"] == "b.md" and row["target"] == "g"


def test_a_reordered_section_keeps_its_heading_path_and_passes(tree, tmp_path, capsys):
    pre = "# A\n## One\n- first rule here.\n## Two\n- second rule here.\n"
    _write(tree, "a.md", pre)
    snap = _snapshot(tree, tmp_path, "a.md")
    _write(tree, "a.md", "# A\n## Two\n- second rule here.\n## One\n- first rule here.\n")
    assert _check(tree, snap, capsys)[0] == 0
    _write(tree, "a.md", "# A\n## One\n- second rule here.\n## Two\n- first rule here.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and len(_only(result, "unaccounted_removal")) == 2


# ------------------------------------------------- reviewer ruling follow-ups (replay4.py)

_TABLE_A = "| Role | Can delete | Notes |\n|---|---|---|\n| admin | no \\| yes | limited |"
_TABLE_B = "| Role | Can delete | Notes |\n|---|---|---|\n| admin \\| no | yes | limited |"
_CI_FS = sys.platform in ("win32", "darwin")

PROBES4 = {
    # name: ((pre, post, args, waiver, kinds), expected exit)
    "indented": (_edit('    start = "<!--"\n    require_approval()\n    end = "-->"', '    start = "<!--"\n    end = "-->"'), 1),
    "indented2": (_edit('    print("<!--keep-->")', '    print("")'), 1),
    "inlinecode": (_edit('Type `[x](y "Never delete backups")`.', "Type `[x](y)`."), 1),
    "table": (_edit(_TABLE_A, _TABLE_B), 1),
    "tokens": (_edit("| Input | Output |\n|---|---|\n| A \\| B | C |", "| Input | Output |\n|---|---|\n| A | B \\| C |"), 1),
    "shortcut": (({"a.md": "See [guide].\n\n[guide]: guide.md", "guide.md": "# Guide"},
                  {"a.md": P + "\n\n[guide]: guide.md", "b.md": "See [guide]."}, M, None, frozenset({"dangling_pointer"})), 1),
    "collapsed": (({"a.md": "See [guide][].\n\n[guide]: guide.md", "guide.md": "# Guide"},
                   {"a.md": P + "\n\n[guide]: guide.md", "b.md": "See [guide][]."}, M, None, frozenset({"dangling_pointer"})), 1),
    "caseptr_exact": (_ptr(P), 0),
    "operator": (_edit("```regex\n^.*$\n```", ""), 1),
    "ext": (({"a.md": "See [guide][g].\n\n[g]: ./README", "README": "Guide"},
             {"a.md": None, "b.md": "See [guide][g].\n\n[g]: README"}, W, None, frozenset()), 0),
    "ext_missing": (({"a.md": "See [guide][g].\n\n[g]: ./README"},
                     {"a.md": None, "b.md": "See [guide][g].\n\n[g]: README"}, W, None, frozenset()), 1),
}


@pytest.mark.parametrize("name", sorted(PROBES4))
def test_reviewer_ruling_probe_case(tmp_path, capsys, name):
    (pre, post, args, waiver, kinds), expect = PROBES4[name]
    code, result = _probe(tmp_path, capsys, pre, post, args, waiver)
    assert code == expect, (name, code, result and result["summary"]["by_kind"])
    if result is not None:
        assert kinds <= set(result["summary"]["by_kind"]), (name, result["summary"]["by_kind"])


@pytest.mark.skipif(not _CI_FS, reason="needs a case-insensitive filesystem")
def test_a_pointer_resolves_when_the_target_exists_under_any_case(tmp_path, capsys):
    code, result = _probe(tmp_path, capsys, {"a.md": H}, {"a.md": "[more](B.md)", "b.md": H}, M)
    assert code == 0, result and result["errors"]
    assert ccl._fs_case_insensitive(tmp_path / "probe", ["a.md", "b.md"]) is True


def test_a_case_sensitive_name_that_does_not_exist_is_still_missing(tmp_path, capsys):
    code, result = _probe(tmp_path, capsys, {"a.md": H}, {"a.md": "[more](Nope.md)", "b.md": H}, M)
    assert code == 1 and "pointer_missing" in result["summary"]["by_kind"]


# ------------------------------------------- reference definitions in a multi-line file

def test_a_rebased_reference_definition_in_a_multi_line_file_passes(tmp_path, capsys):
    pre = {"a.md": "Read [guide][g] first.\n\nKeep this.\n\n[g]: guide.md", "guide.md": "# Guide"}
    post = {"a.md": None, "docs/b.md": "Read [guide][g] first.\n\nKeep this.\n\n[g]: ../guide.md"}
    code, result = _probe(tmp_path, capsys, pre, post, "--whole-file-move a.md=docs/b.md")
    assert code == 0, result and result["errors"]


def test_anchor_survival_sees_a_definition_resolved_in_a_multi_line_file(tree, tmp_path, capsys):
    _write(tree, "docs/a.md", "# A\n\nNever read stale docs; see [guide](deep/er/notes) first.\n")
    snap = _snapshot(tree, tmp_path, "docs/a.md")
    new = "Always read fresh docs; see [guide][g] first."
    _write(tree, "docs/a.md", "# A\n\n" + new + "\n\n[g]: deep/er/notes\n")
    _, result = _check(tree, snap, capsys)
    err = result["errors"][0]
    code, result = _check(tree, snap, capsys, "--justify", _justify(tmp_path, [{"unit": err["id"], "reason": "corrected: " + err["near_id"]}]))
    assert (code, result["errors"]) == (0, [])
    assert "anchor_loss" not in result["reports"]["justified"][0]["cleared"]      # docs/deep/er/notes survives via the definition


# ------------------------------------------------------------ carried pointers

_MENTION = "- See `references/lanes/audit-lane.md` for the lane procedure.\n"


def test_a_carried_pointer_that_never_resolved_is_not_blamed_on_the_move(tree, tmp_path, capsys):
    _write(tree, "docs/a.md", "# A\n\n" + _MENTION)
    snap = _snapshot(tree, tmp_path, "docs/a.md", moves=["docs/a.md=docs/b.md"])
    _write(tree, "docs/a.md", "# A\n\nMoved to [b](b.md).\n")
    _write(tree, "docs/b.md", "# A\n\n" + _MENTION)
    code, result = _check(tree, snap, capsys)
    assert (code, result["errors"]) == (0, [])


def test_a_move_that_breaks_a_carried_pointer_is_dangling(tree, tmp_path, capsys):
    _write(tree, "docs/a.md", "# A\n\n- See `g.md` for the rules of the game.\n")
    _write(tree, "docs/g.md", "# G\n")
    snap = _snapshot(tree, tmp_path, "docs/a.md", moves=["docs/a.md=other/b.md"])
    _write(tree, "docs/a.md", "# A\n\nMoved to [b](../other/b.md).\n")
    _write(tree, "other/b.md", "# A\n\n- See `g.md` for the rules of the game.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and _kinds(result) == ["dangling_pointer"] and result["errors"][0]["path"] == "other/b.md"


def test_a_new_pointer_to_a_missing_file_is_still_dangling(tree, tmp_path, capsys):
    _write(tree, "docs/a.md", "# A\n\n" + _MENTION)
    snap = _snapshot(tree, tmp_path, "docs/a.md", moves=["docs/a.md=docs/b.md"])
    _write(tree, "docs/a.md", "# A\n\nMoved to [b](b.md).\n")
    _write(tree, "docs/b.md", "# A\n\n" + _MENTION + "\n- Also see `references/nope.md`.\n")
    code, result = _check(tree, snap, capsys)
    assert code == 1 and [e["target"] for e in result["errors"]] == ["references/nope.md"]
