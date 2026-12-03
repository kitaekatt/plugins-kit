"""Marketplace and plugin lifecycle operations using Claude Code CLI.

Wraps `claude plugin marketplace` and `claude plugin` commands for
marketplace and plugin management (add, remove, update, install, etc.).
"""

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import NamedTuple, Optional

from .path_check import _home
from .plugin_resolve import discover_cache_plugins, pick_registry_record


class LifecycleResult(NamedTuple):
    passed: bool
    ref: str
    message: str
    # Full CLI output for a failure. `message` is deliberately SHORT so it can
    # be printed on a collated line; `detail` is where the raw text lives for
    # the log and the pass record. Empty on success and on non-CLI failures.
    detail: str = ""


class VersionCheckResult(NamedTuple):
    up_to_date: bool
    ref: str
    installed_version: str
    latest_version: str  # empty string if unknown
    message: str


def _query_system_shell_for_claude(is_windows: bool) -> Optional[str]:
    """Ask the OS shell directly where the claude binary lives.

    This bypasses the inherited PATH (which can be stale in hook subshells --
    e.g. git-bash launched from VS Code before `npm install -g` updated the
    User PATH). On Windows we use PowerShell's Get-Command, which queries the
    Machine+User PATH from the registry. On Unix we use a login bash, which
    sources the user's profile.
    """
    try:
        if is_windows:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "$ErrorActionPreference='SilentlyContinue'; (Get-Command claude).Source"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
            )
        else:
            result = subprocess.run(
                ["bash", "-lc", "command -v claude"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
            )
        if result.returncode == 0:
            path = result.stdout.strip().strip('"').strip("'")
            if path and os.path.isfile(path):
                return path
    except (subprocess.SubprocessError, OSError, FileNotFoundError):
        pass
    return None


def _find_claude_cli() -> Optional[str]:
    """Find the claude CLI binary.

    Resolution order:
      1. CLAUDE_REAL_BIN env var (set by Claude Code at runtime)
      2. CLAUDE_CODE_EXECPATH env var (alternative set by Claude Code)
      3. shutil.which("claude") on the current PATH
      4. System shell query (PowerShell on Windows, login bash on Unix) --
         sees the real User+Machine PATH even when our process inherited a
         stale one (e.g. git-bash hook launched before `npm install -g`
         updated the Windows User PATH).
      5. Well-known install locations as a final fallback.
    """
    is_windows = sys.platform == "win32" or "MSYSTEM" in os.environ

    real_bin = os.environ.get("CLAUDE_REAL_BIN")
    if real_bin:
        if os.path.isfile(real_bin):
            return real_bin
        # Some shells strip the .cmd/.exe suffix from the env var on Windows.
        if is_windows:
            for ext in (".cmd", ".exe", ".bat"):
                candidate = real_bin + ext
                if os.path.isfile(candidate):
                    return candidate

    exec_path = os.environ.get("CLAUDE_CODE_EXECPATH")
    if exec_path and os.path.isfile(exec_path):
        return exec_path

    path = shutil.which("claude")
    if path:
        return path

    discovered = _query_system_shell_for_claude(is_windows)
    if discovered:
        return discovered

    candidates = []
    if is_windows:
        appdata = os.environ.get("APPDATA")
        localappdata = os.environ.get("LOCALAPPDATA")
        userprofile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        if appdata:
            candidates.append(os.path.join(appdata, "npm", "claude.cmd"))
            candidates.append(os.path.join(appdata, "npm", "claude.exe"))
        if localappdata:
            candidates.append(os.path.join(localappdata, "Programs", "claude", "claude.exe"))
        candidates.append(os.path.join(userprofile, ".local", "bin", "claude.exe"))
        candidates.append(os.path.join(userprofile, ".local", "bin", "claude.cmd"))
    else:
        home = os.path.expanduser("~")
        candidates.extend([
            os.path.join(home, ".local", "bin", "claude"),
            "/usr/local/bin/claude",
            "/opt/homebrew/bin/claude",
        ])

    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate

    return None


def resolve_claude_cli() -> Optional[str]:
    """Public probe: the path to the `claude` CLI, or None when unresolvable.

    Exists so a phase can ask ONCE, up front, instead of letting every
    marketplace and plugin entry rediscover the same absence. Without this the
    failure fans out: each entry independently re-resolves, independently
    fails, and independently reports, turning one missing binary into a
    numbered list of ten broken things whose ordering hides the actual cause.

    Deliberately NOT memoized. The tools phase runs before the marketplace and
    plugin phases and may install `claude` mid-pass, so a cached miss taken
    early in a pass could still be held after the install that fixed it. One
    resolution per phase is cheap; a stale negative is not.
    """
    return _find_claude_cli()


def _run_claude(args: list, timeout: int = 120, cwd: Optional[str] = None) -> tuple:
    """Run a claude CLI command. Returns (success, stdout, stderr).

    `cwd` matters for any `--scope project|local` command: the CLI resolves
    which project's settings file to write from its working directory, not
    from anything on the command line. Left unset it would inherit the engine
    process's directory, which is not necessarily the project being
    bootstrapped -- writing the entry into the wrong project's settings.json.
    """
    claude = _find_claude_cli()
    if not claude:
        return False, "", "claude CLI not found"
    # Suppress git credential prompts so marketplace updates don't block
    # non-interactive sessions when using HTTPS remotes.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        result = subprocess.run(
            [claude] + args,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env,
            cwd=cwd or None,
        )
        return result.returncode == 0, result.stdout, result.stderr
    except (subprocess.SubprocessError, OSError) as e:
        return False, "", str(e)


# Longest cause phrase we will lift verbatim out of unrecognised CLI output.
# Wider than messages.ITEM_MAX because the cause is only ever ONE clause inside
# a message, never the whole collated item.
CAUSE_MAX = 60

# Recognised failure causes, most specific first. Each entry is
# (substrings to look for in the CLI's combined output, the short cause to
# report). Matching is case-insensitive. The point is not to enumerate every
# possible error -- it is that the COMMON ones get a stable, one-clause name
# so the message surfaces stay short and the same fault reads the same way
# every session.
_CLI_ERROR_CAUSES = (
    (("permission denied (publickey)", "ssh authentication failed",
      "host key verification failed"),
     "SSH authentication failed - no access to the repository"),
    (("repository not found", "does not appear to be a git repository"),
     "repository not found"),
    (("could not resolve host", "network is unreachable", "connection timed out",
      "failed to connect", "operation timed out"),
     "network unreachable"),
    (("authentication failed", "403 forbidden", "401 unauthorized",
      "invalid credentials"),
     "authentication failed"),
    (("not found in marketplace",), "not listed in the marketplace"),
    (("already exists",), "already exists"),
    (("no space left on device",), "no space left on device"),
)


def summarize_cli_error(output: str) -> str:
    """One short, whole-clause cause for a failed CLI call.

    Raw CLI/git output is multi-line and long -- embedding it in a failure
    `message` puts the whole blob onto every message surface, once per affected
    entry (the engine collates items onto one line, so a single unbounded item
    is enough to blow up the whole display). Classify it here instead and hand
    the raw text to the caller as `detail`.

    Never truncates mid-clause and never emits an ellipsis: an unrecognised
    error falls back to a whole-clause head of its first line, or to a pointer
    at the log when even that does not fit.
    """
    text = (output or "").strip()
    if not text:
        return "no output from the CLI"
    haystack = text.lower()
    for needles, cause in _CLI_ERROR_CAUSES:
        if any(n in haystack for n in needles):
            return cause
    from .messages import derive_short
    first = text.splitlines()[0].strip()
    if len(first) <= CAUSE_MAX:
        return first
    return derive_short(first, CAUSE_MAX) or "see the bootstrap log"


# Causes (as named in _CLI_ERROR_CAUSES) that mean "this user cannot reach the
# repository". A private repository the user lacks access to reports "not
# found", so that cause counts.
SSH_AUTH_CAUSE = "SSH authentication failed - no access to the repository"
ACCESS_CAUSES = (
    SSH_AUTH_CAUSE,
    "repository not found",
    "authentication failed",
)


