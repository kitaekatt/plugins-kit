#!/usr/bin/env python3
"""Build and resolve the md-domain audit review page.

Every audit that has findings to decide renders them on ONE review page, so the
page always looks the same and every finding carries a recommended decision the
user can accept for all findings at once ("do the defaults").

    review_page.py build --data <review.json> --out <dir>
        Validate the review data and write <dir>/index.html (the data is
        embedded, so the single file works as an artifact or opened locally).

    review_page.py resolve --data <review.json> [--decisions <file>|-]
        Print the decision for every finding as JSON {id: decision}. With no
        --decisions, every finding takes its default ("do the defaults"). With
        --decisions, read the JSON the page's "Copy decisions for Claude" button
        produced and apply its changedFromRecommended entries over the defaults.

Exit codes: 0 success, 1 invalid data or decisions, 2 usage.
Stdlib only. The data shape is documented in references/lanes/audit-lane-review-page.md,
"Step 3 -- Render the review page".
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().with_name("review_page_template.html")

# The decisions each kind of finding offers, in display order. The page and
# resolve both read this one table.
OPTIONS: dict[str, list[list[str]]] = {
    "Serious": [["apply", "Apply the suggested fix"], ["handled", "Handled outside this audit"], ["discuss", "Discuss"]],
    "Content fix": [["apply", "Apply"], ["skip", "Skip"], ["discuss", "Discuss"]],
    "Size relocation": [["apply", "Apply"], ["propose", "Propose only"], ["skip", "Skip"], ["discuss", "Discuss"]],
    "Improvement": [["apply", "Apply"], ["skip", "Skip"], ["discuss", "Discuss"]],
}
AUDIT_ID = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


class ReviewDataError(ValueError):
    """The review data or the decisions do not meet the contract."""


def _values(kind: str) -> list[str]:
    return [v for v, _ in OPTIONS[kind]]


def _need_str(obj: dict, key: str, where: str, empty_ok: bool = False) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or (not empty_ok and not val.strip()):
        raise ReviewDataError(f"{where}: '{key}' must be a non-empty string")
    return val


def validate(data: object) -> dict:
    """Return the data unchanged when it meets the contract; raise otherwise."""
    if not isinstance(data, dict):
        raise ReviewDataError("review data must be a JSON object")
    audit_id = _need_str(data, "audit_id", "review data")
    if not AUDIT_ID.match(audit_id):
        raise ReviewDataError("review data: 'audit_id' may hold only letters, digits, '.', '_' and '-'")
    for key in ("title", "headline", "lede"):
        _need_str(data, key, "review data")
    files = data.get("files", {})
    if not isinstance(files, dict):
        raise ReviewDataError("review data: 'files' must be an object keyed by file path")
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise ReviewDataError("review data: 'rows' must be a list")
    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        where = f"row {n}"
        if not isinstance(row, dict):
            raise ReviewDataError(f"{where}: must be an object")
        rid = _need_str(row, "id", where)
        where = f"row {n} (id {rid})"
        if rid in seen:
            raise ReviewDataError(f"{where}: duplicate id")
        seen.add(rid)
        kind = row.get("kind")
        if kind not in OPTIONS:
            raise ReviewDataError(f"{where}: 'kind' must be one of {sorted(OPTIONS)}")
        for key in ("lane", "file", "crit", "msg"):
            _need_str(row, key, where)
        line = row.get("line")
        if line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
            raise ReviewDataError(f"{where}: 'line' must be a positive integer or null")
        fix = row.get("fix", "")
        if not isinstance(fix, str):
            raise ReviewDataError(f"{where}: 'fix' must be a string")
        dest = row.get("dest", [])
        if not isinstance(dest, list) or not all(isinstance(d, str) for d in dest):
            raise ReviewDataError(f"{where}: 'dest' must be a list of paths")
        target = row.get("target")
        if target is not None and not isinstance(target, dict):
            raise ReviewDataError(f"{where}: 'target' must be an object or null")
        short = row.get("short", False)
        if not isinstance(short, bool):
            raise ReviewDataError(f"{where}: 'short' must be true or false")
        if short and kind != "Size relocation":
            raise ReviewDataError(f"{where}: only a size relocation can be short of its target")
        default = row.get("default")
        if default is None:
            raise ReviewDataError(f"{where}: every finding needs a 'default' decision")
        if default not in _values(kind):
            raise ReviewDataError(f"{where}: default '{default}' is not one of {_values(kind)} for {kind}")
        why = row.get("why", "")
        if not isinstance(why, str):
            raise ReviewDataError(f"{where}: 'why' must be a string")
        if "\n" in why or "\r" in why:
            raise ReviewDataError(f"{where}: a one-line 'why' cannot hold a line break")
        if kind == "Serious" and not why.strip():
            raise ReviewDataError(f"{where}: a Serious finding needs a one-line 'why' for its recommended default")
        if short and default != "skip":
            raise ReviewDataError(f"{where}: a plan short of its target is never applied, so its default must be 'skip'")
        if default in ("apply", "propose") and not fix.strip():
            raise ReviewDataError(f"{where}: default '{default}' needs the proposed change in 'fix'")
    return data


def build(data: dict, out_dir: Path) -> Path:
    validate(data)
    page_data = dict(data, options=OPTIONS)
    payload = json.dumps(page_data, ensure_ascii=True).replace("</", "<\\/")
    text = TEMPLATE.read_text(encoding="utf-8")
    if text.count("__REVIEW_DATA__") != 1 or text.count("__TITLE__") != 1:
        raise RuntimeError(f"{TEMPLATE} must hold each placeholder exactly once")
    text = text.replace("__TITLE__", html.escape(data["title"])).replace("__REVIEW_DATA__", payload)
    out_dir.mkdir(parents=True, exist_ok=True)
    page = out_dir / "index.html"
    page.write_text(text, encoding="utf-8")
    return page


def resolve(data: dict, decisions: object | None) -> dict[str, str]:
    validate(data)
    by_id = {r["id"]: r for r in data["rows"]}
    result = {rid: ("not executable" if r.get("short") else r["default"]) for rid, r in by_id.items()}
    if decisions is None:
        return result
    if not isinstance(decisions, dict):
        raise ReviewDataError("decisions must be the JSON object the page copies")
    audit = decisions.get("audit")
    if audit != data["audit_id"]:
        raise ReviewDataError(f"decisions are for audit '{audit}', not '{data['audit_id']}'")
    changed = decisions.get("changedFromRecommended", {})
    if not isinstance(changed, dict):
        raise ReviewDataError("decisions: 'changedFromRecommended' must be an object")
    for rid, entry in changed.items():
        row = by_id.get(rid)
        if row is None:
            raise ReviewDataError(f"decisions name an unknown finding id '{rid}'")
        decision = entry.get("decision") if isinstance(entry, dict) else None
        if row.get("short"):
            continue
        if decision not in _values(row["kind"]):
            raise ReviewDataError(f"finding {rid}: decision '{decision}' is not one of {_values(row['kind'])}")
        result[rid] = decision
    return result


def _load(path: str) -> object:
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ReviewDataError(f"{path}: not valid JSON ({exc})") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or resolve the md-domain audit review page.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="validate the review data and write index.html")
    b.add_argument("--data", required=True)
    b.add_argument("--out", required=True)
    r = sub.add_parser("resolve", help="print the decision for every finding")
    r.add_argument("--data", required=True)
    r.add_argument("--decisions", help="the page's copied decisions JSON, or - for stdin")
    args = parser.parse_args(argv)
    try:
        data = _load(args.data)
        if args.cmd == "build":
            print(build(data, Path(args.out)))
        else:
            decisions = _load(args.decisions) if args.decisions else None
            print(json.dumps(resolve(data, decisions), indent=1))
    except ReviewDataError as exc:
        print(f"review_page.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
