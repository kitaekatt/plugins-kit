"""Runtime tests for the md-domain lane route (LANE_ROUTE_CHUNK).

Every md-domain workflow script that dispatches an agent takes a REQUIRED
args.laneModels = {run, dropped} and dispatches through laneAgent, which tries
the run entries in order. These tests execute the REAL shipped scripts under
node with a stub agent() that records the model and effort it was handed, so
they observe what the Workflow tool would receive -- not the source text.

Harness pattern: tests/bootstrap/code_review/test_md_domain_standards_dispatch.py.
The stub parallel() follows the Workflow contract: a thunk that throws resolves
to null and the call itself never rejects.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = REPO_ROOT / "plugins" / "skills-kit" / "skills" / "md-domain" / "workflow"
GEN_PATH = REPO_ROOT / "plugins" / "skills-kit" / "scripts" / "gen_workflow_js.py"

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

_spec = importlib.util.spec_from_file_location("gen_workflow_js_route", GEN_PATH)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

# behaviour: {model id: "ok" | "throw" | "null"}; an id absent from the map is "ok".
HARNESS = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const spec = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'))
const calls = []
const logs = []
// events records each dispatch's start and end, so a test can see which lanes
// were in flight together (one wave) and which ran after another finished.
const events = []
const agent = (prompt, opts) => {
  const label = opts && opts.label
  calls.push({ model: opts && opts.model, effort: opts && opts.effort, label, prompt })
  events.push('start:' + label)
  const how = (spec.byLabel || {})[label] || (spec.behaviour || {})[opts && opts.model] || 'ok'
  if (how === 'throw') return Promise.reject(new Error('stub failure for ' + opts.model))
  if (how === 'null') return Promise.resolve(null)
  return new Promise((resolve) => setTimeout(() => { events.push('end:' + label); resolve(spec.reply) }, 5))
}
const parallel = (thunks) => Promise.all(thunks.map((t) => Promise.resolve().then(t).catch(() => null)))
const noop = () => {}
const log = (m) => { logs.push(String(m)) }
const fn = new Function('args', 'agent', 'parallel', 'phase', 'log',
  '"use strict"; return (async () => {\n' + src + '\n})()')
Promise.resolve()
  .then(() => fn(spec.args, agent, parallel, noop, log))
  .then((result) => console.log(JSON.stringify({ calls, logs, events, result, error: null })))
  .catch((e) => console.log(JSON.stringify({ calls, logs, events, result: null, error: String((e && e.message) || e) })))
"""

SONNET_LOW = {"run": [{"id": "sonnet", "effort": "low"}], "dropped": []}

DETECT_REPLY = {"findings": [], "verdict": "COMPLIANT"}
REMEDIATE_REPLY = {"applied": 1, "skipped": 0, "failed": 0, "actions": []}


def _detect_args(tmp_path: Path, lane: str) -> dict:
    subject = tmp_path / ("CLAUDE.md" if lane == "claude-md-detect.js" else "doc.md")
    subject.write_text("# Title\n\nBody.\n", encoding="utf-8")
    entry = {"path": str(subject), "preImagePath": None, "standardsPaths": []}
    if lane == "claude-md-detect.js":
        entry.update(role="root", dimension="classic", parentPath=None)
    return {
        "files": [entry],
        "disabledCriteria": [],
        "mechanicalCheckPhrases": {},
        "review": False,
        "refs": {"pluginRoot": str(tmp_path), "venvPython": str(tmp_path / "python")},
    }


def _remediate_args(lane: str) -> dict:
    if lane == "references-remediate.js":
        item = {"category": "A_renamed", "bucket": "FIX", "line": 1, "before": "a",
                "after": "b", "instruction": "", "decision": "apply"}
        per_file = [{"file": "/x/doc.md", "edits": [item]}]
    else:
        item = {"criterion": "A-1", "taxonomy": "A", "bucket": "FIX", "line": 1,
                "instruction": "fix it", "decision": "apply"}
        per_file = [{"path": "/x/doc.md", "role": "root", "remediations": [item]}]
    return {"perFile": per_file, "fixMode": "apply"}


def _classify_args() -> dict:
    return {
        "files": [{"file": "/x/doc.md",
                   "findings": [{"severity": "ERROR", "line": 1, "ref": "gone-skill"}]}],
        "refs": {"standardsDoc": "/x/references-standards.md"},
    }