def access_hint(result, auth_help: str) -> str:
    """The manifest's `auth_help` text when ``result`` failed on access, else "".

    ``result`` is a failed LifecycleResult from a marketplace CLI call; its
    message carries the classified cause. Any other cause (network, disk,
    already exists) and an absent ``auth_help`` give "".
    """
    text = (auth_help or "").strip() if isinstance(auth_help, str) else ""
    if not text or result is None:
        return ""
    message = getattr(result, "message", "") or ""
    if any(cause in message for cause in ACCESS_CAUSES):
        return text
    return ""


_GITHUB_SSH_SOURCE = re.compile(
    r"^(?:git@github\.com:|ssh://git@github\.com/)"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9._-]*)/(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?$"
)


def github_ssh_source(source) -> Optional[tuple]:
    """(owner, insteadOf prefix) for a GitHub SSH source address, else None.

    Accepts `git@github.com:<owner>/<repo>[.git]` and
    `ssh://git@github.com/<owner>/<repo>[.git]`. The prefix is the form git must
    rewrite to HTTPS for that owner only.
    """
    if not isinstance(source, str):
        return None
    text = source.strip()
    match = _GITHUB_SSH_SOURCE.match(text)
    if not match:
        return None
    owner = match.group("owner")
    if text.startswith("ssh://"):
        return owner, f"ssh://git@github.com/{owner}/"
    return owner, f"git@github.com:{owner}/"


def is_ssh_auth_failure(result) -> bool:
    """True when a failed marketplace CLI result was classified as SSH auth."""
    message = getattr(result, "message", "") or ""
    return SSH_AUTH_CAUSE in message


def _run_tool(args: list, timeout: int = 60) -> tuple:
    """Run `gh` or `git`; (returncode, combined output). Tests replace this."""
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
        )
        return result.returncode, _combined_output(result.stdout, result.stderr)
    except (subprocess.SubprocessError, OSError) as e:
        return 1, str(e)


def enable_https_fallback(source: str) -> tuple:
    """Make github.com/<owner>/ reachable over HTTPS with the gh login.

    Returns (ok, owner, note). Touches the user's global git config only after
    `gh auth status` succeeds: `gh auth setup-git --hostname github.com`
    (idempotent), then one owner-scoped
    `url."https://github.com/<owner>/".insteadOf` value, added only when that
    exact value is absent. Never rewrites the whole host.
    """
    parsed = github_ssh_source(source)
    if parsed is None:
        return False, "", "source is not a GitHub SSH address"
    owner, prefix = parsed
    if shutil.which("gh") is None:
        return False, owner, "gh is not installed"
    rc, out = _run_tool(["gh", "auth", "status", "--hostname", "github.com"])
    if rc != 0:
        return False, owner, f"gh is not logged in to github.com ({out[:200]})"
    rc, out = _run_tool(["gh", "auth", "setup-git", "--hostname", "github.com"])
    if rc != 0:
        return False, owner, f"gh auth setup-git failed ({out[:200]})"
    key = f"url.https://github.com/{owner}/.insteadOf"
    rc, out = _run_tool(["git", "config", "--global", "--get-all", key])
    if rc not in (0, 1):
        return False, owner, f"git config read failed ({out[:200]})"
    if prefix not in out.splitlines():
        rc, out = _run_tool(["git", "config", "--global", "--add", key, prefix])
        if rc != 0:
            return False, owner, f"git config write failed ({out[:200]})"
    return True, owner, ""


def _cli_failure(verb: str, ref: str, output: str) -> LifecycleResult:
    """A failed CLI operation: short classified message, raw output in detail."""
    return LifecycleResult(
        passed=False, ref=ref,
        message=f"{verb} failed ({summarize_cli_error(output)})",
        detail=(output or "").strip(),
    )


def _combined_output(*outputs: str) -> str:
    """Combine CLI output streams for classification and diagnostic detail."""
    return "\n".join(part.strip() for part in outputs if part and part.strip())


# --- Marketplace operations ---

def check_marketplace_exists(name: str) -> LifecycleResult:
    """Check if a marketplace is registered and cloned in known_marketplaces.json.

    A marketplace entry without installLocation means the JSON entry exists
    (e.g. from json_entries merge) but the repo hasn't been cloned yet.
    """
    km_path = os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
    try:
        with open(km_path, "r") as f:
            data = json.load(f)
        install_location = data.get(name, {}).get("installLocation", "")
        if install_location and os.path.isdir(install_location):
            return LifecycleResult(passed=True, ref=name, message="marketplace exists")
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return LifecycleResult(passed=False, ref=name, message="marketplace not found")


def add_marketplace(source_url: str, name: str = "") -> LifecycleResult:
    """Add a marketplace via `claude plugin marketplace add`."""
    ok, stdout, stderr = _run_claude(["plugin", "marketplace", "add", source_url])
    ref = name or source_url
    if ok:
        return LifecycleResult(passed=True, ref=ref, message="marketplace added")
    return _cli_failure("add", ref, _combined_output(stdout, stderr))


def remove_marketplace(name: str) -> LifecycleResult:
    """Remove a marketplace via `claude plugin marketplace remove`."""
    ok, stdout, stderr = _run_claude(["plugin", "marketplace", "remove", name])
    if ok:
        return LifecycleResult(passed=True, ref=name, message="marketplace removed")
    return _cli_failure("remove", name, _combined_output(stdout, stderr))


def check_marketplace_current(name: str) -> LifecycleResult:
    """Check if a marketplace clone is up to date with its remote.

    Does a git fetch and compares local HEAD to remote tracking branch.
    Returns passed=True if already current, passed=False if behind.
    """
    km_path = os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
    try:
        with open(km_path, "r") as f:
            data = json.load(f)
        install_loc = data.get(name, {}).get("installLocation", "")
        if not install_loc or not os.path.isdir(install_loc):
            return LifecycleResult(passed=False, ref=name, message="clone not found")
    except (FileNotFoundError, json.JSONDecodeError):
        return LifecycleResult(passed=False, ref=name, message="known_marketplaces.json not found")

    try:
        # Fetch latest from remote
        fetch_proc = _git(["fetch", "--quiet"], install_loc, timeout=60)
        if fetch_proc.returncode != 0:
            return LifecycleResult(
                passed=False, ref=name,
                message=f"git fetch failed: {fetch_proc.stderr.strip()}",
            )
        # Compare local HEAD to upstream. Check returncodes (B17): a repo
        # without an upstream tracking branch makes `rev-parse @{u}` fail,
        # which used to read as remote="" != local -> "updates available" ->
        # a doomed update attempt every pass. Treat "can't determine" as
        # current rather than stale.
        local_proc = _git(["rev-parse", "HEAD"], install_loc, timeout=10)
        remote_proc = _git(["rev-parse", "@{u}"], install_loc, timeout=10)
        if local_proc.returncode != 0:
            return LifecycleResult(passed=True, ref=name, message="cannot read local HEAD; skipping update check")
        if remote_proc.returncode != 0:
            return LifecycleResult(passed=True, ref=name, message="no upstream tracking branch; skipping update check")
        if local_proc.stdout.strip() == remote_proc.stdout.strip():
            return LifecycleResult(passed=True, ref=name, message="up to date")
        return LifecycleResult(passed=False, ref=name, message="updates available")
    except (subprocess.SubprocessError, OSError) as e:
        return LifecycleResult(passed=False, ref=name, message=f"check failed: {e}")


def update_marketplace(name: str = "") -> LifecycleResult:
    """Update a marketplace via `claude plugin marketplace update`.

    Falls back to `git pull` when the CLI fails with "already exists" -- a known
    Claude Code CLI bug where `plugin marketplace update` attempts `git clone`
    into a directory that already contains the marketplace clone.
    """
    args = ["plugin", "marketplace", "update"]
    if name:
        args.append(name)
    ok, stdout, stderr = _run_claude(args)
    ref = name or "all"
    if ok:
        return LifecycleResult(passed=True, ref=ref, message="marketplace updated")

    # Fallback: if the CLI tried to clone into an existing directory, git pull directly.
    combined = _combined_output(stdout, stderr)
    if "already exists" in combined and name:
        km_path = os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
        try:
            with open(km_path, "r") as f:
                km_data = json.load(f)
            install_loc = km_data.get(name, {}).get("installLocation", "")
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            install_loc = ""

        if install_loc:
            try:
                pull = subprocess.run(
                    ["git", "pull"],
                    cwd=install_loc, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                )
                if pull.returncode == 0:
                    return LifecycleResult(passed=True, ref=ref, message="marketplace updated (git pull fallback)")
                return _cli_failure(
                    "git pull fallback", ref,
                    _combined_output(pull.stdout, pull.stderr),
                )
            except (subprocess.SubprocessError, OSError) as e:
                return LifecycleResult(passed=False, ref=ref, message=f"git pull fallback error: {e}")

    return _cli_failure("update", ref, combined)


