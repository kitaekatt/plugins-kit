"""stage_lane_script.py: a lane script staged over a Workflow-returned path runs
with its embedded args, and the helper refuses to overwrite anything else.

The Workflow tool runs a scriptPath only when the tool itself returned that
path, so md-domain stages a lane by copying it over a returned stub path. These
tests run the staged file the way the Workflow tool does (see HARNESS).

Run: uv run --extra dev pytest tests/skills-kit/test_stage_lane_script.py -v
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MD_DOMAIN = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain"
STAGE = MD_DOMAIN / "scripts" / "stage_lane_script.py"

# Runs a workflow script the way the Workflow tool does, with `args` undefined:
# the staged script must carry its own input.
HARNESS = r"""
const fs = require('fs')
const [scriptPath] = process.argv.slice(2)
const src = fs.readFileSync(scriptPath, 'utf8').replace(/^export const /gm, 'const ')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const prompts = []
const run = new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', src)
run(
  undefined,
  async (prompt) => { prompts.push(prompt); return null },
  (thunks) => Promise.all(thunks.map((t) => t())),
  () => {},
  () => {},
).then(() => console.log(JSON.stringify({ prompts })))
 .catch((e) => { console.log(JSON.stringify({ error: String(e) })); process.exit(1) })
"""


def _returned_path(tmp_path: Path) -> Path:
    target = tmp_path / "projects" / "p" / "s" / "workflows" / "scripts" / "md-lane-stage-wf_1.js"
    target.parent.mkdir(parents=True)
    target.write_text("export const meta = { name: 'md-lane-stage', description: 'stub' }\nreturn 'staged'\n",
                      encoding="utf-8")
    return target


def _stage(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(STAGE), *argv], capture_output=True, text=True)


def _lane_args(subject: Path) -> dict:
    return {
        "lanes": {
            "audit_skill": {
                "files": [{"path": str(subject), "kind": "skill", "skillType": "technique-skill",
                           "ancestorClaudeMdPaths": [], "standardsPaths": []}],
                "sizeViolation": "fail",
                "disabledCriteria": [],
                "review": False,
                "laneModels": {"run": [{"id": "sonnet", "effort": "low", "route": "agent"}], "dropped": []},
                "refs": {},
            }
        }
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node runs the staged workflow script")
def test_staged_lane_runs_with_its_embedded_args(tmp_path: Path) -> None:
    subject = tmp_path / "demo" / "SKILL.md"
    args_file = tmp_path / "discover_all.json"
    args_file.write_text(json.dumps(_lane_args(subject)), encoding="utf-8")
    target = _returned_path(tmp_path)

    staged = _stage("skill-detect.js", str(target), "--args-file", str(args_file),
                    "--args-key", "lanes.audit_skill")
    assert staged.returncode == 0, staged.stderr

    harness = tmp_path / "harness.cjs"
    harness.write_text(HARNESS, encoding="utf-8")
    ran = subprocess.run(["node", str(harness), str(target)], capture_output=True, text=True)
    out = json.loads(ran.stdout)
    assert "error" not in out, out
    assert len(out["prompts"]) == 1
    assert str(subject) in out["prompts"][0]


def test_refuses_a_target_that_is_not_a_workflow_returned_path(tmp_path: Path) -> None:
    target = tmp_path / "notes.js"
    target.write_text("keep me\n", encoding="utf-8")
    staged = _stage("skill-detect.js", str(target))
    assert staged.returncode != 0
    assert target.read_text(encoding="utf-8") == "keep me\n"


def test_refuses_a_lane_script_without_exactly_one_args_binding(tmp_path: Path) -> None:
    lane = tmp_path / "no-binding.js"
    lane.write_text("export const meta = { name: 'x', description: 'x' }\nlet input = args\nlet input = args\n",
                    encoding="utf-8")
    args_file = tmp_path / "a.json"
    args_file.write_text("{}", encoding="utf-8")
    target = _returned_path(tmp_path)
    before = target.read_text(encoding="utf-8")
    staged = _stage(str(lane), str(target), "--args-file", str(args_file))
    assert staged.returncode != 0
    assert target.read_text(encoding="utf-8") == before