DETECT_LANES = ["claude-md-detect.js", "skill-detect.js", "project-doc-detect.js"]
REMEDIATE_LANES = ["claude-md-remediate.js", "skill-remediate.js",
                   "project-doc-remediate.js", "references-remediate.js"]
# Every md-domain workflow script that dispatches an agent.
ALL_LANES = DETECT_LANES + REMEDIATE_LANES + [
    "references-classify.js", "coverage-detect.js", "claude-md-generate.js"]


def _args_for(tmp_path: Path, lane: str) -> tuple[dict, object]:
    if lane in DETECT_LANES:
        return _detect_args(tmp_path, lane), DETECT_REPLY
    if lane in REMEDIATE_LANES:
        return _remediate_args(lane), REMEDIATE_REPLY
    if lane == "references-classify.js":
        return _classify_args(), {"findings": []}
    if lane == "coverage-detect.js":
        subject = {"root": "src", "codeFiles": ["src/a.py"], "ambientClaudeMdPaths": [],
                   "rootExclusion": None, "skipped": [], "unknownExtensions": {}}
        return {"subjects": [subject], "depth": "basic", "disabledCriteria": [],
                "refs": {"criteria": "/x/c.md", "observationKinds": "/x/o.md",
                         "pluginRoot": "/x"}}, {"subjects": []}
    if lane == "claude-md-generate.js":
        # A composition-only subject: no coverage report by design, so one
        # compose dispatch runs and takes the null branch.
        reply = {"written": False, "writtenFalseReason": "null-branch", "path": "",
                 "sections": [], "candidatesRead": 0, "candidateDispositions": [],
                 "droppedCandidates": [], "verifications": [], "hoists": [],
                 "candidateHoists": [], "notProposed": [], "potentialDefects": [],
                 "notes": []}
        return {"subjects": [{"root": "src", "compositionOnly": True}],
                "refs": {"standards": "/x/s.md", "lane": "/x/l.md",
                         "placement": "/x/p.md"}}, reply
    raise AssertionError(lane)


def _run(tmp_path: Path, lane: str, args: dict, reply: object, behaviour: dict | None = None,
         by_label: dict | None = None) -> dict:
    harness = tmp_path / "harness.js"
    harness.write_text(HARNESS, encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"args": args, "reply": reply, "behaviour": behaviour or {},
                                "byLabel": by_label or {}}),
                    encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(harness), str(WORKFLOW_DIR / lane), str(spec)],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("lane", ALL_LANES)
def test_shipped_route_dispatches_sonnet_low(tmp_path: Path, lane: str) -> None:
    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = SONNET_LOW
    out = _run(tmp_path, lane, args, reply)
    assert out["error"] is None, out
    assert out["calls"], out
    assert {(c["model"], c["effort"]) for c in out["calls"]} == {("sonnet", "low")}
    routes = out["result"]["routes"]
    assert routes["dropped"] == []
    assert [r["used"] for r in routes["perFile"]] == [{"id": "sonnet", "effort": "low"}]
    assert routes["perFile"][0]["failed"] == []


@pytest.mark.parametrize("behaviour", ["throw", "null"])
@pytest.mark.parametrize("lane", ["skill-detect.js", "skill-remediate.js", "references-classify.js"])
def test_failover_moves_to_the_next_run_entry(tmp_path: Path, lane: str, behaviour: str) -> None:
    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = {"run": [{"id": "opus", "effort": "high"},
                                  {"id": "sonnet", "effort": "low"}], "dropped": []}
    out = _run(tmp_path, lane, args, reply, behaviour={"opus": behaviour})
    assert out["error"] is None, out
    assert [(c["model"], c["effort"]) for c in out["calls"]] == [("opus", "high"), ("sonnet", "low")]
    (route,) = out["result"]["routes"]["perFile"]
    assert route["used"] == {"id": "sonnet", "effort": "low"}
    assert [(f["id"], f["effort"]) for f in route["failed"]] == [("opus", "high")]


def test_every_entry_failing_yields_a_null_lane_and_a_recorded_route(tmp_path: Path) -> None:
    args, reply = _args_for(tmp_path, "skill-detect.js")
    args["laneModels"] = {"run": [{"id": "opus", "effort": "high"},
                                  {"id": "sonnet", "effort": "low"}], "dropped": []}
    out = _run(tmp_path, "skill-detect.js", args, reply,
               behaviour={"opus": "throw", "sonnet": "null"})
    assert out["error"] is None, out
    assert out["result"]["perFile"] == []
    (route,) = out["result"]["routes"]["perFile"]
    assert route["used"] is None
    assert [f["reason"] for f in route["failed"]] == [
        "stub failure for opus", "agent() returned nothing"]
    assert any("route exhausted" in line for line in out["logs"]), out["logs"]