# --- Marketplace pin operations ---
#
# A `pin` on a bootstrap.json marketplaces entry snapshots the ENTIRE
# marketplace clone at a git committish (SHA or tag). Pinning the whole repo
# (rather than per-plugin versions) keeps shared libraries and inter-plugin
# dependencies mutually consistent by construction.
#
# Semantics worth stating once:
# - A pin freezes FUTURE drift but never downgrades plugins already past the
#   snapshot (check_plugin_version is directional and never downgrades).
# - The first session after pinning can race Claude Code's own marketplace
#   auto-update once (CC may refresh the clone before the engine forces
#   autoUpdate=false); the pin re-checkout self-heals on the next pass.
# - Pin state is recorded in a marker file (default:
#   ~/.claude/plugins/data/plugins-kit/bootstrap/marketplace_pins.json), one
#   JSON object keyed by marketplace name:
#     {"<name>": {"pin": "<as-declared>", "resolved_sha": "...",
#                 "prior_auto_update": <bool|null>}}
#   prior_auto_update is recorded only the FIRST time a pin is applied (the
#   pre-pin known_marketplaces.json autoUpdate value) and restored on unpin.


class PinResult(NamedTuple):
    passed: bool
    ref: str      # marketplace name (or the pin committish for clone-level checks)
    status: str   # "pinned" | "already_pinned" | "pin_mismatch" | "unpinned" | "error"
    sha: str      # resolved commit SHA (empty when resolution failed)
    message: str


_AUTO_UPDATE_UNREADABLE = object()


def _git(args: list, cwd: str, timeout: int = 30) -> subprocess.CompletedProcess:
    """Run a git command in `cwd`. Never raises; failures come back as returncode != 0.

    GIT_TERMINAL_PROMPT=0 suppresses credential prompts so fetches don't block
    non-interactive sessions (same discipline as _run_claude).
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            ["git"] + args,
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )
    except (subprocess.SubprocessError, OSError) as e:
        return subprocess.CompletedProcess(args=["git"] + args, returncode=1, stdout="", stderr=str(e))


def default_pins_path() -> str:
    """Default location of the marketplace pin marker file."""
    return os.path.expanduser("~/.claude/plugins/data/plugins-kit/bootstrap/marketplace_pins.json")


def load_pin_markers(pins_path: Optional[str] = None) -> dict:
    """Load the pin marker file. Missing or invalid file reads as no pins."""
    path = pins_path or default_pins_path()
    try:
        with open(path, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def save_pin_markers(markers: dict, pins_path: Optional[str] = None) -> None:
    """Write the pin marker file atomically (parent dirs created as needed)."""
    from .atomic_write import write_atomic
    path = pins_path or default_pins_path()
    write_atomic(path, json.dumps(markers, indent=2) + "\n")


def marketplace_install_location(name: str, km_path: Optional[str] = None) -> str:
    """Return the marketplace clone directory recorded in known_marketplaces.json."""
    path = km_path or os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
    try:
        with open(path, "r") as f:
            data = json.load(f)
        return data.get(name, {}).get("installLocation", "")
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return ""


def resolve_pin(clone_dir: str, pin: str) -> tuple:
    """Resolve a committish to a full commit SHA in the clone. Returns (sha, error).

    An unknown committish triggers a `git fetch` and one retry -- the pin may
    name a commit/tag published after the clone's last fetch.
    """
    proc = _git(["rev-parse", "--verify", f"{pin}^{{commit}}"], clone_dir, timeout=10)
    if proc.returncode == 0:
        return proc.stdout.strip(), ""
    _git(["fetch", "--quiet"], clone_dir, timeout=60)
    proc = _git(["rev-parse", "--verify", f"{pin}^{{commit}}"], clone_dir, timeout=10)
    if proc.returncode == 0:
        return proc.stdout.strip(), ""
    return "", (
        f"cannot resolve pin '{pin}' in {clone_dir} (even after git fetch) - "
        "check the SHA/tag, or remove the pin from bootstrap.json"
    )


def check_marketplace_pin(clone_dir: str, pin: str) -> PinResult:
    """Check whether the clone's HEAD is at the resolved pin SHA."""
    sha, err = resolve_pin(clone_dir, pin)
    if not sha:
        return PinResult(passed=False, ref=pin, status="error", sha="", message=err)
    head_proc = _git(["rev-parse", "HEAD"], clone_dir, timeout=10)
    if head_proc.returncode != 0:
        return PinResult(
            passed=False, ref=pin, status="error", sha=sha,
            message=f"cannot read HEAD in {clone_dir}: {head_proc.stderr.strip()}",
        )
    if head_proc.stdout.strip() == sha:
        return PinResult(passed=True, ref=pin, status="already_pinned", sha=sha,
                         message=f"already at {sha[:8]}")
    return PinResult(passed=False, ref=pin, status="pin_mismatch", sha=sha,
                     message=f"HEAD {head_proc.stdout.strip()[:8]} != pin {sha[:8]}")


def _force_auto_update_false(km_path: str, name: str) -> object:
    """Set autoUpdate=false for `name` in known_marketplaces.json.

    Returns the PRIOR autoUpdate value (True/False, or None when the key or
    entry was absent). Writes only when the value actually changes -- the
    registry's mtime arms the SessionStart cooldown's registry-change bypass,
    so a no-op rewrite every pinned session would re-arm a full bootstrap pass
    every session (same discipline as ensure_registry_scope). Atomic write.
    """
    try:
        with open(km_path, "r") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return _AUTO_UPDATE_UNREADABLE
    if not isinstance(data, dict):
        return _AUTO_UPDATE_UNREADABLE
    entry = data.get(name)
    if not isinstance(entry, dict):
        return _AUTO_UPDATE_UNREADABLE
    prior = entry.get("autoUpdate") if "autoUpdate" in entry else None
    if entry.get("autoUpdate") is not False:
        entry["autoUpdate"] = False
        from .atomic_write import write_atomic
        try:
            write_atomic(km_path, json.dumps(data, indent=2) + "\n")
        except OSError:
            return _AUTO_UPDATE_UNREADABLE
    return prior


def _restore_auto_update(km_path: str, name: str, value: Optional[bool]) -> bool:
    """Restore or delete autoUpdate. Return False when metadata cannot be changed."""
    try:
        with open(km_path, "r") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return False
    if not isinstance(data, dict):
        return False
    entry = data.get(name)
    if not isinstance(entry, dict):
        return False
    if value is None:
        if "autoUpdate" not in entry:
            return True
        del entry["autoUpdate"]
    elif entry.get("autoUpdate") != value:
        entry["autoUpdate"] = value
    else:
        return True
    try:
        from .atomic_write import write_atomic
        write_atomic(km_path, json.dumps(data, indent=2) + "\n")
    except OSError:
        return False
    return True


