"""md-domain lane-prompt helper: scripts/lane-prompt.cjs.

A background review runner is a subagent and has no Workflow tool, so it cannot
get a detect script's instantiated lane prompt by running the script. The helper
runs the REAL shipped detect script against a stub agent() and prints the prompt.
These tests prove the printed prompt is the one the Workflow path would send: an
independent harness (below, sharing no code with the helper) drives the same
script with the same args and records what agent() receives for the first
`laneModels.run` entry, which is the dispatch the Workflow tool makes first.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain"
WORKFLOW_DIR = SKILL_DIR / "workflow"
HELPER = SKILL_DIR / "scripts" / "lane-prompt.cjs"
GEN_PATH = REPO_ROOT / "plugins" / "skills-kit" / "scripts" / "gen_workflow_js.py"

_spec = importlib.util.spec_from_file_location("gen_workflow_js_prompts", GEN_PATH)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

# Records every agent() call as the Workflow tool would see it. Independent of the
# helper: it never dedupes and never touches the helper's code path.
HARNESS = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const args = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'))
const calls = []
const agent = (prompt, opts) => {
  calls.push({ model: opts.model, prompt, schema: opts.schema })
  return Promise.resolve(null)
}
const parallel = (thunks) => Promise.all(thunks.map((t) => Promise.resolve().then(t)))
const fn = new Function('args', 'agent', 'parallel', 'phase', 'log',
  '"use strict"; return (async () => {\n' + src + '\n})()')
fn(args, agent, parallel, () => {}, () => {}).then(() => console.log(JSON.stringify(calls)))
"""

LANE_MODELS = {"run": [{"id": "sonnet", "effort": "low"}, {"id": "haiku", "effort": "low"}],
               "dropped": []}
LANES = {
    "claude-md": "claude-md-detect.js",
    "skill": "skill-detect.js",
    "project-doc": "project-doc-detect.js",
}


def _files(lane: str) -> list[dict]:
    # One plain file and one carrying every optional input a review run passes.
    plain = {"path": "/w/one.md", "preImagePath": None, "standardsPaths": []}
    rich = {
        "path": "/w/sub/two.md",
        "preImagePath": "/tmp/pre/two.md",
        "standardsPaths": ["/w/.claude/extra-standards.md"],
        "ancestorClaudeMdPaths": ["/w/sub/CLAUDE.md", "/w/CLAUDE.md"],
        "mechanicalScan": {"file": "sub/two.md", "checks_run": ["ascii"],
                           "findings": [{"line": 3, "check": "ascii", "detail": "non-ascii"}]},
    }
    if lane == "claude-md":
        plain.update(role="root", dimension="classic", parentPath=None)
        rich.update(role="child", dimension="classic", parentPath="/w/CLAUDE.md",
                    parentPreImagePath=None)
    return [plain, rich]


def _args(lane: str) -> dict:
    return {
        "files": _files(lane),
        "review": True,
        "disabledCriteria": ["some_optional_rule"],
        "sizeViolation": "fail",
        "mechanicalCheckPhrases": {"ascii": "non-ASCII characters"},
        "refs": {"criteria": "/s/criteria.md", "codeDirFilter": "/s/criteria.md",
                 "densityCriteria": "/s/criteria.md", "pluginRoot": "/s",
                 "venvPython": "/s/python"},
        "laneModels": LANE_MODELS,
    }