@pytest.mark.parametrize("lane", ALL_LANES)
def test_missing_lane_models_throws_before_any_dispatch(tmp_path: Path, lane: str) -> None:
    args, reply = _args_for(tmp_path, lane)
    out = _run(tmp_path, lane, args, reply)
    assert out["calls"] == [], out
    assert "requires args.laneModels" in (out["error"] or ""), out


@pytest.mark.parametrize("lane", ALL_LANES)
def test_a_non_core_run_id_throws_before_any_dispatch(tmp_path: Path, lane: str) -> None:
    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = {"run": [{"id": "luna", "effort": "high"}], "dropped": []}
    out = _run(tmp_path, lane, args, reply)
    assert out["calls"] == [], out
    assert "agent() cannot run" in (out["error"] or ""), out


@pytest.mark.parametrize("lane", ["claude-md-detect.js", "project-doc-remediate.js"])
def test_a_luna_first_declaration_reports_the_drop(tmp_path: Path, lane: str) -> None:
    # A route for [{luna, high}, {sonnet, low}] with luna dropped and
    # sonnet run. The lane runs sonnet only and carries the drop to its caller.
    dropped = [{"id": "luna", "effort": "high", "reason": "not runnable by agent()/Agent"}]
    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = {"run": [{"id": "sonnet", "effort": "low"}], "dropped": dropped}
    out = _run(tmp_path, lane, args, reply)
    assert out["error"] is None, out
    assert {c["model"] for c in out["calls"]} == {"sonnet"}
    assert out["result"]["routes"]["dropped"] == dropped
    assert any("dropped luna (high)" in line and "running sonnet (low)" in line
               for line in out["logs"]), out["logs"]


def test_propose_mode_still_requires_and_reports_the_route(tmp_path: Path) -> None:
    args, reply = _args_for(tmp_path, "skill-remediate.js")
    args["fixMode"] = "propose"
    args["laneModels"] = SONNET_LOW
    out = _run(tmp_path, "skill-remediate.js", args, reply)
    assert out["error"] is None and out["calls"] == [], out
    assert out["result"]["routes"] == {"dropped": [], "perFile": []}


# -- write sets, waves, shortfalls and missing results in the remediate script ----
#
# A remediate lane may write its target plus the destinations its items name. Two
# lanes whose write sets meet run in different waves; a shortfall item is never
# dispatched; a lane that returns nothing is reported, not dropped.

def _key(lane: str) -> str:
    return "file" if lane == "references-remediate.js" else "path"


def _entry(lane: str, target: str, *items: dict) -> dict:
    if lane == "references-remediate.js":
        return {"file": target, "edits": list(items)}
    return {"path": target, "role": "child", "remediations": list(items)}


def _item(lane: str, instruction: str, **extra: object) -> dict:
    if lane == "references-remediate.js":
        base = {"category": "A_renamed", "bucket": "FIX", "line": 1, "before": "",
                "after": "", "instruction": instruction, "decision": "apply"}
    else:
        base = {"criterion": "crp_size_signal", "taxonomy": "F_hygiene_threshold", "bucket": "FIX",
                "line": 1, "instruction": instruction, "decision": "apply"}
    base.update(extra)
    return base


# A move into another directory is a scoping finding's remedy; a size item may
# not leave its source's directory scope (test_size_destination_scope.py). The
# write-set tests below move across directories, so they carry a scoping item.
SCOPING = {"criterion": "C-2", "taxonomy": "A_wrong_role_content"}


def _label(path: str) -> str:
    return "fix:" + path.replace("\\", "/")


def _first(events: list[str], kind: str, label: str) -> int:
    return events.index(f"{kind}:{label}")