def apply_marketplace_pin(name: str, pin: str, clone_dir: Optional[str] = None,
                          pins_path: Optional[str] = None,
                          km_path: Optional[str] = None) -> PinResult:
    """Ensure the marketplace clone is checked out at `pin` and record the marker.

    Steps: resolve the pin (fetch + retry on a miss) -> `git checkout --detach`
    when HEAD differs (already-at-pin is a no-op) -> force autoUpdate=false in
    known_marketplaces.json -> upsert the marker entry. prior_auto_update is
    captured only on the FIRST pin application; re-pins update pin/resolved_sha
    but never overwrite the recorded prior value.
    """
    km_path = km_path or os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
    if clone_dir is None:
        clone_dir = marketplace_install_location(name, km_path)
    if not clone_dir or not os.path.isdir(clone_dir):
        return PinResult(
            passed=False, ref=name, status="error", sha="",
            message=(
                f"marketplace clone not found at '{clone_dir or '<unregistered>'}' - "
                "register the marketplace first (claude plugin marketplace add <source>) "
                "or remove the pin"
            ),
        )

    check = check_marketplace_pin(clone_dir, pin)
    if check.status == "error":
        return PinResult(passed=False, ref=name, status="error", sha=check.sha, message=check.message)
    sha = check.sha
    status = "already_pinned"
    if not check.passed:
        co = _git(["checkout", "--detach", sha], clone_dir, timeout=30)
        if co.returncode != 0:
            return PinResult(
                passed=False, ref=name, status="error", sha=sha,
                message=f"git checkout --detach {sha[:8]} failed: {co.stderr.strip()}",
            )
        status = "pinned"

    # Keep Claude Code's own marketplace refresh from pulling the clone off
    # the pin. Capture the pre-pin value for restoration on unpin.
    prior = _force_auto_update_false(km_path, name)
    if prior is _AUTO_UPDATE_UNREADABLE:
        return PinResult(
            passed=False, ref=name, status="error", sha=sha,
            message="cannot read or update known_marketplaces.json; pin not recorded",
        )

    markers = load_pin_markers(pins_path)
    entry = markers.get(name)
    if not isinstance(entry, dict):
        markers[name] = {
            "pin": pin, "resolved_sha": sha,
            "prior_auto_update": prior,
            "prior_auto_update_present": prior is not None,
        }
        try:
            save_pin_markers(markers, pins_path)
        except OSError as exc:
            return PinResult(
                passed=False, ref=name, status="error", sha=sha,
                message=f"could not record marketplace pin: {exc}",
            )
    elif entry.get("pin") != pin or entry.get("resolved_sha") != sha:
        entry["pin"] = pin
        entry["resolved_sha"] = sha
        try:
            save_pin_markers(markers, pins_path)
        except OSError as exc:
            return PinResult(
                passed=False, ref=name, status="error", sha=sha,
                message=f"could not record marketplace pin: {exc}",
            )

    return PinResult(passed=True, ref=name, status=status, sha=sha, message=f"pinned at {sha[:8]}")


def _default_branch(clone_dir: str) -> str:
    """Resolve the clone's default branch: origin/HEAD, else probe master/main."""
    proc = _git(["symbolic-ref", "refs/remotes/origin/HEAD"], clone_dir, timeout=10)
    if proc.returncode == 0:
        branch = proc.stdout.strip().rsplit("/", 1)[-1]
        if branch:
            return branch
    for candidate in ("master", "main"):
        if _git(["rev-parse", "--verify", f"refs/heads/{candidate}"], clone_dir, timeout=10).returncode == 0:
            return candidate
    return ""


def release_marketplace_pin(name: str, clone_dir: Optional[str] = None,
                            pins_path: Optional[str] = None,
                            km_path: Optional[str] = None) -> PinResult:
    """Release a recorded pin: restore the default branch, autoUpdate, and marker.

    The caller (engine) runs the normal update path afterwards; this function
    only puts the clone back on its branch and unwinds the pin's bookkeeping.
    A recorded prior_auto_update of null/absent leaves the current autoUpdate
    value alone. The marker entry is removed only on success, so a failed
    release retries on the next pass.
    """
    km_path = km_path or os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
    if clone_dir is None:
        clone_dir = marketplace_install_location(name, km_path)

    markers = load_pin_markers(pins_path)
    entry = markers.get(name)
    if not isinstance(entry, dict):
        return PinResult(passed=True, ref=name, status="unpinned", sha="",
                         message="no pin recorded (nothing to release)")

    if not clone_dir or not os.path.isdir(clone_dir):
        return PinResult(
            passed=False, ref=name, status="error", sha="",
            message=f"marketplace clone not found at '{clone_dir or '<unregistered>'}' - cannot restore branch",
        )

    branch = _default_branch(clone_dir)
    if not branch:
        return PinResult(
            passed=False, ref=name, status="error", sha="",
            message=(
                "cannot determine default branch (origin/HEAD unset, no master/main) - "
                "check out the branch manually in the clone and re-run bootstrap"
            ),
        )
    co = _git(["checkout", branch], clone_dir, timeout=30)
    if co.returncode != 0:
        return PinResult(
            passed=False, ref=name, status="error", sha="",
            message=f"git checkout {branch} failed: {co.stderr.strip()}",
        )

    prior = entry.get("prior_auto_update")
    # Legacy markers with prior_auto_update=None mean "leave it alone".
    # New markers add an explicit presence bit for an originally absent key.
    prior_present = entry.get("prior_auto_update_present", True)
    if prior is not None:
        restored = _restore_auto_update(km_path, name, prior)
    elif prior_present is False:
        restored = _restore_auto_update(km_path, name, None)
    else:
        restored = True
    if not restored:
        return PinResult(
            passed=False, ref=name, status="error", sha="",
            message="cannot restore autoUpdate in known_marketplaces.json; pin marker retained",
        )

    del markers[name]
    try:
        save_pin_markers(markers, pins_path)
    except OSError as exc:
        return PinResult(
            passed=False, ref=name, status="error", sha="",
            message=f"could not remove marketplace pin marker: {exc}",
        )
    return PinResult(passed=True, ref=name, status="unpinned", sha="", message=f"restored {branch}")


def pinned_marketplace_sha(name: str, pins_path: Optional[str] = None) -> str:
    """Short resolved SHA a marketplace is pinned at, or '' when not pinned."""
    entry = load_pin_markers(pins_path).get(name)
    if not isinstance(entry, dict):
        return ""
    return (entry.get("resolved_sha") or "")[:8]


def remove_marketplace_pin_marker(name: str, pins_path: Optional[str] = None) -> PinResult:
    """Remove a marketplace pin marker after the marketplace is removed."""
    markers = load_pin_markers(pins_path)
    if not isinstance(markers.get(name), dict):
        return PinResult(True, name, "unpinned", "", "no pin marker")
    del markers[name]
    try:
        save_pin_markers(markers, pins_path)
    except OSError as exc:
        return PinResult(
            False, name, "error", "",
            f"could not remove marketplace pin marker: {exc}",
        )
    return PinResult(True, name, "unpinned", "", "pin marker removed")


# --- Plugin operations ---


class RegistryEntries(NamedTuple):
    data: Optional[dict]
    entries: object
    error: str = ""


def _registry_entries(plugin_ref: str) -> RegistryEntries:
    """Read both registry key forms with one error policy."""
    ip_path = os.path.expanduser("~/.claude/plugins/installed_plugins.json")
    try:
        with open(ip_path, "r") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return RegistryEntries(None, [], f"registry unreadable: {exc}")
    if not isinstance(data, dict):
        return RegistryEntries(data, [])
    plugins = data.get("plugins", {})
    if not isinstance(plugins, dict):
        return RegistryEntries(data, [])
    cli_ref = _to_cli_ref(plugin_ref)
    for key in (cli_ref, plugin_ref):
        if key in plugins:
            return RegistryEntries(data, plugins[key])
    return RegistryEntries(data, [])


def _enabled_plugin_refs() -> set:
    """Return enabled user-scope plugin refs in CLI key form."""
    settings_path = os.path.expanduser("~/.claude/settings.json")
    try:
        with open(settings_path, "r") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return set()
    enabled = data.get("enabledPlugins", {}) if isinstance(data, dict) else {}
    if not isinstance(enabled, dict):
        return set()
    return {_to_cli_ref(ref) for ref, value in enabled.items() if value is True}


def check_plugin_installed(plugin_ref: str) -> LifecycleResult:
    """Check for a usable registry record or an enabled cached plugin.

    Args:
        plugin_ref: Plugin reference in marketplace:plugin format
    """
    lookup = _registry_entries(plugin_ref)
    record = pick_registry_record(lookup.entries)
    if isinstance(record, dict) and os.path.isdir(record.get("installPath") or ""):
        return LifecycleResult(passed=True, ref=plugin_ref, message="installed")

    cli_ref = _to_cli_ref(plugin_ref)
    plugins_root = os.path.expanduser("~/.claude/plugins")
    cached = discover_cache_plugins(plugins_root, _enabled_plugin_refs())
    cached_record = pick_registry_record(cached.get(cli_ref, []))
    if isinstance(cached_record, dict) and os.path.isdir(cached_record.get("installPath") or ""):
        return LifecycleResult(passed=True, ref=plugin_ref, message="installed")
    return LifecycleResult(passed=False, ref=plugin_ref, message="not installed")


