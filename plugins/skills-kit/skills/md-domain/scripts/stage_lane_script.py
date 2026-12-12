#!/usr/bin/env python3
"""Stage an md-domain lane script over a Workflow-returned script path.

The Workflow tool runs a `scriptPath` only when the tool itself returned that
path; it refuses the installed lane scripts and any other file on disk. So a
caller launches a small stub inline, which returns a script path, and this
helper copies the lane script over that path. With --args-file it also embeds
the lane's args by replacing the script's one `let input = args` binding, so
neither the script nor its args pass through the model. The caller then runs
Workflow({scriptPath: <returned path>}) with no `args`.

Usage:
  stage_lane_script.py <lane-script> <returned-path> [--args-file F [--args-key a.b]]

<lane-script> is a file name in this skill's workflow/ directory
(skill-detect.js) or a path. <returned-path> must be a .js file under a
`workflows/scripts/` directory, which is where the Workflow tool saves the
scripts it returns. Prints one JSON line on success; exits non-zero with a
message on any error and leaves the target unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

WORKFLOW_DIR = Path(__file__).resolve().parent.parent / "workflow"
BINDING = "let input = args"


def fail(message: str) -> None:
    print(f"stage_lane_script: {message}", file=sys.stderr)
    sys.exit(2)


def resolve_lane(name: str) -> Path:
    # A bare name always means the installed lane, so a stray file of that name
    # in the current directory cannot shadow it.
    candidate = WORKFLOW_DIR / name if Path(name).name == name else Path(name)
    if not candidate.is_file():
        fail(f"lane script not found: {name} (looked in {WORKFLOW_DIR})")
    return candidate


def check_target(target: Path) -> None:
    parts = [p.lower() for p in target.parts]
    if target.suffix != ".js" or len(parts) < 3 or parts[-3:-1] != ["workflows", "scripts"]:
        fail(f"{target} is not a Workflow-returned script path (expected <...>/workflows/scripts/<name>.js)")
    if not target.is_file():
        fail(f"{target} does not exist; launch the stub inline first and pass the Script file path it returns")


def select_args(args_file: Path, key: str | None) -> dict:
    value = json.loads(args_file.read_text(encoding="utf-8"))
    for part in key.split(".") if key else []:
        if not isinstance(value, dict) or part not in value:
            fail(f"--args-key {key}: {part!r} not found in {args_file}")
        value = value[part]
    if not isinstance(value, dict):
        fail(f"the selected args in {args_file} are not a JSON object")
    return value


def embed_args(source: str, lane: Path, lane_args: dict) -> str:
    lines = source.split("\n")
    hits = [i for i, line in enumerate(lines) if line.strip() == BINDING]
    if len(hits) != 1:
        fail(f"{lane} has {len(hits)} `{BINDING}` lines; exactly one is required to embed args")
    # ensure_ascii escapes U+2028/U+2029, so the JSON is also a valid JS literal.
    lines[hits[0]] = lines[hits[0]].replace(BINDING, "let input = " + json.dumps(lane_args, ensure_ascii=True))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy an md-domain lane script over a Workflow-returned script path.")
    parser.add_argument("lane", help="lane script: a name in md-domain/workflow/ or a path")
    parser.add_argument("target", help="the Script file path the Workflow tool returned for the stub")
    parser.add_argument("--args-file", type=Path, default=None, help="JSON file holding the lane's args")
    parser.add_argument("--args-key", default=None, help="dotted key selecting the args object, e.g. lanes.audit_skill")
    ns = parser.parse_args(argv)

    if ns.args_key and not ns.args_file:
        fail("--args-key needs --args-file")
    lane = resolve_lane(ns.lane)
    target = Path(ns.target)
    check_target(target)
    source = lane.read_text(encoding="utf-8")
    if ns.args_file:
        source = embed_args(source, lane, select_args(ns.args_file, ns.args_key))
    target.write_text(source, encoding="utf-8", newline="\n")
    print(json.dumps({"staged": str(target), "lane": str(lane), "argsEmbedded": ns.args_file is not None,
                      "bytes": len(source.encode("utf-8"))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