@pytest.mark.parametrize("lane", REMEDIATE_LANES)
def test_lanes_sharing_a_write_path_run_in_separate_waves(tmp_path: Path, lane: str) -> None:
    # Revert that turns this RED: dispatch every actionable file in one
    # laneParallel call (the pre-wave template), so b.md starts before a.md ends.
    shared = "docs/topic.md"
    a = _entry(lane, "/p/a/CLAUDE.md", _item(lane, "move block X", destinations=[shared], **SCOPING))
    # Same destination, spelled with backslashes, ./ and .. -- one file after
    # normalization.
    b = _entry(lane, "/p/b/CLAUDE.md",
               _item(lane, "move block Y", destinations=[".\\docs\\..\\docs\\topic.md"], **SCOPING))
    c = _entry(lane, "/p/c/CLAUDE.md", _item(lane, "fix a link"))
    args = {"perFile": [a, b, c], "fixMode": "apply", "laneModels": SONNET_LOW, "projectRoot": "/p"}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY)
    assert out["error"] is None, out
    ev = out["events"]
    la, lb, lc = (_label(e[_key(lane)]) for e in (a, b, c))
    # a and c share nothing: same wave, both in flight before either ends.
    assert _first(ev, "start", lc) < _first(ev, "end", la)
    # b shares a's destination: it starts only after a has finished.
    assert _first(ev, "start", lb) > _first(ev, "end", la)
    assert out["result"]["summary"]["waves"] == 2


@pytest.mark.parametrize("lane", REMEDIATE_LANES)
def test_a_target_that_is_another_lanes_destination_waits_for_it(tmp_path: Path, lane: str) -> None:
    a = _entry(lane, "/p/a/CLAUDE.md", _item(lane, "move block X", destinations=["b/CLAUDE.md"], **SCOPING))
    b = _entry(lane, "/p/b/CLAUDE.md", _item(lane, "fix a link"))
    args = {"perFile": [a, b], "fixMode": "apply", "laneModels": SONNET_LOW, "projectRoot": "/p"}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY)
    assert out["error"] is None, out
    ev = out["events"]
    assert _first(ev, "start", _label(b[_key(lane)])) > _first(ev, "end", _label(a[_key(lane)]))


@pytest.mark.parametrize("lane", REMEDIATE_LANES)
def test_shortfall_items_are_reported_and_never_dispatched(tmp_path: Path, lane: str) -> None:
    # Revert that turns this RED: dispatch every non-skip item (no shortfall filter).
    only_short = _entry(lane, "/p/a/CLAUDE.md",
                        _item(lane, "SHORTFALL-ONLY plan", shortfall=True,
                              size_target={"lines": 48}))
    mixed = _entry(lane, "/p/b/CLAUDE.md",
                   _item(lane, "SHORTFALL-MIXED plan", shortfall=True),
                   _item(lane, "fix a broken link"))
    args = {"perFile": [only_short, mixed], "fixMode": "apply", "laneModels": SONNET_LOW}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY)
    assert out["error"] is None, out
    assert [c["label"] for c in out["calls"]] == [_label(mixed[_key(lane)])]
    (prompt,) = [c["prompt"] for c in out["calls"]]
    assert "fix a broken link" in prompt and "SHORTFALL" not in prompt
    not_executed = out["result"]["notExecuted"]
    assert sorted(n[_key(lane)] for n in not_executed) == ["/p/a/CLAUDE.md", "/p/b/CLAUDE.md"]
    assert all("shortfall" in n["reason"] for n in not_executed)
    assert out["result"]["summary"]["notExecuted"] == 2


@pytest.mark.parametrize("lane", REMEDIATE_LANES)
def test_a_lane_that_returns_nothing_is_listed_missing(tmp_path: Path, lane: str) -> None:
    # Revert that turns this RED: results.filter(Boolean) with no reconciliation.
    a = _entry(lane, "/p/a/CLAUDE.md", _item(lane, "fix a link"))
    b = _entry(lane, "/p/b/CLAUDE.md", _item(lane, "fix another link"))
    args = {"perFile": [a, b], "fixMode": "apply", "laneModels": SONNET_LOW}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY, by_label={_label("/p/b/CLAUDE.md"): "null"})
    assert out["error"] is None, out
    result = out["result"]
    assert [r[_key(lane)] for r in result["perFile"]] == ["/p/a/CLAUDE.md"]
    (missing,) = result["missing"]
    assert missing[_key(lane)] == "/p/b/CLAUDE.md" and missing["reason"]
    assert result["summary"]["missing"] == 1
    assert any("1 missing" in line for line in out["logs"]), out["logs"]