# --- Scope-aware installed inventory ---


class InventoryError(RuntimeError):
    """The installed inventory could not be read reliably.

    Raised for a corrupt registry or settings file and for a registry record
    whose scope is missing or unknown. An inventory that guessed past one of
    these would report "not installed" for something that is, and the callers
    install or uninstall on that answer.
    """


_INSTALL_SCOPES = ("user", "project", "local")


def norm_project_path(path: str) -> str:
    """Normalize a project path the way Claude Code compares ``projectPath``.

    Mirrors ``norm_path`` in the spiritcrossing ``ensure-bootstrap.sh``:
    backslashes to slashes, repeated slashes collapsed, an MSYS ``/d/x`` form
    to ``D:/x``, an upper-case drive letter, one trailing slash dropped. The
    rest of the path is NOT case-folded: Claude Code matches it exactly, so a
    record for ``D:/Dev/x`` does not apply to a session in ``D:/dev/x``.
    """
    p = re.sub(r"/+", "/", path.replace("\\", "/"))
    if re.fullmatch(r"/[A-Za-z]/.*", p):
        p = p[1] + ":" + p[2:]
    elif re.fullmatch(r"/[A-Za-z]", p):
        p = p[1] + ":"
    if re.match(r"[A-Za-z]:", p):
        p = p[0].upper() + p[1:]
    if p.endswith("/"):
        p = p[:-1]
    return p


@dataclass(frozen=True)
class Install:
    """One install of a plugin that applies to the current project.

    Fields:
      scope        "user", "project" or "local" -- the registry record's scope,
                   or, for a cache-derived install, the settings file that
                   enables the plugin.
      project_path The record's projectPath, normalized (norm_project_path);
                   "" when the record carries none. A user record may carry
                   one (the claude-code#79892 chimera); it is kept for
                   diagnostics.
      install_path Existing directory holding the plugin code.
      source       "registry" (installed_plugins.json) or "cache" (registry v2
                   empty; found by scanning the plugin cache).
      version      The record's version ("" when unknown).
      dormant      True for a registry record that no settings file of its own
                   scope enables. plugin_installs omits these unless asked.
      record_cwd   The record's own projectPath spelling, set only for a local
                   record that plugin_installs matched case-insensitively
                   (fold_project_case) and whose spelling differs from the
                   project's; "" otherwise. It is the directory an uninstall
                   must run in: see uninstall_installs.

    ``mutation_key`` is what an uninstall changes: ``(scope, project_path)``
    for project and local, ``("user", "")`` for user (a user uninstall has no
    project). Installs with an equal key are one uninstall.
    """

    scope: str
    project_path: str
    install_path: str
    source: str
    version: str = ""
    dormant: bool = False
    record_cwd: str = ""

    @property
    def mutation_key(self) -> tuple:
        return (self.scope, "" if self.scope == "user" else self.project_path)


