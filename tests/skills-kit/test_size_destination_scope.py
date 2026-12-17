"""A size remedy never changes the directory: its destinations stay in scope.

User ruling (2026-12-17): "the core insight here is there is ever only one
correct directory for CLAUDE.md information to go into. Your choice in terms of
where information goes is: Is it in CLAUDE.md, or is it in a document referenced
from CLAUDE.md. If you move the directory information is in it should be because
the information is incorrectly scoped."

Directory scope of a size source:
- a CLAUDE.md: a destination is in scope when the nearest CLAUDE.md at or above
  the destination's directory is the source itself;
- a project doc: the doc's own directory and below, under the same rule (no
  CLAUDE.md between the doc's directory and the destination);
- a SKILL.md or a skill reference: the skill's own directory.
A CLAUDE.md-family file is never a size destination.

Two guards, both behavioural:
- check_content_loss.py `snapshot` (both remediation paths run it before the
  first edit) refuses a --move / --whole-file-move out of a source that carries
  a --target when the destination is out of scope. It sees the filesystem, so
  it applies the full rule.
- the generated *-remediate.js scripts refuse a size item whose destination is
  out of scope before any lane is dispatched. A Workflow script has no
  filesystem, so this guard applies the lexical part of the rule.

Run: uv run --extra dev pytest tests/skills-kit/test_size_destination_scope.py -q
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MD_DOMAIN = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain"
TOOL_PATH = MD_DOMAIN / "scripts" / "check_content_loss.py"
WORKFLOW = MD_DOMAIN / "workflow"

_spec = importlib.util.spec_from_file_location("ccl_scope_tool", TOOL_PATH)
ccl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ccl)

NODE = shutil.which("node")


def _write(root: Path, rel: str, text: str = "# x\n\nBody line.\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    for rel in (
        "CLAUDE.md",
        "sub/CLAUDE.md",
        "sub/child/CLAUDE.md",
        "sub/plain/code.py",
        "sibling/docs/existing.md",
        "docs/guide.md",
        "docs/owned/CLAUDE.md",
        "skills/s/SKILL.md",
        "skills/s/references/big.md",
        "skills/t/SKILL.md",
    ):
        _write(root, rel)
    return root


def _snap(root: Path, tmp_path: Path, capsys, *, moves=(), whole=(), targets=()):
    argv = ["snapshot", "--root", str(root), "--out", str(tmp_path / "snap.json")]
    for m in moves:
        argv += ["--move", m]
    for m in whole:
        argv += ["--whole-file-move", m]
    for t in targets:
        argv += ["--target", t]
    code = ccl.main(argv)
    return code, capsys.readouterr().err


# ------------------------------------------------- snapshot guard (filesystem)

@pytest.mark.parametrize("src, target, dest", [
    ("sub/CLAUDE.md", "lines:48", "sub/docs/topic.md"),         # <dir>/docs/x.md, new file
    ("sub/CLAUDE.md", "lines:48", "sub/topic.md"),              # <dir>/x.md
    ("sub/CLAUDE.md", "lines:48", "sub/plain/notes.md"),        # subdir with no CLAUDE.md
    ("docs/guide.md", "lines:400", "docs/guide/part.md"),       # project doc, own dir and below
    ("skills/s/SKILL.md", "lines:400", "skills/s/references/new.md"),
    ("skills/s/references/big.md", "lines:400", "skills/s/references/big-2.md"),
    ("skills/s/references/big.md", "lines:400", "skills/s/notes.md"),  # skill's own dir
])
def test_snapshot_accepts_an_in_scope_size_move(proj, tmp_path, capsys, src, target, dest):
    code, err = _snap(proj, tmp_path, capsys, moves=[f"{src}={dest}"], targets=[f"{src}={target}"])
    assert code == 0, err


@pytest.mark.parametrize("src, target, dest, why", [
    ("sub/CLAUDE.md", "lines:48", "sub/child/topic.md", "sub/child"),        # a child CLAUDE.md's dir
    ("sub/CLAUDE.md", "lines:48", "sibling/docs/topic.md", "outside"),        # a sibling docs/ tree
    ("sub/CLAUDE.md", "lines:48", "docs/topic.md", "outside"),                # the parent
    ("sub/CLAUDE.md", "lines:48", "sub/newchild/CLAUDE.md", "CLAUDE.md"),     # a new child CLAUDE.md
    ("docs/guide.md", "lines:400", "other/part.md", "outside"),
    ("docs/guide.md", "lines:400", "docs/owned/part.md", "docs/owned"),
    ("skills/s/SKILL.md", "lines:400", "skills/t/references/x.md", "outside"),
    ("skills/s/references/big.md", "lines:400", "docs/big-2.md", "outside"),
])
def test_snapshot_refuses_an_out_of_scope_size_move(proj, tmp_path, capsys, src, target, dest, why):
    code, err = _snap(proj, tmp_path, capsys, moves=[f"{src}={dest}"], targets=[f"{src}={target}"])
    assert code == 2, err
    assert src in err and dest in err and why in err
    assert "directory scope" in err and "scoping finding" in err
    assert not (tmp_path / "snap.json").exists()


def test_snapshot_refuses_an_out_of_scope_whole_file_move_of_a_size_source(proj, tmp_path, capsys):
    code, err = _snap(proj, tmp_path, capsys, whole=["sub/CLAUDE.md=docs/sub.md"],
                      targets=["sub/CLAUDE.md=lines:48"])
    assert code == 2, err
    assert "docs/sub.md" in err


def test_snapshot_lists_every_out_of_scope_move_in_one_refusal(proj, tmp_path, capsys):
    code, err = _snap(proj, tmp_path, capsys,
                      moves=["sub/CLAUDE.md=docs/a.md", "sub/CLAUDE.md=sibling/docs/b.md",
                             "sub/CLAUDE.md=sub/docs/ok.md"],
                      targets=["sub/CLAUDE.md=lines:48"])
    assert code == 2, err
    assert "docs/a.md" in err and "sibling/docs/b.md" in err
    assert "sub/docs/ok.md" not in err


def test_snapshot_leaves_a_move_without_a_size_target_alone(proj, tmp_path, capsys):
    # A move out of a source that carries no --target is not part of a size
    # plan: a scoping relocation to another directory stays possible.
    code, err = _snap(proj, tmp_path, capsys, moves=["sub/CLAUDE.md=sibling/docs/topic.md"])
    assert code == 0, err


# ------------------------------------------------ remediate.js guard (lexical)

HARNESS = r"""
const fs = require('fs')
const [scriptPath, argsJson] = process.argv.slice(2)
const src = fs.readFileSync(scriptPath, 'utf8').replace(/^export const /gm, 'const ')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const calls = []
const run = new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', src)
run(
  JSON.parse(argsJson),
  async (prompt, opts) => {
    calls.push({ prompt, opts })
    return { path: 'x', file: 'x', applied: 1, skipped: 0, failed: 0, actions: [] }
  },
  (thunks) => Promise.all(thunks.map((t) => t())),
  () => {},
  () => {},
).then((result) => {
  console.log(JSON.stringify({ calls: calls.length, result }))
}).catch((e) => { console.log(JSON.stringify({ error: String(e) })); process.exit(1) })
"""

LANE_MODELS = {"run": [{"id": "sonnet", "effort": "low"}], "dropped": []}


def _run(tmp_path: Path, script: str, per_file: list, fix_mode: str = "apply") -> tuple[int, dict]:
    harness = tmp_path / "harness.cjs"
    harness.write_text(HARNESS, encoding="utf-8")
    args = {"fixMode": fix_mode, "projectRoot": "/proj", "laneModels": LANE_MODELS, "perFile": per_file}
    proc = subprocess.run([NODE, str(harness), str(WORKFLOW / script), json.dumps(args)],
                          capture_output=True, text=True, timeout=60)
    return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])


def _size_item(dests, **extra) -> dict:
    item = {"criterion": "crp_size_signal", "taxonomy": "F_hygiene_threshold", "bucket": "FIX",
            "line": 1, "instruction": "Relocate the block.", "decision": "apply",
            "destinations": dests, "size_target": {"lines": 48}}
    item.update(extra)
    return item


def _claude(path: str, items: list) -> dict:
    return {"path": path, "role": "child", "remediations": items}


needs_node = pytest.mark.skipif(NODE is None, reason="node runs the remediate workflow script")


@needs_node
@pytest.mark.parametrize("dest", ["sub/docs/topic.md", "sub/topic.md", "sub/plain/notes.md"])
def test_remediate_dispatches_an_in_scope_size_item(tmp_path, dest):
    code, out = _run(tmp_path, "claude-md-remediate.js", [_claude("sub/CLAUDE.md", [_size_item([dest])])])
    assert code == 0, out
    assert out["calls"] == 1


@needs_node
@pytest.mark.parametrize("dest", [
    "sibling/docs/topic.md",      # a sibling docs/ tree
    "docs/topic.md",              # the parent
    "../outside.md",              # above the project
    "sub/newchild/CLAUDE.md",     # a child CLAUDE.md
])
def test_remediate_refuses_an_out_of_scope_size_item(tmp_path, dest):
    code, out = _run(tmp_path, "claude-md-remediate.js", [_claude("sub/CLAUDE.md", [_size_item([dest])])])
    assert code != 0, out
    err = out["error"]
    assert "sub/CLAUDE.md" in err and dest in err
    assert "crp_size_signal" in err  # names the item
    assert "directory scope" in err and "scoping finding" in err


@needs_node
def test_remediate_refuses_a_destination_under_a_child_claude_md_named_in_the_run(tmp_path):
    per_file = [
        _claude("sub/CLAUDE.md", [_size_item(["sub/child/notes.md"])]),
        _claude("sub/child/CLAUDE.md", [_size_item(["sub/child/docs/x.md"])]),
    ]
    code, out = _run(tmp_path, "claude-md-remediate.js", per_file)
    assert code != 0, out
    assert "sub/child/notes.md" in out["error"]
    assert "sub/child/docs/x.md" not in out["error"]


@needs_node
def test_remediate_recognizes_a_size_item_by_taxonomy_without_a_size_target(tmp_path):
    item = _size_item(["docs/topic.md"])
    del item["size_target"]
    code, out = _run(tmp_path, "claude-md-remediate.js", [_claude("sub/CLAUDE.md", [item])])
    assert code != 0, out


@needs_node
def test_remediate_refuses_in_propose_mode_too(tmp_path):
    code, out = _run(tmp_path, "claude-md-remediate.js",
                     [_claude("sub/CLAUDE.md", [_size_item(["docs/topic.md"])])], fix_mode="propose")
    assert code != 0, out


@needs_node
def test_remediate_leaves_a_non_size_item_with_another_directory_alone(tmp_path):
    # A scoping finding's relocation is not a size item.
    item = {"criterion": "C-2", "taxonomy": "A_wrong_role_content", "bucket": "FIX", "line": 1,
            "instruction": "Move the block to its owning directory.", "decision": "apply",
            "destinations": ["sibling/CLAUDE.md"]}
    code, out = _run(tmp_path, "claude-md-remediate.js", [_claude("sub/CLAUDE.md", [item])])
    assert code == 0, out
    assert out["calls"] == 1


@needs_node
@pytest.mark.parametrize("path, dest, ok", [
    ("skills/s/SKILL.md", "skills/s/references/new.md", True),
    ("skills/s/SKILL.md", "skills/t/references/new.md", False),
    ("skills/s/references/big.md", "skills/s/references/big-2.md", True),
    ("skills/s/references/big.md", "skills/s/notes.md", True),
    ("skills/s/references/big.md", "skills/other/notes.md", False),
])
def test_skill_remediate_scopes_to_the_skill_directory(tmp_path, path, dest, ok):
    item = _size_item([dest], criterion="hygiene_thresholds", taxonomy="J_hygiene_threshold")
    code, out = _run(tmp_path, "skill-remediate.js", [{"path": path, "remediations": [item]}])
    assert (code == 0) is ok, out


@needs_node
@pytest.mark.parametrize("dest, ok", [
    ("docs/guide/part.md", True),
    ("docs/part.md", True),
    ("other/part.md", False),
])
def test_project_doc_remediate_scopes_to_the_doc_directory(tmp_path, dest, ok):
    item = _size_item([dest], criterion="hygiene_thresholds", taxonomy="J_size_signal")
    code, out = _run(tmp_path, "project-doc-remediate.js", [{"path": "docs/guide.md", "remediations": [item]}])
    assert (code == 0) is ok, out