@pytest.mark.parametrize("lane", REMEDIATE_LANES)
def test_destinations_and_size_target_reach_the_lane_prompt(tmp_path: Path, lane: str) -> None:
    a = _entry(lane, "/p/a/CLAUDE.md",
               _item(lane, "move block X", destinations=["a/docs/new-topic.md"],
                     size_target={"lines": 48, "tokens": 2400}))
    args = {"perFile": [a], "fixMode": "apply", "laneModels": SONNET_LOW, "projectRoot": "/p"}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY)
    assert out["error"] is None, out
    (call,) = out["calls"]
    assert "docs/new-topic.md" in call["prompt"]
    assert "48 lines" in call["prompt"] and "2400 tokens" in call["prompt"]
    for clause in (gen.REMEDIATE_WRITE_SET_CLAUSE, gen.REMEDIATE_NO_WRITE_CLAUSE,
                   gen.REMEDIATE_NO_UNLISTED_EDIT_CLAUSE):
        assert clause in call["prompt"], clause


@pytest.mark.parametrize("bad", ["docs/x.md", [""], [3], None])
def test_malformed_destinations_throw_before_any_dispatch(tmp_path: Path, bad: object) -> None:
    lane = "claude-md-remediate.js"
    a = _entry(lane, "/p/a/CLAUDE.md", _item(lane, "move block X", destinations=bad))
    args = {"perFile": [a], "fixMode": "apply", "laneModels": SONNET_LOW}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY)
    assert out["calls"] == [], out
    assert "destinations" in (out["error"] or ""), out


def test_propose_mode_is_unchanged_by_shortfall_items(tmp_path: Path) -> None:
    lane = "claude-md-remediate.js"
    a = _entry(lane, "/p/a/CLAUDE.md", _item(lane, "plan", shortfall=True),
               _item(lane, "fix a link"))
    args = {"perFile": [a], "fixMode": "propose", "laneModels": SONNET_LOW}
    out = _run(tmp_path, lane, args, REMEDIATE_REPLY)
    assert out["error"] is None and out["calls"] == [], out
    (proposed,) = out["result"]["perFile"]
    assert [p["instruction"] for p in proposed["proposed"]] == ["plan", "fix a link"]
    assert set(out["result"]) == {"perFile", "summary", "fixMode", "routes"}


# -- evidenceIncomplete in the detect totals -----------------------------------

@pytest.mark.parametrize("lane", DETECT_LANES)
def test_evidence_incomplete_is_flagged_before_review_filtering(tmp_path: Path, lane: str) -> None:
    # Revert that turns this RED: drop the evidenceIncomplete map from the
    # shared totals chunk. The finding is NOT attributable, so review mode
    # suppresses it -- the flag must survive that.
    args, _reply = _args_for(tmp_path, lane)
    args["review"] = True
    args["laneModels"] = SONNET_LOW
    finding = {"group": "Hygiene", "severity": "JUDGMENT", "criterion": "evidence_incomplete",
               "message": "permission denied: grep -rn X", "line": None, "taxonomy": "none",
               "bucket": "NONE", "remediation": "", "attributable": False}
    reply = {"findings": [finding], "verdict": "COMPLIANT"}
    out = _run(tmp_path, lane, args, reply)
    assert out["error"] is None, out
    (per_file,) = out["result"]["perFile"]
    assert per_file["evidenceIncomplete"] is True
    assert per_file["findings"] == []  # suppressed by review mode
    assert out["result"]["totals"]["evidenceIncomplete"] == 1
    assert any("1 with incomplete evidence" in line for line in out["logs"]), out["logs"]


@pytest.mark.parametrize("lane", DETECT_LANES)
def test_a_file_with_full_evidence_is_not_flagged(tmp_path: Path, lane: str) -> None:
    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = SONNET_LOW
    out = _run(tmp_path, lane, args, reply)
    assert out["error"] is None, out
    assert out["result"]["perFile"][0]["evidenceIncomplete"] is False
    assert out["result"]["totals"]["evidenceIncomplete"] == 0


@pytest.mark.parametrize("lane", ALL_LANES)
def test_every_dispatch_goes_through_lane_agent(lane: str) -> None:
    """agent( appears only inside the shared chunk; every call site is laneAgent."""
    text = (WORKFLOW_DIR / lane).read_text(encoding="utf-8")
    assert gen.LANE_ROUTE_CHUNK in text
    outside = text.replace(gen.LANE_ROUTE_CHUNK, "")
    code = "\n".join(line for line in outside.splitlines()
                     if not line.lstrip().startswith("//"))
    # Prompt prose mentions agent() inside template strings; count only call
    # sites shaped like a dispatch: agent( followed by a prompt builder or name.
    offenders = [m.group(0) for m in re.finditer(r"(?<![A-Za-z0-9_$.])agent\(\s*[A-Za-z_]", code)]
    assert offenders == [], offenders
    assert "laneAgent(" in code