def _read_enabled_plugins(settings_path: str) -> dict:
    """The ``enabledPlugins`` map of one settings file ({} if file or key is absent)."""
    try:
        with open(settings_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise InventoryError(f"cannot read settings file {settings_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InventoryError(f"settings file {settings_path} root is not an object")
    enabled = data.get("enabledPlugins", {})
    if not isinstance(enabled, dict):
        raise InventoryError(f"settings file {settings_path}: enabledPlugins is not an object")
    return enabled


def _enabling_scopes(cli_ref: str, home: str, project_dir: Optional[str]) -> dict:
    """Map scope -> True when that scope's own settings file enables the plugin."""
    paths = {"user": os.path.join(home, ".claude", "settings.json")}
    if project_dir:
        paths["project"] = os.path.join(project_dir, ".claude", "settings.json")
        paths["local"] = os.path.join(project_dir, ".claude", "settings.local.json")
    return {
        scope: _read_enabled_plugins(path).get(cli_ref) is True
        for scope, path in paths.items()
    }


def _registry_records_for(plugin_ref: str, home: str) -> list:
    """EVERY registry record for the ref, under both key forms, uncollapsed."""
    registry_path = os.path.join(home, ".claude", "plugins", "installed_plugins.json")
    try:
        with open(registry_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise InventoryError(f"cannot read registry {registry_path}: {exc}") from exc
    plugins = data.get("plugins", {}) if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        raise InventoryError(f"registry {registry_path}: plugins is not an object")
    records = []
    for key in dict.fromkeys((_to_cli_ref(plugin_ref), plugin_ref)):
        entry = plugins.get(key)
        if entry is None:
            continue
        if isinstance(entry, dict):
            entry = [entry]
        if not isinstance(entry, list) or not all(isinstance(e, dict) for e in entry):
            raise InventoryError(f"registry {registry_path}: records for {key} are malformed")
        records.extend(entry)
    return records


def plugin_installs(
    plugin_ref: str, project_dir: Optional[str], include_dormant: bool = False,
    fold_project_case: bool = False,
) -> list:
    """Every usable install of a plugin that applies to this project.

    Unlike check_plugin_installed (one record, any scope), this returns each
    applicable install so a caller can ask scope-aware questions and uninstall
    them all. A record is dropped when:
      * its installPath is not an existing directory (stale);
      * it is a local or project record whose projectPath is not this project
        (compared with norm_project_path; a record with no projectPath cannot
        match);
      * it is a user record carrying a projectPath that is not this project;
      * (unless include_dormant) no settings file of its own scope enables the
        plugin: a registry record nothing enables is "dormant", not installed.

    ``fold_project_case`` is for an uninstall and takes effect on win32 only:
    a LOCAL record whose projectPath differs from this project only in letter
    case is then kept, with ``record_cwd`` set to its own spelling. Claude
    Code keys local installs by exact projectPath text, but on Windows the
    two spellings name one directory, so the record is this project's
    leftover. Every other comparison, and every other platform, stays exact.

    When the registry holds no record for the ref at all (registry v2 with an
    empty "plugins" map), the plugin cache is scanned instead and one Install
    is returned per settings file that enables the plugin, ordered local,
    project, user. Order otherwise follows the registry.

    Raises InventoryError for an unreadable registry or settings file or a
    record with a missing or unknown scope.
    """
    cli_ref = _to_cli_ref(plugin_ref)
    home = _home()
    project = norm_project_path(project_dir) if project_dir else None
    fold_case = fold_project_case and sys.platform == "win32"
    enabled = _enabling_scopes(cli_ref, home, project_dir)
    records = _registry_records_for(plugin_ref, home)

    installs = []
    for record in records:
        scope = record.get("scope")
        if scope not in _INSTALL_SCOPES:
            raise InventoryError(f"registry record for {plugin_ref} has scope {scope!r}: {record}")
        install_path = record.get("installPath") or ""
        if not os.path.isdir(install_path):
            continue
        record_project = norm_project_path(record["projectPath"]) if record.get("projectPath") else ""
        record_cwd = ""
        if scope == "user":
            if record_project and record_project != project:
                continue
        elif not record_project or record_project != project:
            if not (fold_case and scope == "local" and project is not None
                    and record_project.casefold() == project.casefold()):
                continue
            record_cwd = record["projectPath"]
        dormant = not enabled.get(scope, False)
        if dormant and not include_dormant:
            continue
        installs.append(Install(
            scope=scope, project_path=record_project, install_path=install_path,
            source="registry", version=str(record.get("version") or ""), dormant=dormant,
            record_cwd=record_cwd,
        ))
    if records:
        return installs

    cached = discover_cache_plugins(os.path.join(home, ".claude", "plugins"), {cli_ref})
    for record in cached.get(cli_ref, []):
        install_path = record.get("installPath") or ""
        if not os.path.isdir(install_path):
            continue
        for scope in ("local", "project", "user"):
            if enabled.get(scope, False):
                installs.append(Install(
                    scope=scope, project_path=project if scope != "user" else "",
                    install_path=install_path, source="cache",
                    version=str(record.get("version") or ""),
                ))
    return installs


def _run_claude_scoped(args, scope: str, project_dir: Optional[str]):
    """Run a scope-targeted `claude plugin ...` command, guarding its settings write.

    The CLI rewrites the scope's settings.json via tmp+rename. That fails with
    EPERM when the target is read-only -- the normal on-disk state of a
    Perforce-controlled file -- so make it writable first, and put back the
    original line endings the CLI's reserialisation would otherwise churn.
    See settings_writable for why `p4 edit` is preferred over a bare chmod.
    """
    from .settings_writable import (
        ensure_writable, preserve_line_endings, release_if_unchanged,
        settings_path_for_scope,
    )

    settings_path = settings_path_for_scope(scope, project_dir)
    prep = ensure_writable(settings_path)
    try:
        with preserve_line_endings(settings_path):
            # Run IN project_dir so the CLI writes the same settings file we just
            # made writable -- see _run_claude on why cwd is load-bearing here.
            ok, stdout, stderr = _run_claude(args, cwd=project_dir)
    finally:
        release_if_unchanged(settings_path)
    if not ok and not prep.ok:
        stderr = f"{stderr.strip()} (settings file not writable: {prep.detail})"
    return ok, stdout, stderr


def install_plugin(
    plugin_ref: str, scope: str = "user", project_dir: Optional[str] = None
) -> LifecycleResult:
    """Install a plugin via `claude plugin install`.

    Args:
        plugin_ref: Plugin reference in marketplace:plugin format
        scope: Installation scope (user, project, local)
        project_dir: Project root, needed to locate the settings file a
            project/local-scope install writes
    """
    # Claude CLI uses plugin@marketplace format
    cli_ref = _to_cli_ref(plugin_ref)
    ok, stdout, stderr = _run_claude_scoped(
        ["plugin", "install", cli_ref, "--scope", scope], scope, project_dir
    )
    if ok:
        return LifecycleResult(passed=True, ref=plugin_ref, message="installed")
    return _cli_failure("install", plugin_ref, _combined_output(stdout, stderr))


def uninstall_plugin(
    plugin_ref: str, scope: str, project_dir: Optional[str] = None
) -> LifecycleResult:
    """Uninstall a plugin at one scope via `claude plugin uninstall`.

    Mirrors install_plugin. Only "user" and "local" are accepted: the CLI
    rewrites the scope's settings file, and project scope is the TRACKED
    ``.claude/settings.json`` that the runtime never writes (a shared file; a
    project install is reported to the user, not removed). Asking for it is a
    caller bug and raises ValueError rather than editing the shared file.
    ``local`` needs ``project_dir``, which is also the command's cwd; ``user``
    runs without one.
    """
    if scope not in ("user", "local"):
        raise ValueError(
            f"uninstall_plugin: scope {scope!r} is not allowed; only 'user' and "
            "'local' (the runtime never writes the tracked project settings.json)"
        )
    if scope == "local" and not project_dir:
        raise ValueError("uninstall_plugin: scope 'local' requires project_dir")
    cli_ref = _to_cli_ref(plugin_ref)
    ok, stdout, stderr = _run_claude_scoped(
        ["plugin", "uninstall", cli_ref, "--scope", scope], scope,
        project_dir if scope == "local" else None,
    )
    if ok:
        return LifecycleResult(passed=True, ref=plugin_ref, message="uninstalled")
    return _cli_failure("uninstall", plugin_ref, _combined_output(stdout, stderr))


def uninstall_installs(
    plugin_ref: str, installs: list, project_dir: Optional[str]
) -> list:
    """Uninstall every given Install, one command per distinct mutation.

    Installs sharing a ``mutation_key`` are one uninstall: a chimera user
    record plus a normal user record, or two local records for this project,
    run a single command. A local Install with ``record_cwd`` runs in that
    directory instead of ``project_dir``: the CLI finds a local record by the
    exact text of its working directory, so only the record's own spelling
    reaches it. Returns one LifecycleResult per key, in first-seen
    order; the plugin is gone when all of them passed. A project-scope Install
    raises ValueError (see uninstall_plugin) -- the caller lists it as
    unsatisfied instead of passing it here.
    """
    for install in installs:
        if install.scope == "project":
            # Refuse the whole batch before any command runs.
            raise ValueError(
                f"uninstall_installs: project-scope install of {plugin_ref} "
                "cannot be uninstalled by the runtime (tracked project settings.json)"
            )
    results = []
    seen = set()
    for install in installs:
        key = install.mutation_key
        if key in seen:
            continue
        seen.add(key)
        results.append(uninstall_plugin(
            plugin_ref, install.scope, install.record_cwd or project_dir))
    return results


def _recorded_scope(cli_ref: str, plugin_ref: str) -> str:
    """Scope the registry says a plugin is actually installed at ("" if unknown)."""
    rec = pick_registry_record(_registry_entries(plugin_ref).entries)
    if rec is not None:
        return rec.get("scope", "") or ""
    return ""


def update_plugin(
    plugin_ref: str, scope: str = "user", project_dir: Optional[str] = None
) -> LifecycleResult:
    """Update a plugin via `claude plugin update`, at the scope it lives at.

    Update where it lives, not where the manifest wishes it lived. The CLI
    resolves the plugin by scope and refuses outright ("Plugin X is not
    installed at scope user") when the passed scope differs from the recorded
    one -- so passing the caller's DESIRED scope wedges updates forever for a
    genuinely project-scoped install. The registry's authoritative record
    (pick_registry_record, which prefers the non-projectPath shape) decides;
    `scope` is only the fallback for a registry with no usable record
    (registry-v2's empty "plugins" map). Scope correction is a separate
    concern -- see ensure_registry_scope / the scope-remediation path.

    The resolved scope drives BOTH the --scope arg and _run_claude_scoped, so
    the settings file made writable is the one the CLI actually rewrites.
    """
    cli_ref = _to_cli_ref(plugin_ref)
    scope = _recorded_scope(cli_ref, plugin_ref) or scope
    ok, stdout, stderr = _run_claude_scoped(
        ["plugin", "update", cli_ref, "--scope", scope], scope, project_dir
    )
    if ok:
        return LifecycleResult(passed=True, ref=plugin_ref, message="updated")
    return _cli_failure("update", plugin_ref, _combined_output(stdout, stderr))


class ScopeSyncResult(NamedTuple):
    passed: bool
    ref: str
    added: bool     # a pathless user-scope record was ADDED (a remediation)
    refused: bool   # an add was warranted but declined (no install evidence)
    message: str


def _has_pathless_record_at(entries, scope: str) -> bool:
    """True when some record has the given scope and carries no projectPath."""
    return any(
        isinstance(e, dict) and not e.get("projectPath") and e.get("scope") == scope
        for e in entries
    )


def _derive_user_record(entries):
    """Build a pathless user-scope record from the ref's authoritative record.

    Copies only the fields that identify the installed code (installPath,
    version, gitCommitSha). Nothing is invented: if the ref has no usable
    record, or its installPath is not on disk, there is no evidence the
    plugin is installed and we return None rather than assert an install.
    """
    rec = pick_registry_record(entries)
    if not isinstance(rec, dict):
        return None
    install_path = rec.get("installPath") or ""
    if not install_path or not os.path.isdir(install_path):
        return None
    new_rec = {"scope": "user", "installPath": install_path}
    for field in ("version", "gitCommitSha"):
        if rec.get(field):
            new_rec[field] = rec[field]
    return new_rec


def ensure_registry_scope(plugin_ref: str, desired_scope: str) -> ScopeSyncResult:
    """Ensure installed_plugins.json records the plugin at the desired scope.

    The CLI reads scope from this file for update/uninstall commands.
    If the scope is stale (e.g., says 'project' when the plugin is actually
    at 'user' scope), CLI commands fail. This fixes the data before we run them.

    Two remediations, in order:

    1. REWRITE the scope of an existing pathless record (the original
       behavior). Records carrying projectPath are never touched, and the
       rewrite never targets scope "project" -- see the guard below.
    2. ADD a pathless user-scope record when none exists (claude-code#81706).
       When a plugin is enabled at BOTH user and project scope, Claude Code
       writes ONLY a project-scoped record. The user-level enablement then has
       no record satisfying it, so the plugin reads as enabled-but-uninstalled
       in every project except the bound one -- surfacing as a misleading
       `Plugin "X" not cached at <path>` against a path that exists. Rewriting
       the project record's scope in place is NOT the fix (it manufactures the
       user-scope+projectPath chimera of claude-code#79892), so we add a
       well-formed sibling and leave every existing record byte-identical.

    Returns ScopeSyncResult. ``added`` is True only for remediation 2;
    ``refused`` is True when remediation 2 was warranted but declined for lack
    of install evidence. The caller must surface an action entry for either,
    and for ``passed`` False -- an unrepaired defect that logs nothing is
    indistinguishable from a healthy machine.

    Write discipline: the registry is shared with Claude Code itself and its
    mtime arms the SessionStart cooldown's registry-change bypass, so we only
    write when an entry actually changed (a no-op rewrite every pass would
    re-arm a full bootstrap pass every session), and we write atomically
    (tmp + os.replace) so a crash mid-write can't truncate the file every
    plugin depends on.
    """
    cli_ref = _to_cli_ref(plugin_ref)
    lookup = _registry_entries(plugin_ref)
    if lookup.error:
        return ScopeSyncResult(False, plugin_ref, False, False, lookup.error)
    data = lookup.data
    entries = lookup.entries
    if not entries:
        return ScopeSyncResult(True, plugin_ref, False, False, "not in registry")
    if not isinstance(data, dict) or not isinstance(entries, list):
        return ScopeSyncResult(False, plugin_ref, False, False, "registry entry malformed")
    try:
        changed = False
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("projectPath"):
                # Never scope-flip a record carrying projectPath: stamping
                # scope onto it manufactures the user-scope+projectPath
                # chimera that wedges updates (claude-code#79892).
                continue
            if desired_scope == "project":
                # Every record reaching here is PATHLESS, so stamping
                # scope "project" onto it manufactures the orphan shape --
                # a project install with no project -- that registry_repair's
                # rule 2 deletes on the next pass. Composed, that is
                # flip-then-delete: a legitimate user-scope install record
                # destroyed across two passes, and (when another manifest
                # declares the same ref at user scope) remediation 2 re-adds
                # it, so the pair oscillates forever, rewriting the registry
                # and re-arming a full bootstrap pass every session. Same
                # narrowness as remediation 2 below, for the same reason.
                continue
            if entry.get("scope") != desired_scope:
                entry["scope"] = desired_scope
                changed = True

        message = f"rewrote stale scope to {desired_scope}" if changed else "scope in sync"
        added = False
        refused = False
        # Remediation 2 is USER-SCOPE ONLY. A pathless record at scope
        # "project" is malformed by definition -- a project install is defined
        # by the project it belongs to -- and is exactly the orphan shape
        # registry_repair.py removes. Adding one would manufacture the invalid
        # record we reported upstream, so this path never runs for any other
        # desired scope.
        if (
            desired_scope == "user"
            and isinstance(entries, list)
            and not _has_pathless_record_at(entries, "user")
        ):
            new_rec = _derive_user_record(entries)
            if new_rec is None:
                # A machine still carrying the defect that we decided NOT to
                # repair. Report it so the skip is logged rather than silent
                # (engine-internals.md: every check must log its outcome).
                refused = True
                message = (
                    "missing user-scope registry record not added: no usable "
                    "source record (installPath missing on disk); left as-is"
                )
            else:
                # Insert FIRST: Claude Code resolves entries[0], and it is not
                # established whether that pick is scope-aware when a
                # project-scoped record precedes a user-scoped one. A pathless
                # user record is valid in EVERY project, including the bound
                # one, so leading with it is correct under either semantics.
                entries.insert(0, new_rec)
                added = True
                changed = True
                message = (
                    f"added missing user-scope registry record "
                    f"(version {new_rec.get('version', 'unknown')}; "
                    f"was recorded only at project scope, claude-code#81706)"
                )

        if not changed:
            # already correct, leave the file (and its mtime) alone
            return ScopeSyncResult(True, plugin_ref, False, refused, message)
        from .atomic_write import write_atomic
        ip_path = os.path.expanduser("~/.claude/plugins/installed_plugins.json")
        write_atomic(ip_path, json.dumps(data, indent=2) + "\n")
        return ScopeSyncResult(True, plugin_ref, added, refused, message)
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return ScopeSyncResult(
            False, plugin_ref, False, False, f"registry unreadable: {exc}"
        )


def _to_cli_ref(plugin_ref: str) -> str:
    """Convert marketplace:plugin to plugin@marketplace format for CLI."""
    if ":" in plugin_ref:
        marketplace, plugin_name = plugin_ref.split(":", 1)
        return f"{plugin_name}@{marketplace}"
    return plugin_ref


def _version_greater(a: str, b: str) -> bool:
    """Return True if version a > version b using simple numeric tuple comparison."""
    def _parse(v: str):
        parts = []
        for p in v.split("."):
            try:
                parts.append(int(p))
            except ValueError:
                parts.append(0)
        return tuple(parts)
    return _parse(a) > _parse(b)


def check_plugin_version(plugin_ref: str) -> VersionCheckResult:
    """Check if the installed plugin version matches the latest marketplace version.

    Returns up_to_date=True if current or version cannot be determined.
    Returns up_to_date=False only when a definitive newer version is available.
    """
    marketplace = plugin_ref.split(":", 1)[0] if ":" in plugin_ref else None
    plugin_name = plugin_ref.split(":", 1)[1] if ":" in plugin_ref else plugin_ref

    # Get installed version
    installed_version = ""
    rec = pick_registry_record(_registry_entries(plugin_ref).entries)
    if rec is not None:
        installed_version = rec.get("version", "")

    if not installed_version:
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version="", latest_version="",
            message="not installed (skipping version check)",
        )

    if not marketplace:
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version=installed_version, latest_version="",
            message=f"version {installed_version} (no marketplace)",
        )

    # Get latest version from marketplace index
    km_path = os.path.expanduser("~/.claude/plugins/known_marketplaces.json")
    latest_version = ""
    try:
        with open(km_path, "r") as f:
            km_data = json.load(f)
        install_location = km_data.get(marketplace, {}).get("installLocation", "")
        if install_location:
            mkt_path = os.path.join(install_location, ".claude-plugin", "marketplace.json")
            with open(mkt_path, "r") as f:
                mkt_data = json.load(f)
            for entry in mkt_data.get("plugins", []):
                if entry.get("name") == plugin_name:
                    latest_version = entry.get("version", "")
                    break
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass

    if not latest_version:
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version=installed_version, latest_version="",
            message=f"version {installed_version} (marketplace version unknown)",
        )

    if installed_version == latest_version:
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version=installed_version, latest_version=latest_version,
            message=f"version {installed_version} (current)",
        )

    # Compare versions directionally -- only outdated if latest > installed
    if not _version_greater(latest_version, installed_version):
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version=installed_version, latest_version=latest_version,
            message=f"version {installed_version} (newer than marketplace {latest_version})",
        )

    return VersionCheckResult(
        up_to_date=False, ref=plugin_ref,
        installed_version=installed_version, latest_version=latest_version,
        message=f"installed {installed_version}, latest {latest_version}",
    )


