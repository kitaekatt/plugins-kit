"""Permanent spare paths and the proof that a checkout's setup is current."""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import worktrees as wt
from worktree_config import Pool, Step
from worktree_safety import output_path

SPARE_FIRST_WORDS = (
    "amber", "aspen", "birch", "bluebell", "bright", "cedar", "clover", "coral",
    "dawn", "fern", "frost", "gold", "ivy", "jade", "lark", "light", "maple",
    "mint", "mist", "opal", "orchid", "pine", "plum", "quartz", "rain", "reed",
    "rose", "sage", "silver", "spruce", "stone", "willow",
)
SPARE_LAST_WORDS = (
    "bay", "bell", "bloom", "bough", "brook", "cairn", "cloud", "cove", "creek",
    "dove", "field", "finch", "flame", "gleam", "glow", "grove", "haven", "hill",
    "isle", "kite", "lake", "leaf", "moon", "nest", "path", "ridge", "roof", "shore",
    "song", "spirit", "star", "trail",
)
SPARE_NAMES = tuple(f"{first}-{last}" for first in SPARE_FIRST_WORDS for last in SPARE_LAST_WORDS)


def spare_path(namespace: Path, records: Sequence[dict[str, Any]]) -> Path:
    """Select an unregistered name while the caller holds the claim lock."""
    reserved = {Path(row["path"]).name.casefold() for row in records
                if row["state"] not in {"removed", "retired-duplicate"}}
    reserved.update(child.name.casefold() for child in namespace.iterdir())
    available = [name for name in SPARE_NAMES if name not in reserved]
    if not available:
        raise ValueError(f"No unused stable spare name in {namespace}")
    return namespace / secrets.choice(available)


def checkout_env(record: dict[str, Any]) -> dict[str, str] | None:
    """The project checkout hook can leave managed preparation to Git Kit."""
    return {"GIT_KIT_MANAGES_SETUP": "1"} if record.get("stable_path") else None


def definitions(config: Pool) -> dict[str, str]:
    """Track command changes and input mappings independently of pool settings."""
    return {step.id: hashlib.sha256(json.dumps([
        step.model_dump(mode="json"), sorted(path for path, ids in config.rerun_files.items() if step.id in ids),
    ], sort_keys=True).encode()).hexdigest() for step in config.setup}


def inputs(config: Pool, path: Path) -> dict[str, str]:
    return {name: wt.git(path, "rev-parse", f"HEAD:{name}") for name in config.rerun_files}


def output_ready(path: Path, name: str) -> bool:
    """A prepared output is local to this checkout and can be used directly."""
    target = output_path(path, Path(name))
    return not target.is_symlink() and not target.is_junction() and target.exists()


def steps_to_refresh(record: dict[str, Any], config: Pool, inputs: dict[str, str]) -> list[Step]:
    previous = record["setup"]
    old_inputs = previous.get("inputs", {})
    changed = {identifier for name, ids in config.rerun_files.items()
               if old_inputs.get(name) != inputs[name] for identifier in ids}
    if not record.get("stable_path"):
        return [step for step in config.setup if step.path_bound or step.id in changed]
    proof = previous.get("final_path_result", {})
    if record.get("error") or not proof.get("passed") or proof.get("path") != record["path"]:
        return config.setup
    path = Path(record["path"])
    current = definitions(config)
    old = previous.get("definitions", {})
    return [step for step in config.setup if step.id in changed or current[step.id] != old.get(step.id)
            or any(not output_ready(path, output) for output in step.recreate)]