# -- the codex route through the md-lane bridge --------------------------------
#
# A run entry with route "codex" is dispatched as ONE agent() call to the
# skills-kit:md-lane-bridge executor (haiku, low), whose prompt carries the
# run_lane.py command with the lane payload in a here-document. The stub below
# plays the executor: it records the call and answers with a status built by
# the test from skills_kit_lib.lane_bridge, so the script's own laneDigest and
# laneCanonical are checked against the Python helper's byte for byte.

from skills_kit_lib import lane_bridge  # noqa: E402

BRIDGE_AGENT = "skills-kit:md-lane-bridge"

BRIDGE_HARNESS = r"""
const fs = require('fs')
const src = fs.readFileSync(process.argv[2], 'utf8').replace('export const meta', 'const meta')
const spec = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'))
const calls = []
const logs = []
let bridgeCalls = 0
const agent = (prompt, opts) => {
  calls.push({ model: opts && opts.model, effort: opts && opts.effort, agentType: opts && opts.agentType,
               label: opts && opts.label, prompt, schema: opts && opts.schema })
  if (opts && opts.agentType) {
    const answer = spec.bridge[Math.min(bridgeCalls, spec.bridge.length - 1)]
    bridgeCalls++
    return new Promise((resolve) => setTimeout(() => resolve(answer), 20))
  }
  return Promise.resolve(spec.reply)
}
const parallel = (thunks) => Promise.all(thunks.map((t) => Promise.resolve().then(t).catch(() => null)))
const noop = () => {}
const log = (m) => { logs.push(String(m)) }
const fn = new Function('args', 'agent', 'parallel', 'phase', 'log',
  '"use strict"; return (async () => {\n' + src + '\n})()')
Promise.resolve()
  .then(() => fn(spec.args, agent, parallel, noop, log))
  .then((result) => console.log(JSON.stringify({ calls, logs, result, error: null })))
  .catch((e) => console.log(JSON.stringify({ calls, logs, result: null, error: String((e && e.message) || e) })))
"""

LUNA = {"id": "luna", "effort": "high", "route": "codex"}
SONNET = {"id": "sonnet", "effort": "low", "route": "agent"}

# Unsorted keys and non-ASCII text make the digest parity meaningful.
CODEX_DETECT_REPLY = {"verdict": "COMPLIANT", "findings": [], "note": "caf\u00e9 \u2014 ok"}


def _ok_status(result: object, entry: dict = LUNA) -> dict:
    return {"exit_code": 0, "status": {
        "ok": True, "entry": {"id": entry["id"], "effort": entry["effort"]},
        "access": "read-only", "endpoint": entry["id"], "served_model": "gpt-6-luna",
        "argv": ["codex", "exec"], "controls": ["sandbox-mode"],
        "digest": lane_bridge.digest(lane_bridge.canonical(result)), "result": result}}


def _run_bridge(tmp_path: Path, lane: str, args: dict, reply: object, bridge: list) -> dict:
    harness = tmp_path / "bridge_harness.js"
    harness.write_text(BRIDGE_HARNESS, encoding="utf-8")
    spec = tmp_path / "bridge_spec.json"
    spec.write_text(json.dumps({"args": args, "reply": reply, "bridge": bridge}), encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(harness), str(WORKFLOW_DIR / lane), str(spec)],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


_HEREDOC = re.compile(
    r"--input-digest (?P<digest>\S+) <<'MD_LANE_BRIDGE_INPUT'\n(?P<payload>.*)\nMD_LANE_BRIDGE_INPUT\n\Z",
    re.DOTALL,
)


def _bridge_payload(call: dict) -> tuple[str, dict, str]:
    """The digest and payload a bridge call's command carries."""
    command = call["prompt"].split("COMMAND:\n", 1)[1]
    assert command.startswith('"${BOOTSTRAP_PYTHON:?'), command[:80]
    assert "/scripts/run_lane.py" in command.split("\n", 1)[0]
    match = _HEREDOC.search(command)
    assert match, command[-200:]
    return match.group("digest"), json.loads(match.group("payload")), match.group("payload")


@pytest.mark.parametrize("lane, access", [("skill-detect.js", "read-only"),
                                          ("skill-remediate.js", "write"),
                                          ("references-classify.js", "read-only")])