def check_plugin_min_version(plugin_ref: str, min_version: str) -> VersionCheckResult:
    """Check whether the installed plugin version satisfies a minimum version constraint.

    Returns up_to_date=True when the constraint is satisfied (installed >= min_version),
    when the plugin is not installed (skipped), or when min_version is empty. Returns
    up_to_date=False only when the installed version is definitively older than required.

    Version comparison is numeric-semver only (see _version_greater): dotted numeric
    parts are compared as int tuples; non-numeric parts coerce to 0. Pre-release
    suffixes and other non-numeric tags are not supported.
    """
    if not min_version:
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version="", latest_version=min_version,
            message="no min_version declared",
        )

    installed_version = ""
    rec = pick_registry_record(_registry_entries(plugin_ref).entries)
    if rec is not None:
        installed_version = rec.get("version", "")

    if not installed_version:
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version="", latest_version=min_version,
            message="not installed (skipping min_version check)",
        )

    # Satisfied when installed == min_version or installed > min_version.
    if installed_version == min_version or _version_greater(installed_version, min_version):
        return VersionCheckResult(
            up_to_date=True, ref=plugin_ref,
            installed_version=installed_version, latest_version=min_version,
            message=f"installed {installed_version} satisfies >= {min_version}",
        )

    return VersionCheckResult(
        up_to_date=False, ref=plugin_ref,
        installed_version=installed_version, latest_version=min_version,
        message=f"installed {installed_version} < required {min_version}",
    )