def _write(tmp_path: Path, args: dict, name: str = "args.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(args), encoding="utf-8")
    return path


def _helper(*cli: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([NODE, str(HELPER), *cli], input=stdin, capture_output=True,
                          text=True, encoding="utf-8", timeout=60)


def _workflow_dispatches(tmp_path: Path, script: str, args_path: Path) -> list[dict]:
    harness = tmp_path / "harness.js"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE, str(harness), str(WORKFLOW_DIR / script), str(args_path)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    calls = json.loads(done.stdout)
    first = LANE_MODELS["run"][0]["id"]
    return [c for c in calls if c["model"] == first]


@pytest.mark.parametrize("lane", sorted(LANES))
def test_helper_prompt_equals_what_the_workflow_path_sends(tmp_path, lane):
    args_path = _write(tmp_path, _args(lane))
    expected = _workflow_dispatches(tmp_path, LANES[lane], args_path)
    assert len(expected) == 2

    done = _helper("--lane", lane, "--args-file", str(args_path))
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)

    assert out["script"] == LANES[lane]
    assert out["run"] == LANE_MODELS["run"]
    assert [lane_row["file"] for lane_row in out["lanes"]] == ["/w/one.md", "/w/sub/two.md"]
    for got, want in zip(out["lanes"], expected):
        text = got["dispatchPrompt"]
        # the lane prompt is byte-for-byte what agent() receives ...
        assert text[: got["lanePromptLength"]] == want["prompt"]
        # ... followed by the script's exact schema, and nothing else
        tail = text[got["lanePromptLength"]:]
        assert tail.endswith(json.dumps(want["schema"], separators=(",", ":")))
        assert "JSON object" in tail

    # the inputs the review passes reach the prompt, so equality is not vacuous
    rich = out["lanes"][1]["dispatchPrompt"]
    assert "/tmp/pre/two.md" in rich and "/w/CLAUDE.md" in rich
    assert "/w/.claude/extra-standards.md" in rich and "some_optional_rule" in rich
    assert "Target: /w/one.md" in out["lanes"][0]["dispatchPrompt"] or \
        "/w/one.md" in out["lanes"][0]["dispatchPrompt"]


@pytest.mark.parametrize("lane", sorted(LANES))
def test_detect_size_policy_reaches_lane_args_and_changes_prompt(tmp_path, lane):
    fail_args = _args(lane)
    if lane == "project-doc":
        # Size criteria apply only to a project doc known to be agent-read.
        for f in fail_args["files"]:
            f["readReach"] = "agent-read"
    improve_args = {**fail_args, "sizeViolation": "improve"}
    fail_path = _write(tmp_path, fail_args, "fail.json")
    improve_path = _write(tmp_path, improve_args, "improve.json")

    fail_prompt = _workflow_dispatches(tmp_path, LANES[lane], fail_path)[0]["prompt"]
    improve_prompt = _workflow_dispatches(tmp_path, LANES[lane], improve_path)[0]["prompt"]

    assert fail_args["sizeViolation"] == "fail"
    assert "SIZE POLICY" in improve_prompt and "advisory" in improve_prompt
    assert "SIZE POLICY" in fail_prompt and "FAIL" in fail_prompt
    if lane == "skill":
        assert "body over 500 lines OR ~3000 tokens -> one advisory finding" in improve_prompt
        assert "body over 500 lines OR ~3000 tokens -> one FAIL finding" in fail_prompt
    elif lane == "claude-md":
        assert "Overages are advisory (severity INFO, disposition IMPROVE)" in improve_prompt
        assert "Exceeding ANY applicable limit is FAIL" in fail_prompt
    else:
        assert "Over 500 lines OR ~3000 tokens is advisory" in improve_prompt
        assert "Over 500 lines OR ~3000 tokens is a hard FAIL" in fail_prompt
    assert fail_prompt != improve_prompt


def test_stdin_args_and_out_dir_carry_the_same_prompt(tmp_path):
    args = _args("project-doc")
    via_file = json.loads(_helper("--lane", "project-doc", "--args-file",
                                  str(_write(tmp_path, args))).stdout)
    via_stdin = _helper("--lane", "project-doc", stdin=json.dumps(args))
    assert via_stdin.returncode == 0, via_stdin.stderr
    assert json.loads(via_stdin.stdout) == via_file

    out_dir = tmp_path / "prompts"
    done = _helper("--lane", "project-doc", "--args-file", str(_write(tmp_path, args)),
                   "--out-dir", str(out_dir))
    assert done.returncode == 0, done.stderr
    manifest = json.loads(done.stdout)
    for got, want in zip(manifest["lanes"], via_file["lanes"]):
        assert "dispatchPrompt" not in got
        assert Path(got["promptFile"]) == (out_dir / f"{got['index']}.prompt.txt").resolve()
        assert Path(got["promptFile"]).read_text(encoding="utf-8") == want["dispatchPrompt"]


def test_failures_are_loud_and_print_no_json(tmp_path):
    args = _args("skill")
    no_route = {k: v for k, v in args.items() if k != "laneModels"}
    cases = [
        (["--lane", "nope", "--args-file", str(_write(tmp_path, args))], "unknown lane"),
        (["--args-file", str(_write(tmp_path, args))], "--lane is required"),
        (["--lane", "skill", "--bogus"], "unknown argument"),
        (["--lane", "skill", "--args-file", str(tmp_path / "missing.json")], "cannot read args"),
        (["--lane", "skill", "--args-file", str(_write(tmp_path, no_route, "no_route.json"))], "laneModels"),
        (["--lane", "skill", "--args-file", str(_write(tmp_path, {"files": []}, "no_files.json"))], "args.files"),
    ]
    for cli, reason in cases:
        done = _helper(*cli)
        assert done.returncode == 1, (cli, done.stdout, done.stderr)
        assert done.stdout == "", cli
        assert reason in done.stderr, (cli, done.stderr)


def test_a_codex_first_route_captures_the_same_prompts_and_writes_bridge_inputs(tmp_path):
    # With a codex entry first, the script's first dispatch is the bridge's
    # prompt, not the lane prompt. The helper captures with an agent route, so
    # its prompts are unchanged, and --out-dir writes each lane's bridge payload.
    # Revert that turns this RED: capture with the caller's laneModels.
    agent_args = _args("skill")
    codex_args = dict(agent_args, laneModels={
        "run": [{"id": "luna", "effort": "high", "route": "codex"},
                {"id": "sonnet", "effort": "low", "route": "agent"}], "dropped": []})
    want = json.loads(_helper("--lane", "skill", "--args-file", str(_write(tmp_path, agent_args))).stdout)
    out_dir = tmp_path / "codex"
    done = _helper("--lane", "skill", "--args-file", str(_write(tmp_path, codex_args, "codex.json")),
                   "--out-dir", str(out_dir))
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    assert got["run"] == codex_args["laneModels"]["run"]
    for lane_row, expected in zip(got["lanes"], want["lanes"]):
        assert Path(lane_row["promptFile"]).read_text(encoding="utf-8") == expected["dispatchPrompt"]
        payload = json.loads(Path(lane_row["laneInputFile"]).read_text(encoding="utf-8"))
        assert payload["v"] == 1 and payload["access"] == "read-only"
        assert payload["prompt"] == expected["dispatchPrompt"][: expected["lanePromptLength"]]
        assert json.dumps(payload["schema"], separators=(",", ":")) in expected["dispatchPrompt"]


def test_an_unread_project_doc_gets_no_size_finding(tmp_path):
    # Size criteria apply only to agent-read docs (read_reach.py). An oversized
    # unread doc is audited on request without PD-3 / PD-7; the same doc in
    # the agent-read group still breaks the hard limit.
    def prompt_for(reach: str) -> str:
        args = _args("project-doc")
        args["files"] = [{"path": "/w/big.md", "preImagePath": None, "standardsPaths": [],
                          "kind": "project_doc", "lines": 900, "approx_tokens": 9000,
                          "readReach": reach}]
        args["review"] = False
        path = _write(tmp_path, args, f"{reach}.json")
        return _workflow_dispatches(tmp_path, LANES["project-doc"], path)[0]["prompt"]

    unread = prompt_for("unread")
    assert "Size criteria (PD-3, PD-7) do not apply" in unread
    assert "OVER the hard limit" not in unread
    assert "OVER the hard limit" in prompt_for("agent-read")


def test_a_project_doc_of_unknown_reach_gets_no_size_finding(tmp_path):
    # Size criteria apply only to a doc KNOWN to be agent-read: a record with
    # no readReach (a review-mode subject-lens call) gets none.
    unknown = _size_prompt(tmp_path, "project-doc", "unknown.json", kind="project_doc",
                           lines=900, approx_tokens=9000)
    assert "Size criteria (PD-3, PD-7) do not apply" in unknown
    assert "OVER the hard limit" not in unknown


@pytest.mark.parametrize("lane", sorted(LANES))
def test_every_lane_checks_the_link_kind(tmp_path, lane):
    # link_kind_matches_reading (project-doc-standards.md PD-13) runs in the
    # skill, claude-md and project-doc lanes: the prompt names the criterion and
    # the findings schema accepts its taxonomy id.
    dispatch = _workflow_dispatches(tmp_path, LANES[lane], _write(tmp_path, _args(lane)))[0]
    assert "link_kind_matches_reading" in dispatch["prompt"]
    assert "U_wrong_link_kind" in json.dumps(dispatch["schema"])


def test_a_skill_reference_has_the_skill_md_size_limit(tmp_path):
    # A skill reference document has the SKILL.md size limit (user ruling,
    # 2026-12-12; skill-standards.md section 10.2). Over the limit is a FAIL,
    # taxonomy J; within the limit gets no size finding.
    def prompt_for(lines: int, tokens: int) -> str:
        args = _args("skill")
        args["files"] = [{"path": "/w/skills/s/references/r.md", "preImagePath": None,
                          "standardsPaths": [], "kind": "skill_reference",
                          "lines": lines, "approx_tokens": tokens}]
        args["review"] = False
        path = _write(tmp_path, args, f"ref-{tokens}.json")
        return _workflow_dispatches(tmp_path, LANES["skill"], path)[0]["prompt"]

    big = prompt_for(400, 3600)
    assert "OVER the hard limit: 400 effective lines / ~3600 tokens" in big
    assert "taxonomy J" in big
    assert "Must read when / Should read when / Search when" in big
    assert "a reference being long is the point of L3" not in big
    small = prompt_for(120, 900)
    assert "within the size limit" in small
    assert "OVER the hard limit" not in small


def _size_prompt(tmp_path, lane: str, name: str, **file) -> str:
    args = _args(lane)
    args["files"] = [{"path": "/w/x.md", "preImagePath": None, "standardsPaths": [], **file}]
    args["review"] = False
    return _workflow_dispatches(tmp_path, LANES[lane], _write(tmp_path, args, name))[0]["prompt"]


def test_a_size_fail_states_the_target_numbers_not_a_ratio(tmp_path):
    # audit-lane-remediate.md "Size remediation target": the size goes to 0.8 of each
    # breached limit X, and the finding states the number. The prompt states
    # the numbers, so the model does not compute them (a lane once gave 0.8 of
    # the current size: 106 lines / ~3498 tokens -> "2800 tokens"). The target
    # is reached by RELOCATING content, never by cutting it.
    lines_cut = "reduce to at most 400 lines by relocating"
    tokens_cut = "reduce to at most ~2400 tokens by relocating"

    ref = _size_prompt(tmp_path, "skill", "ref.json", kind="skill_reference",
                       path="/w/skills/s/references/r.md", lines=106, approx_tokens=3498)
    assert tokens_cut in ref
    assert lines_cut not in ref  # 106 lines is within 500: no line target
    assert "2800" not in ref

    both = _size_prompt(tmp_path, "skill", "both.json", kind="skill_reference",
                        path="/w/skills/s/references/r.md", lines=700, approx_tokens=200)
    assert lines_cut in both and tokens_cut not in both

    skill = _size_prompt(tmp_path, "skill", "skill.json")
    doc = _size_prompt(tmp_path, "project-doc", "doc.json", kind="project_doc",
                       lines=900, approx_tokens=9000, readReach="agent-read")
    doc_uncounted = _size_prompt(tmp_path, "project-doc", "doc0.json", kind="project_doc",
                                 readReach="agent-read")
    for prompt in (skill, doc, doc_uncounted):
        assert lines_cut in prompt and tokens_cut in prompt

    root = _size_prompt(tmp_path, "claude-md", "root.json", role="root",
                        dimension="classic", parentPath=None)
    child = _size_prompt(tmp_path, "claude-md", "child.json", role="child",
                         dimension="classic", parentPath="/w/CLAUDE.md",
                         parentPreImagePath=None)
    assert "reduce to at most 160 lines by relocating" in root and tokens_cut in root
    assert "reduce to at most 48 lines by relocating" in child and tokens_cut in child

    for prompt in (ref, both, skill, doc, doc_uncounted, root, child):
        assert "0.8X" not in prompt
        # A size FIX is a relocation plan; no prompt asks for a cut.
        assert "cut to" not in prompt
        assert gen.SIZE_RELOCATION_RULE_TEXT in prompt


# The rules every detect lane carries for remediation planning and evidence.
# Each is a generator constant (the producer); the prompt must carry it verbatim.
_DETECT_RULES = ("SIZE_RELOCATION_RULE_TEXT", "EVIDENCE_RULE_TEXT", "SECURITY_RECORD_RULE_TEXT",
                 "LIMIT_TEXT_RULE_TEXT", "DESTINATIONS_RULE_TEXT")


@pytest.mark.parametrize("lane", sorted(LANES))
def test_every_detect_prompt_carries_the_planning_and_evidence_rules(tmp_path, lane):
    prompt = _workflow_dispatches(tmp_path, LANES[lane], _write(tmp_path, _args(lane)))[0]["prompt"]
    for name in _DETECT_RULES:
        assert getattr(gen, name) in prompt, name
    # A size relocation is the FIX itself, not an IMPROVE structural move.
    assert "A size relocation IS the FIX" in prompt
    # The improve policy never asks for a relocation plan.
    improve = _write(tmp_path, {**_args(lane), "sizeViolation": "improve"}, "improve.json")
    assert gen.SIZE_RELOCATION_RULE_TEXT not in _workflow_dispatches(
        tmp_path, LANES[lane], improve)[0]["prompt"]


@pytest.mark.parametrize("lane, criterion", [("claude-md", "crp_size_signal"),
                                             ("skill", "hygiene_thresholds"),
                                             ("project-doc", "hygiene_thresholds")])
def test_each_size_check_names_one_canonical_criterion(tmp_path, lane, criterion):
    # The size finding carries the id the lane's standards table names, so a
    # run cannot spread one check over many labels.
    extra = ({"kind": "project_doc", "lines": 900, "approx_tokens": 9000, "readReach": "agent-read"}
             if lane == "project-doc" else {})
    if lane == "claude-md":
        extra = {"role": "child", "dimension": "classic", "parentPath": "/w/CLAUDE.md",
                 "parentPreImagePath": None}
    prompt = _size_prompt(tmp_path, lane, "crit.json", **extra)
    assert f"criterion {criterion}" in prompt


@pytest.mark.parametrize("lane", sorted(LANES))
def test_the_findings_schema_carries_the_plan_fields(tmp_path, lane):
    dispatch = _workflow_dispatches(tmp_path, LANES[lane], _write(tmp_path, _args(lane)))[0]
    item = dispatch["schema"]["properties"]["findings"]["items"]
    props = item["properties"]
    assert props["destinations"] == {"type": "array", "items": {"type": "string"},
                                     "description": props["destinations"]["description"]}
    assert set(props["size_target"]["properties"]) == {"lines", "tokens", "chars"}
    assert props["shortfall"]["type"] == "boolean"
    # Optional: a finding that is not a size or move finding omits them.
    assert not {"destinations", "size_target", "shortfall"} & set(item["required"])


def test_a_skill_reference_size_is_advisory_under_improve(tmp_path):
    args = _args("skill")
    args["sizeViolation"] = "improve"
    args["files"] = [{"path": "/w/skills/s/references/r.md", "preImagePath": None,
                      "standardsPaths": [], "kind": "skill_reference",
                      "lines": 700, "approx_tokens": 2000}]
    prompt = _workflow_dispatches(tmp_path, LANES["skill"], _write(tmp_path, args))[0]["prompt"]
    assert "OVER the limit: 700 effective lines / ~2000 tokens" in prompt
    assert "severity INFO, disposition IMPROVE" in prompt
    assert "OVER the hard limit" not in prompt