def test_a_codex_entry_runs_once_through_the_bridge_executor(tmp_path: Path, lane: str, access: str) -> None:
    # Revert that turns this RED: dispatch a codex entry with agent(prompt, {model: 'luna'})
    # (the pre-bridge chunk threw on it before any dispatch).
    args, reply = _args_for(tmp_path, lane)
    if lane == "skill-detect.js":
        reply = CODEX_DETECT_REPLY
    args["laneModels"] = {"run": [LUNA, SONNET], "dropped": []}
    out = _run_bridge(tmp_path, lane, args, reply, [_ok_status(reply)])
    assert out["error"] is None, out
    (call,) = out["calls"]
    assert (call["agentType"], call["model"], call["effort"]) == (BRIDGE_AGENT, "haiku", "low")
    digest, payload, text = _bridge_payload(call)
    # The JS laneDigest over the payload text equals the Python helper's digest.
    assert digest == lane_bridge.digest(text)
    assert payload["entry"] == {"id": "luna", "effort": "high"}
    assert payload["access"] == access
    assert payload["v"] == 1 and payload["prompt"] and payload["schema"]
    assert call["schema"]["properties"]["status"]["properties"]["result"] == payload["schema"]
    (route,) = out["result"]["routes"]["perFile"]
    assert route["used"]["id"] == "luna" and route["used"]["route"] == "codex"
    assert route["used"]["access"] == access
    assert route["failed"] == []


def test_the_codex_result_reaches_the_reducer_unchanged(tmp_path: Path) -> None:
    args, _reply = _args_for(tmp_path, "skill-detect.js")
    args["laneModels"] = {"run": [LUNA], "dropped": []}
    out = _run_bridge(tmp_path, "skill-detect.js", args, {}, [_ok_status(CODEX_DETECT_REPLY)])
    assert out["error"] is None, out
    (per_file,) = out["result"]["perFile"]
    assert per_file["verdict"] == "COMPLIANT"
    assert per_file["note"] == CODEX_DETECT_REPLY["note"]


@pytest.mark.parametrize("answer, needle", [
    ("mismatch", "digest mismatch"),
    ("failed", "codex lane failed (exit 1): entry 'luna' is not serving this run"),
    ("null", "md-lane bridge returned nothing"),
    ("other-entry", "md-lane bridge ran"),
])
def test_a_bad_bridge_answer_fails_the_entry_and_moves_on(tmp_path: Path, answer: str, needle: str) -> None:
    # Revert that turns this RED: accept any bridge status (drop the digest,
    # ok and entry checks in laneBridge).
    args, reply = _args_for(tmp_path, "skill-detect.js")
    args["laneModels"] = {"run": [LUNA, SONNET], "dropped": []}
    if answer == "mismatch":
        bad = _ok_status(reply)
        bad["status"]["result"] = {**reply, "verdict": "NON-COMPLIANT"}
    elif answer == "failed":
        bad = {"exit_code": 1, "status": {"ok": False, "entry": {"id": "luna", "effort": "high"},
                                          "error": "entry 'luna' is not serving this run", "exit": 1}}
    elif answer == "null":
        bad = None
    else:
        bad = _ok_status(reply, entry={"id": "sol", "effort": "high"})
    out = _run_bridge(tmp_path, "skill-detect.js", args, reply, [bad])
    assert out["error"] is None, out
    assert [c.get("agentType") or c["model"] for c in out["calls"]] == [BRIDGE_AGENT, "sonnet"]
    (route,) = out["result"]["routes"]["perFile"]
    assert route["used"] == {"id": "sonnet", "effort": "low"}
    (failure,) = route["failed"]
    assert failure["id"] == "luna" and needle in failure["reason"], failure


def _two_file_detect_args(tmp_path: Path) -> dict:
    args, _reply = _args_for(tmp_path, "skill-detect.js")
    second = tmp_path / "second.md"
    second.write_text("# Second\n", encoding="utf-8")
    args["files"].append({"path": str(second), "preImagePath": None, "standardsPaths": []})
    return args