def check_plugin_enabled(plugin_ref: str) -> LifecycleResult:
    """Check if a plugin is currently enabled in settings.json enabledPlugins."""
    cli_ref = _to_cli_ref(plugin_ref)
    settings_path = os.path.expanduser("~/.claude/settings.json")
    try:
        with open(settings_path, "r") as f:
            data = json.load(f)
        if data.get("enabledPlugins", {}).get(cli_ref) is True:
            return LifecycleResult(passed=True, ref=plugin_ref, message="enabled")
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return LifecycleResult(passed=False, ref=plugin_ref, message="not enabled")


def check_plugin_enabled_at_scope(plugin_ref: str, scope: str, project_dir: str = None) -> LifecycleResult:
    """Check if a plugin is enabled at a specific scope by reading the settings file directly.

    Instead of trusting installed_plugins.json (which can have stale scope metadata),
    this reads the actual settings file for the requested scope.

    Args:
        plugin_ref: Plugin reference in marketplace:plugin format
        scope: Desired scope (user, project, local)
        project_dir: Project directory (required for project and local scope)
    """
    cli_ref = _to_cli_ref(plugin_ref)
    home = os.environ.get("HOME") or os.path.expanduser("~")

    if scope == "user":
        settings_path = os.path.join(home, ".claude", "settings.json")
    elif scope == "project" and project_dir:
        settings_path = os.path.join(project_dir, ".claude", "settings.json")
    elif scope == "local" and project_dir:
        settings_path = os.path.join(project_dir, ".claude", "settings.local.json")
    else:
        return LifecycleResult(passed=False, ref=plugin_ref, message=f"unknown scope '{scope}' or missing project_dir")

    try:
        with open(settings_path, "r") as f:
            data = json.load(f)
        if data.get("enabledPlugins", {}).get(cli_ref) is True:
            return LifecycleResult(passed=True, ref=plugin_ref, message=f"enabled at {scope} scope")
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return LifecycleResult(passed=False, ref=plugin_ref, message=f"not enabled at {scope} scope")


def enable_plugin_at_scope(
    plugin_ref: str, scope: str, project_dir: Optional[str] = None
) -> LifecycleResult:
    """Write the `enabledPlugins` entry a scope-targeted install should have written.

    `claude plugin install --scope X` short-circuits with "already installed"
    whenever the registry records scope X -- WITHOUT writing the settings
    entry that actually enables the plugin. If the registry and the settings
    file ever disagree (a half-applied install; an earlier failed write), the
    CLI can no longer repair it: bootstrap re-installs every session, the CLI
    no-ops, the check fails again, forever, and nothing is ever reported
    because the install "succeeded". This closes that loop by writing the
    entry directly -- the same end state the CLI produces.

    Edits surgically (the file's other keys, ordering, indentation and line
    endings are left alone) because the target is frequently a shared,
    source-controlled settings.json.

    REFUSES to overwrite an explicit `false` at USER or PROJECT scope. A missing entry and
    an entry set to `false` are different things: the first is an install that
    never finished writing its enablement, which is exactly what this function
    exists to repair; the second is somebody having turned the plugin off, and
    convergence must not undo a decision. Repairing it silently is worse than
    leaving it broken -- the user disables a plugin, the next prompt in any live
    session re-enables it, and nothing explains why. The refusal is reported to the caller so it
    surfaces as an issue to fix rather than passing as a no-op.
    """
    from .settings_writable import (
        ensure_writable, preserve_line_endings, release_if_unchanged,
        settings_path_for_scope,
    )

    cli_ref = _to_cli_ref(plugin_ref)
    settings_path = settings_path_for_scope(scope, project_dir)
    if not settings_path:
        return LifecycleResult(
            passed=False, ref=plugin_ref,
            message=f"cannot resolve settings file for scope '{scope}'",
        )

    prep = ensure_writable(settings_path)
    if not prep.ok:
        return LifecycleResult(
            passed=False, ref=plugin_ref,
            message=f"settings file not writable: {prep.detail}",
        )

    try:
        if os.path.isfile(settings_path):
            with open(settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = {}
        if not isinstance(data, dict):
            raise ValueError("settings root is not an object")
        existing = data.get("enabledPlugins")
        if (
            scope in ("user", "project")
            and isinstance(existing, dict)
            and existing.get(cli_ref) is False
        ):
            # Explicit opt-out, not a half-finished install. See the docstring:
            # absent means "never written" (repair it), false means "turned off"
            # (leave it, and say so).
            return LifecycleResult(
                passed=False, ref=plugin_ref,
                message=(
                    "disabled at {0} scope by an explicit false entry in "
                    "{1}; not re-enabling automatically -- remove the entry, or "
                    "set it to true, to turn it back on".format(scope, settings_path)
                ),
            )
        data.setdefault("enabledPlugins", {})[cli_ref] = True
        os.makedirs(os.path.dirname(settings_path), exist_ok=True)
        with preserve_line_endings(settings_path):
            with open(settings_path, "w", encoding="utf-8") as f:
                # ensure_ascii=False: the default would rewrite every non-ASCII
                # character already in the file as a \uXXXX escape, turning a
                # two-line change into a diff across unrelated settings.
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.write("\n")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return LifecycleResult(
            passed=False, ref=plugin_ref, message=f"could not enable at {scope} scope: {exc}",
        )
    finally:
        release_if_unchanged(settings_path)

    return LifecycleResult(
        passed=True, ref=plugin_ref, message=f"enabled at {scope} scope",
    )


def enable_plugin_in_claude(plugin_ref: str) -> LifecycleResult:
    """Enable a plugin in Claude Code via `claude plugin enable`."""
    cli_ref = _to_cli_ref(plugin_ref)
    ok, stdout, stderr = _run_claude(["plugin", "enable", cli_ref])
    if ok:
        return LifecycleResult(passed=True, ref=plugin_ref, message="enabled in Claude Code")
    return _cli_failure("enable", plugin_ref, _combined_output(stdout, stderr))


def disable_plugin_at_scope(
    plugin_ref: str, scope: str, project_dir: Optional[str] = None
) -> LifecycleResult:
    """Disable a plugin by writing the enabled state at the requested scope."""
    from .settings_writable import (
        ensure_writable, preserve_line_endings, release_if_unchanged,
        settings_path_for_scope,
    )

    settings_path = settings_path_for_scope(scope, project_dir)
    if not settings_path:
        return LifecycleResult(
            False, plugin_ref, f"cannot resolve settings file for scope '{scope}'"
        )
    prep = ensure_writable(settings_path)
    if not prep.ok:
        return LifecycleResult(False, plugin_ref, f"settings file not writable: {prep.detail}")
    try:
        if os.path.isfile(settings_path):
            with open(settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = {}
        if not isinstance(data, dict):
            raise ValueError("settings root is not an object")
        data.setdefault("enabledPlugins", {})[_to_cli_ref(plugin_ref)] = False
        os.makedirs(os.path.dirname(settings_path), exist_ok=True)
        with preserve_line_endings(settings_path):
            with open(settings_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.write("\n")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return LifecycleResult(False, plugin_ref, f"could not disable at {scope} scope: {exc}")
    finally:
        release_if_unchanged(settings_path)
    return LifecycleResult(True, plugin_ref, f"disabled at {scope} scope")


def disable_plugin_in_claude(plugin_ref: str) -> LifecycleResult:
    """Disable a plugin in Claude Code via `claude plugin disable`."""
    cli_ref = _to_cli_ref(plugin_ref)
    ok, stdout, stderr = _run_claude(["plugin", "disable", cli_ref])
    if ok:
        return LifecycleResult(passed=True, ref=plugin_ref, message="disabled in Claude Code")
    return _cli_failure("disable", plugin_ref, _combined_output(stdout, stderr))
