# Current vs. target architecture

The engine is a hybrid:

- Some tools (Python, uv, jq, gh) are already downloaded and managed under `~/.local/`. These match the target architecture.
- git has only an `install` entry: winget on Windows, `manual` on macOS and Ubuntu. Tools installed this way rely on PATH and intermittently hit the `installed_but_path_stale` failure mode when the installer places the binary in a directory that isn't in HKLM/HKCU Path.

The migration direction is: move tools that fit the download rubric (Must read when deciding whether a tool moves to download: [dependency-philosophy.md](dependency-philosophy.md), "When to download vs respect the system install") to direct download under `~/.local/bin`, store their absolute paths in bootstrap state, and have callers use those absolute paths instead of relying on PATH. System-side tools such as git and p4 stay on `install`-only entries; bootstrap still records their absolute paths. Once a tool is on this model, its checks can shrink from "is it on PATH? did the install update PATH?" to "does the file exist at the path we recorded?" -- a much simpler invariant.

The design contract for this migration lives in [`docs/planning/bootstrap/tool-resolution-redesign.md`](../../../../../docs/planning/bootstrap/tool-resolution-redesign.md). Phase 1 (foundational mechanism, additive) has shipped: `bootstrap_lib/tool_paths.py` records every successfully-resolved tool's absolute path in `tool_paths.json`. Plugin Python code should use `from bootstrap_lib import tool_paths; tool_paths.resolve(tool_paths.canonical_data_dir(), "git")`. `BOOTSTRAP_BIN_<TOOL>` is not exported to the session env (removed in bootstrap 0.143.0; the razor is in [manifest-reference.md](manifest-reference.md), "What bootstrap writes to the session env"). Existing `shutil.which("git")` call sites can migrate at their own pace.