def test_the_codex_cap_sends_overflow_to_the_next_entry_without_waiting(tmp_path: Path) -> None:
    # Revert that turns this RED: ignore laneCodexCap (both files take codex).
    args = _two_file_detect_args(tmp_path)
    args["laneModels"] = {"run": [LUNA, SONNET], "dropped": []}
    args["codexMaxConcurrent"] = 1
    out = _run_bridge(tmp_path, "skill-detect.js", args, DETECT_REPLY, [_ok_status(DETECT_REPLY)])
    assert out["error"] is None, out
    used = sorted(r["used"]["id"] for r in out["result"]["routes"]["perFile"])
    assert used == ["luna", "sonnet"]
    overflow = next(r for r in out["result"]["routes"]["perFile"] if r["used"]["id"] == "sonnet")
    assert "codex lane cap reached: 1" in overflow["failed"][0]["reason"]


def test_the_default_codex_cap_runs_two_lanes_on_codex(tmp_path: Path) -> None:
    args = _two_file_detect_args(tmp_path)
    args["laneModels"] = {"run": [LUNA, SONNET], "dropped": []}
    out = _run_bridge(tmp_path, "skill-detect.js", args, DETECT_REPLY, [_ok_status(DETECT_REPLY)])
    assert out["error"] is None, out
    assert [r["used"]["id"] for r in out["result"]["routes"]["perFile"]] == ["luna", "luna"]


@pytest.mark.parametrize("value", [0, -1, 1.5, "2", None])
def test_a_malformed_codex_cap_throws_before_any_dispatch(tmp_path: Path, value: object) -> None:
    args, reply = _args_for(tmp_path, "skill-detect.js")
    args["laneModels"] = {"run": [LUNA, SONNET], "dropped": []}
    args["codexMaxConcurrent"] = value
    out = _run_bridge(tmp_path, "skill-detect.js", args, reply, [_ok_status(reply)])
    assert out["calls"] == [], out
    assert "codexMaxConcurrent must be a positive integer" in (out["error"] or ""), out


def test_an_unknown_route_throws_before_any_dispatch(tmp_path: Path) -> None:
    args, reply = _args_for(tmp_path, "skill-detect.js")
    args["laneModels"] = {"run": [{"id": "qwen", "effort": "low", "route": "transport"}], "dropped": []}
    out = _run_bridge(tmp_path, "skill-detect.js", args, reply, [None])
    assert out["calls"] == [], out
    assert 'route "agent" or "codex"' in (out["error"] or ""), out


def test_propose_mode_dispatches_nothing_even_with_a_codex_route(tmp_path: Path) -> None:
    args, reply = _args_for(tmp_path, "skill-remediate.js")
    args["fixMode"] = "propose"
    args["laneModels"] = {"run": [LUNA, SONNET], "dropped": []}
    out = _run_bridge(tmp_path, "skill-remediate.js", args, reply, [_ok_status(reply)])
    assert out["error"] is None and out["calls"] == [], out


@pytest.mark.parametrize("lane", ALL_LANES)
def test_every_lane_can_route_its_dispatches_to_codex(tmp_path: Path, lane: str) -> None:
    """Each of the ten scripts sends a codex-only run through the bridge, never agent(model: luna)."""
    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = {"run": [LUNA], "dropped": []}
    out = _run_bridge(tmp_path, lane, args, reply, [_ok_status(reply)])
    assert out["error"] is None, out
    assert out["calls"], out
    assert {(c.get("agentType"), c["model"]) for c in out["calls"]} == {(BRIDGE_AGENT, "haiku")}
    for call in out["calls"]:
        digest, payload, text = _bridge_payload(call)
        assert digest == lane_bridge.digest(text)
        expected = "write" if (lane in REMEDIATE_LANES or (
            lane == "claude-md-generate.js" and call["label"].startswith(("generate:", "apply-hoists:", "create-from-hoists:")))) else "read-only"
        assert payload["access"] == expected, (lane, call["label"])


@pytest.mark.parametrize("lane", ALL_LANES)
def test_every_lane_schema_is_carried_by_codex_strict_output(tmp_path: Path, lane: str) -> None:
    """The schema each script sends is inside llm-kit's subset and normalizes to
    a strict-mode schema, so no shipped lane is refused by run_lane.py."""
    from llm_kit.completion.contract_types import strict_schema_violations
    from llm_kit.schema.json_schema import check_schema

    args, reply = _args_for(tmp_path, lane)
    args["laneModels"] = {"run": [LUNA], "dropped": []}
    out = _run_bridge(tmp_path, lane, args, reply, [_ok_status(reply)])
    assert out["error"] is None, out
    for call in out["calls"]:
        _digest, payload, _text = _bridge_payload(call)
        check_schema(payload["schema"])
        assert strict_schema_violations(lane_bridge.strict_schema(payload["schema"])) == ()
