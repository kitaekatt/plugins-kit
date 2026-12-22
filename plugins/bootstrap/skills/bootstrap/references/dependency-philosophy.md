# Dependency Philosophy

Why bootstrap manages its own dependencies the way it does, and what that implies for manifest authors, engine maintainers, and plugin authors.

## Principles

1. **Local-first for self-contained CLI tools; respect the system for toolchains and integrations.** Small single-binary CLI tools (jq, gh, ffmpeg, uv, ripgrep-class things) we download into `~/.local/bin` and manage ourselves -- disk usage is cheap and reproducibility across machines isn't. For toolchains, ecosystem tools, and anything that integrates with the OS, we use the system install. See the "When to download vs respect" rubric below.

2. **Take responsibility for the full execution chain.** When a plugin invokes a tool, every link from "user typed `claude`" to "the binary runs" is bootstrap's responsibility -- the interpreter, the venv, the binary itself, and the path that resolves the binary's location. We do not assume any of those links exist; we ensure them.

3. **Repair PATH at the start of any process we own, and again after we modify it.** `repair_path()` reads HKLM + HKCU PATH directly from the registry via `winreg` and merges them into `os.environ["PATH"]`, dedup'd. Call it (a) at engine startup before any subprocess fan-out, and (b) immediately after any operation that may have updated registry PATH (winget installs, our own PATH-mutating remediations). Without this, an installer can update PATH in the registry but a long-running parent process keeps its stale snapshot, and rechecks miss.

4. **Find-or-download, never find-and-trust.** If a tool isn't where we put it, we download our own copy rather than asking the user to install it or trying to discover where they did. Telling a user to "restart your IDE so it picks up a new PATH" is contrary to this principle -- it makes the user responsible for a link in the chain we should own.

## When to download vs respect the system install

Not every tool fits the "we install our own copy" model. The line:

**Download our own copy** when ALL of these hold:
- Single self-contained binary (or small bundle with all deps inside)
- Under ~50 MB compressed
- No OS-level integration (no services, drivers, registry hooks, credential helpers, shell extensions)
- No shared state with the user's other tooling (no shared config, keys, tokens)
- Security-update cadence is slow and the tool isn't a common CVE target

**Respect the system install** when ANY of these hold:
- It's a toolchain or ecosystem (git, node, ruby, jdk, go, rust)
- It integrates with the OS (kernel drivers, daemons, shell extensions, credential managers, file associations)
- It's licensed or per-user-account (Perforce, anything corporate)
- The user has strong opinions about which version to use (git config, npm tokens, ssh keys all live next to it)
- It's part of OS infrastructure (curl, tar, bash, sh)
- It's in an active security-update stream (git, openssl, curl) where we'd inherit CVE-tracking duty

Applied to common tools:

| Tool | Side | Why |
|------|------|-----|
| jq, gh, ffmpeg, ripgrep, fd, fzf, uv | Download | Single binary, no integration, slow release cadence |
| Python (our standalone runtime) | Download | Deliberate runtime isolation |
| git | System | Toolchain (git-gui, ssh-keygen, msys deps), CVE stream, ssh/gpg integration |
| p4 | System | Licensed, server-coupled, IDE integrations expect the registered install |
| curl, tar | System | OS infrastructure we already depend on |
| node, npm, docker, jdk | System | Toolchain / daemon / ecosystem |
| claude | System | It's the host process running us |

The dual-path engine supports both -- per-tool choice via the `download` and `install` blocks. The choice isn't all-or-nothing; it's per tool entry.

## Implications for manifest authors

- Use the rubric above to decide whether a tool gets a `download` block (we manage our own copy under `~/.local/bin`) or only an `install` block (we use the system install, package-manager-driven).
- For download-side tools: provide `url`, `sha256`, and `archive_path` (when the URL points to an archive). Never declare a download target outside `~/.local/`. The engine assumes everything it manages lives under that prefix; placing things elsewhere defeats the cleanup, upgrade, and verify paths.
- For system-side tools: provide an `install` command per supported OS (winget, brew, apt) or `manual` if there's no unattended install. The engine will check that the tool resolves on PATH and record its absolute path -- but won't try to manage the install location.
- A failure mode named `installed_but_path_stale` (visible in bootstrap logs and fix-all guidance) means a system install ran but we still couldn't find the binary afterward. For system-side tools this usually means the installer put the binary in a location not in HKLM/HKCU Path -- the right fix is usually to add an `installPath` hint to the tool entry, not to tell the user to restart anything. For tools that fit the download rubric, the right fix is to add a `download` block so we stop relying on PATH at all.
- **Tool -> PATH linkage (owning the chain, P4 in practice).** When a tool resolves on disk (via `installPath` or a directory `which` found) but that directory is not on the persistent PATH, the engine adds the directory to PATH itself -- RC files + Windows User PATH + the live process -- rather than declaring success-and-forgetting or emitting a "restart your shell" instruction. "Present on disk but unreachable by bare name" is, for a consumer that invokes the tool by name, not installed. This is the operational form of principle 2 (own the full execution chain including the path that resolves the binary) and principle 4 (never make the user responsible for a link we own). Manifest authors get this for free: a tool entry with an `installPath` does not need a parallel `path_entries` entry to be callable. See manifest-reference.md "Tool -> PATH linkage."
- **Install exit codes are advisory; the re-check is authoritative.** Package managers exit non-zero for benign "already installed / no upgrade available" states (winget exit 43 is the canonical example). The engine therefore re-checks the tool after every install attempt regardless of exit code, and only records a failure when the tool is still unresolved afterward. Reading a non-zero install exit as failure produced false `install_failed` log lines for tools that were in fact already present.

## Structured managers vs opaque command strings

Must read when writing an install block (structured manager object vs. command string, elevated): [install-entry-forms.md](install-entry-forms.md).

## User overrides

Should read when overriding a tool entry through the layered bootstrap.json hierarchy (mirror URL, version pin, using the system install, adding an arch): [layered-overrides.md](layered-overrides.md).

## Implications for the engine

- Resolution of a managed tool should not depend on PATH lookups for correctness. **The target architecture is: store the absolute path of every managed tool during bootstrap (the location we put it), and invoke it directly from that path at use time.** PATH is a convenience for interactive shells and third-party callers; it is not a contract our own code should depend on.
- Until that migration is complete, the fallback is: `repair_path()` -> `shutil.which()` -> if missing, download to a known location under `~/.local/bin` -> record the absolute path -> use the absolute path from then on.
- Every check that may install or update a managed tool must call `repair_path()` between the install step and any subsequent `shutil.which()` recheck. The two install/recheck loops in `bootstrap_lib/engine.py` (self-setup tools and per-plugin tools) are the canonical examples.

## Current vs. target architecture

Should read when migrating a tool from package-manager install to managed download, or resolving a tool path from Python: [tool-resolution-status.md](tool-resolution-status.md).

## Why not just rely on PATH being correct?

PATH is a process-inherited environment variable. On Windows especially, a long-lived parent process (an IDE, a shell session, the user's desktop environment) captures PATH at launch and never sees later registry updates. Installers can succeed, the registry can be correct, and our process can still see a stale PATH that doesn't include the new entry. We can mitigate this with `repair_path()`, but we can't eliminate it -- and every line of code that relies on `shutil.which()` is a line that can silently fail in this exact way.

The simpler model is: don't rely on PATH for the tools we own. Store the path; use the path.
