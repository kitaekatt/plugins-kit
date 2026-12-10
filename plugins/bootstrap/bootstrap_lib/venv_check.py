"""Python venv validation and remediation."""

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .result import Result


def _venv_result(passed: bool, message: str, venv_path: str, remediation_cmd: Optional[str] = None) -> Result:
    """Result for venv checks: subject is the venv path."""
    return Result(
        passed=passed,
        subject=venv_path,
        message=message,
        remediation_cmd=remediation_cmd,
    )


_FINDER_IMPORT_RE = re.compile(r"\bimport\s+(__editable___[A-Za-z0-9_]+_finder)\b")


def site_packages_dirs(venv_path: str) -> List[Path]:
    """Every site-packages directory inside a venv (Windows and POSIX layouts)."""
    venv = Path(venv_path)
    dirs: List[Path] = []
    win = venv / "Lib" / "site-packages"
    if win.is_dir():
        dirs.append(win)
    posix_lib = venv / "lib"
    if posix_lib.is_dir():
        for entry in sorted(posix_lib.iterdir()):
            candidate = entry / "site-packages"
            if candidate.is_dir():
                dirs.append(candidate)
    return dirs


def _normalize(path: Path) -> str:
    """Resolve links and case so two spellings of one directory compare equal.

    Load-bearing: ``~/.claude`` is a symlink or junction on many machines, so
    the same cache directory is recorded under several spellings. Comparing the
    raw strings would report every plugin on such a machine as stale.
    """
    return os.path.normcase(os.path.realpath(str(path)))


def _is_inside(child: Path, parent: Path) -> bool:
    """True when ``child`` is ``parent`` or lives beneath it."""
    c = _normalize(child)
    p = _normalize(parent)
    return c == p or c.startswith(p + os.sep)


def _read_editable_paths(pth: Path) -> Tuple[List[Path], Optional[str]]:
    """Extract the source paths an editable-install ``.pth`` resolves to.

    Two shapes are produced by the build backends in use:

    - direct: the file's lines are bare filesystem paths appended to sys.path.
    - finder: the file is an ``import __editable___<name>_finder; ...install()``
      one-liner, and the sibling finder module holds a ``MAPPING`` dict of
      package name -> source directory.

    Returns ``(paths, error)``. A non-None ``error`` means the file could not be
    understood and must be left alone.
    """
    try:
        text = pth.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [], f"unreadable: {exc}"

    finder_names = _FINDER_IMPORT_RE.findall(text)
    if finder_names:
        paths: List[Path] = []
        for finder_name in finder_names:
            finder_py = pth.parent / f"{finder_name}.py"
            if not finder_py.is_file():
                return [], f"finder module {finder_name}.py not found"
            mapping, error = _read_finder_mapping(finder_py)
            if error:
                return [], error
            paths.extend(mapping)
        if not paths:
            return [], f"finder module for {finder_names[0]} records no paths"
        return paths, None

    paths = []
    for line in text.splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("import ") or entry.startswith("from "):
            # An executable line that is not the known finder shape.
            return [], "unrecognized executable .pth line"
        paths.append(Path(entry))
    if not paths:
        return [], "no paths recorded"
    return paths, None


def _read_finder_mapping(finder_py: Path) -> Tuple[List[Path], Optional[str]]:
    """Read the ``MAPPING`` literal out of an editable finder module.

    Parsed with ``ast`` rather than imported: the module is third-party
    generated code and a check must never execute it.
    """
    try:
        tree = ast.parse(finder_py.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError) as exc:
        return [], f"{finder_py.name} could not be parsed: {exc}"

    for node in tree.body:
        targets = []
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
            value = node.value
        elif isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        if "MAPPING" not in targets or value is None:
            continue
        try:
            mapping = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return [], f"{finder_py.name} MAPPING is not a literal"
        if not isinstance(mapping, dict):
            return [], f"{finder_py.name} MAPPING is not a dict"
        return [Path(str(v)) for v in mapping.values()], None
    return [], f"{finder_py.name} declares no MAPPING"


def scan_editable_installs(
    venv_path: str, project_dir: str
) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """Find editable installs in a venv that no longer point at ``project_dir``.

    A plugin's venv lives at a version-independent path while its source lives
    in a version-keyed cache directory, so an editable install written for one
    version keeps resolving to that version's directory after the plugin
    updates. The old directory is still on disk, so the import succeeds and the
    venv silently serves the previous release's code.

    Detection is a containment test, not an equality test: build backends record
    a package subdirectory (``<project_dir>/lib``) rather than the project root,
    and both are legitimate.

    Fails closed. A ``.pth`` whose recorded paths cannot be determined is
    reported as unreadable and never treated as stale, so an unfamiliar shape
    produces a note rather than a rewritten venv.

    Returns:
        ``(stale, unreadable)``, each a list of ``(pth_name, detail)``.
    """
    stale: List[Tuple[str, str]] = []
    unreadable: List[Tuple[str, str]] = []
    project = Path(project_dir)
    for site_dir in site_packages_dirs(venv_path):
        for pth in sorted(site_dir.glob("__editable__*.pth")):
            paths, error = _read_editable_paths(pth)
            if error:
                unreadable.append((pth.name, error))
                continue
            outside = [p for p in paths if not _is_inside(p, project)]
            if outside:
                stale.append((
                    pth.name,
                    f"points at {outside[0]}, expected under {project_dir}",
                ))
    return stale, unreadable


# Seconds each venv probe (python starts; one module imports) may run. The
# timeout bounds a HUNG interpreter, not a slow one: on a loaded machine `import
# mcp` took 16 s wall for 1.5 s of CPU, and a short limit reported that healthy
# venv as broken.
_PROBE_TIMEOUT_SECONDS = 60

# Exit status the import probe uses for "imports, but only as a namespace
# package that should be a regular one". Any other nonzero status is an
# ordinary import failure.
_PROBE_NAMESPACE_EXIT = 3

# Runs inside the venv's own interpreter (stdlib only). A package directory
# that has lost its __init__.py imports as a namespace package: no error, no
# ``__file__``, and none of the package's names. A bare ``import`` therefore
# passes while every use of the package fails. A module with a ``__path__`` and
# no ``__file__`` is a namespace package, which is legitimate only when nothing
# says it should be a regular package. Two observations say so, and either is
# enough:
#   1. the directory holds module files (.py, .pyd, .so) directly. A namespace
#      by design holds only sub-packages, so loose modules beside a missing
#      __init__.py are the remains of a regular package.
#   2. an installed dist-info RECORD lists ``<name>/__init__.py``. The
#      distribution shipped an __init__.py and it is gone, which also catches a
#      directory emptied completely.
# A package that is a namespace by design ships no __init__.py, so neither
# observation fires for it. A module with no ``__path__`` (builtins such as
# ``sys``) is never suspect.
_IMPORT_PROBE = """
import importlib, os, sys
name = sys.argv[1]
mod = importlib.import_module(name)
paths = list(getattr(mod, "__path__", None) or ())
if getattr(mod, "__file__", None) is None and paths:
    rel = name.replace(".", "/")
    reasons = []
    for d in paths:
        try:
            loose = sorted(n for n in os.listdir(d)
                           if n.endswith((".py", ".pyd", ".so"))
                           and os.path.isfile(os.path.join(d, n)))
        except OSError:
            continue
        if loose:
            reasons.append("%s holds %s but no __init__.py" % (d, ", ".join(loose[:3])))
    for entry in sys.path:
        try:
            items = os.listdir(entry)
        except OSError:
            continue
        for item in sorted(items):
            if not item.endswith(".dist-info"):
                continue
            try:
                with open(os.path.join(entry, item, "RECORD"), encoding="utf-8",
                          errors="replace") as handle:
                    lines = handle.read().splitlines()
            except OSError:
                continue
            if any(line.startswith(rel + "/__init__.py,") for line in lines):
                reasons.append("%s lists %s/__init__.py, which is missing" % (item, rel))
    if reasons:
        print("; ".join(reasons))
        sys.exit(__EXIT__)
""".replace("__EXIT__", str(_PROBE_NAMESPACE_EXIT))


def check_venv(plugin_data_dir: str, plugin_root: str, check_imports: List[str],
               extras: Sequence[str] = (), venv_path: Optional[str] = None) -> Result:
    """Check if a Python venv exists and required imports are available.

    Also fails when an editable install still points outside ``plugin_root``
    (see ``scan_editable_installs``): such a venv passes every import while
    serving a superseded source directory, so only the recorded path reveals it.

    Args:
        plugin_data_dir: Plugin data directory (venv lives at <data_dir>/.venv)
        plugin_root: Plugin root directory (for uv sync --project)
        check_imports: List of module names to try importing

    Returns:
        Result with pass/fail and optional remediation command
    """
    venv_path = venv_path or os.path.join(plugin_data_dir, ".venv")
    _extra_flags = "".join(f" --extra {e}" for e in extras)
    remediation = f"uv sync --project {plugin_root}{_extra_flags}"

    # Check venv directory exists
    if not os.path.isdir(venv_path):
        return _venv_result(
            passed=False,
            message=f"venv not found at {venv_path}",
            venv_path=venv_path,
            remediation_cmd=remediation,
        )

    # Find python binary
    python_bin = _find_python(venv_path)
    if not python_bin:
        return _venv_result(
            passed=False,
            message=f"no python binary in {venv_path}",
            venv_path=venv_path,
            remediation_cmd=remediation,
        )

    # Check python works
    try:
        proc = subprocess.run(
            [python_bin, "-c", "import sys; sys.exit(0)"],
            capture_output=True, timeout=_PROBE_TIMEOUT_SECONDS,
        )
        if proc.returncode != 0:
            raise subprocess.SubprocessError(f"exit code {proc.returncode}")
    except (subprocess.SubprocessError, OSError):
        return _venv_result(
            passed=False,
            message=f"python binary not functional at {python_bin}",
            venv_path=venv_path,
            remediation_cmd=remediation,
        )

    # Check each import
    for module in check_imports:
        try:
            result = subprocess.run(
                [python_bin, "-c", _IMPORT_PROBE, module],
                capture_output=True, timeout=_PROBE_TIMEOUT_SECONDS,
            )
            if result.returncode == _PROBE_NAMESPACE_EXIT:
                why = result.stdout.decode("utf-8", errors="replace").strip()
                return _venv_result(
                    passed=False,
                    message=(
                        f"import {module} resolved to a namespace package with no "
                        f"__init__.py (half-installed package): {why}"
                    ),
                    venv_path=venv_path,
                    remediation_cmd=remediation,
                )
            if result.returncode != 0:
                return _venv_result(
                    passed=False,
                    message=f"import {module} failed in venv",
                    venv_path=venv_path,
                    remediation_cmd=remediation,
                )
        except subprocess.TimeoutExpired:
            # Not shown broken, only unproven: the import did not finish in time.
            # Still a failure (an unverified import must not pass), but the
            # message states what happened instead of "failed to check".
            return _venv_result(
                passed=False,
                message=(f"import {module} timed out after "
                         f"{_PROBE_TIMEOUT_SECONDS} s (machine busy?)"),
                venv_path=venv_path,
                remediation_cmd=remediation,
            )
        except (subprocess.SubprocessError, OSError):
            return _venv_result(
                passed=False,
                message=f"failed to check import {module}",
                venv_path=venv_path,
                remediation_cmd=remediation,
            )

    # An editable install pinned to a superseded source directory imports
    # cleanly, so it survives every check above; it has to be detected on the
    # recorded path rather than on behavior.
    stale, unreadable = scan_editable_installs(venv_path, plugin_root)
    if stale:
        detail = "; ".join(f"{name} {why}" for name, why in stale)
        return _venv_result(
            passed=False,
            message=f"stale editable install: {detail}",
            venv_path=venv_path,
            remediation_cmd=remediation,
        )

    message = f"venv ok ({len(check_imports)} imports verified)"
    if unreadable:
        # Verbose-only, and deliberately not a failure: an unparsed .pth is left
        # exactly as found.
        notes = "; ".join(f"{name}: {why}" for name, why in unreadable)
        message += f" [editable install left alone - {notes}]"
    return _venv_result(
        passed=True,
        message=message,
        venv_path=venv_path,
    )


def venv_python(venv_path: str) -> Optional[str]:
    """Find the python binary in a venv."""
    candidates = [
        os.path.join(venv_path, "bin", "python"),
        os.path.join(venv_path, "Scripts", "python.exe"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


_find_python = venv_python


def _venv_sync_stamp_path(venv_path: str) -> Path:
    """Return the dependency-content stamp path beside the venv."""
    return Path(venv_path).parent / ".venv.sync.sha256"


def _read_stamp(path: Path) -> Optional[str]:
    """Read a stamp without allowing a filesystem race to escape a check."""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _project_content_hash(
    project_dir: str, targets: Sequence[Tuple[str, str]] = ()
) -> Optional[str]:
    """Hash the dependency declarations that control ``uv sync``.

    ``targets`` are the ``(distribution, version)`` pairs the released-package
    ledger resolved for this project (``package_targets``). They are folded in
    AFTER the files, so a project with no registered package hashes exactly as
    it did before targets existed (no venv re-syncs because of the fold), and a
    new release inside a requirement's range changes the hash without any
    change to ``pyproject.toml`` or ``uv.lock``.
    """
    digest = hashlib.sha256()
    found = False
    for name in ("pyproject.toml", "uv.lock"):
        path = Path(project_dir) / name
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        try:
            content = path.read_bytes()
        except FileNotFoundError:
            digest.update(b"MISSING\0")
            continue
        except OSError:
            return None
        found = True
        digest.update(content)
        digest.update(b"\0")
    for dist, version in sorted(targets):
        digest.update(f"target\0{dist}\0{version}\0".encode("utf-8"))
    return digest.hexdigest() if found else None


# ---------------------------------------------------------------------------
# Released-package targets (the ledger fold)
# ---------------------------------------------------------------------------
#
# A plugin that declares a first-party package registered in the marketplace's
# ``data/package-targets.json`` ledger (for example ``katsoft-llm-kit``) gets the
# highest released version its requirement admits, with no plugin release. The
# requirement is the only input the plugin authors, and it is restricted to one
# form so this stdlib-only code can read it exactly:
#
#     name[extras]>=A.B[.C],<N
#
# ``>=`` states the lowest version the plugin's code needs; ``<N`` is the next
# major version, so minors arrive automatically and a major needs a plugin
# release that raises N. scripts/_packages.py enforces the same form at publish.

_RESTRICTED_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
_RESTRICTED_RE = re.compile(
    r"^\s*(?P<name>" + _RESTRICTED_NAME + r")\s*"
    r"(?:\[(?P<extras>[A-Za-z0-9._,\s-]*)\])?\s*"
    r">=\s*(?P<lo>\d+(?:\.\d+){1,2})\s*,\s*<\s*(?P<hi>\d+)\s*$"
)
_REQ_NAME_RE = re.compile(r"^\s*(" + _RESTRICTED_NAME + r")")
_RELEASE_RE = re.compile(r"^\d+(?:\.\d+){0,2}$")


def normalize_dist(name: str) -> str:
    """PEP 503 normalization of a distribution name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _release_tuple(version: str) -> Optional[Tuple[int, int, int]]:
    """``(major, minor, patch)`` of a final release version, else None.

    Pre-, post- and dev-releases (and anything with more than three parts) are
    not eligible targets: a requirement of this form never selects them.
    """
    if not isinstance(version, str) or not _RELEASE_RE.match(version):
        return None
    parts = [int(p) for p in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def parse_restricted_requirement(text: str) -> Optional[Tuple[str, Tuple[int, int, int], int]]:
    """``(name, minimum, exclusive_major)`` for a ``name[extras]>=A.B[.C],<N``
    requirement, else None."""
    match = _RESTRICTED_RE.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    return (match.group("name"), _release_tuple(match.group("lo")), int(match.group("hi")))


def validate_package_target_document(data: object) -> Dict[str, Dict[str, dict]]:
    """Validate the generated projection; bootstrap does not contact the ledger owner."""
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1:
        raise ValueError("package targets require schema 1")
    source = data.get("source")
    if not isinstance(source, dict) or not isinstance(source.get("repository"), str) or not re.fullmatch(r"[0-9a-f]{40}", str(source.get("commit", ""))):
        raise ValueError("package targets require source repository and full commit provenance")
    packages = data.get("packages")
    if not isinstance(packages, dict) or not packages:
        raise ValueError("package targets require a nonempty packages mapping")
    for dist, versions in packages.items():
        if not isinstance(dist, str) or normalize_dist(dist) != dist or not isinstance(versions, dict) or not versions:
            raise ValueError("package targets must map normalized distribution names to versions")
        majors = set()
        for version, entry in versions.items():
            parsed = _release_tuple(version)
            if parsed is None or not isinstance(entry, dict) or entry.get("version") != version:
                raise ValueError(f"invalid package target {dist} {version}")
            majors.add(parsed[0])
    return packages


def load_released_ledger(path: str) -> Tuple[Optional[Dict[str, Dict[str, dict]]], Optional[str]]:
    """``(ledger, error)`` for ``data/package-targets.json``.

    An absent file is ``(None, None)``: nothing is registered, so no package
    target exists. A file that is present but unreadable, not JSON, or not
    ``distribution -> version -> entry`` is an error, never a quiet skip.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        return None, f"released-package ledger {path} is unreadable: {exc}"
    try:
        return validate_package_target_document(data), None
    except ValueError as exc:
        return None, f"released-package ledger {path} is invalid: {exc}"


def package_targets(
    project_dir: str, ledger_path: str, extras: Sequence[str] = ()
) -> Tuple[List[Tuple[str, str]], List[str]]:
    """The ledger target for each registered package ``project_dir`` requires.

    Reads the project's direct requirements (``[project].dependencies`` plus
    the optional-dependency groups named by ``extras``). A requirement whose
    distribution is a key of the ledger is registered: it must be in the
    restricted form (module comment above), and its target is the highest
    ledger version that satisfies every such requirement on that distribution.

    Returns ``(targets, errors)``; ``targets`` is a sorted list of
    ``(ledger distribution name, version)``. An error covers an unreadable
    ledger or pyproject, a registered requirement outside the restricted form,
    and a range no released version satisfies. Errors are never skipped: the
    caller turns them into a failed venv result.
    """
    ledger, error = load_released_ledger(ledger_path)
    if error:
        return [], [error]
    if not ledger:
        return [], []
    registered = {normalize_dist(name): name for name in ledger}
    pyproject = os.path.join(project_dir, "pyproject.toml")
    try:
        import tomllib
        with open(pyproject, "rb") as f:
            project = tomllib.load(f).get("project", {})
    except FileNotFoundError:
        return [], []
    except (OSError, ImportError, ValueError) as exc:
        return [], [f"cannot read {pyproject} to resolve released packages: {exc}"]
    requirements = list(project.get("dependencies", []))
    optional = project.get("optional-dependencies", {})
    for extra in extras:
        requirements.extend(optional.get(extra, []))

    errors: List[str] = []
    wanted: Dict[str, List[Tuple[str, Tuple[int, int, int], int]]] = {}
    for text in requirements:
        named = _REQ_NAME_RE.match(text) if isinstance(text, str) else None
        if named is None or normalize_dist(named.group(1)) not in registered:
            continue
        parsed = parse_restricted_requirement(text)
        if parsed is None:
            errors.append(
                f"{pyproject}: requirement {text!r} names a released package but is not "
                f"in the form name[extras]>=A.B[.C],<N"
            )
            continue
        wanted.setdefault(registered[normalize_dist(parsed[0])], []).append(
            (text, parsed[1], parsed[2])
        )

    targets: List[Tuple[str, str]] = []
    for dist in sorted(wanted):
        eligible = []
        for version in ledger[dist]:
            release = _release_tuple(version)
            if release is not None and all(
                release >= low and release[0] < hi for _t, low, hi in wanted[dist]
            ):
                eligible.append((release, version))
        if not eligible:
            errors.append(
                f"no released version of {dist} satisfies "
                f"{', '.join(t for t, _l, _h in wanted[dist])} "
                f"(released: {', '.join(ledger[dist]) or 'none'})"
            )
            continue
        targets.append((dist, max(eligible)[1]))
    return targets, errors


def installed_version(venv_path: str, dist: str) -> Optional[str]:
    """The version of distribution ``dist`` installed in the venv, else None.

    Read from the ``<name>-<version>.dist-info`` directory name, which the
    installer writes and which needs no interpreter to read.
    """
    wanted = normalize_dist(dist)
    for site_dir in site_packages_dirs(venv_path):
        try:
            entries = sorted(os.listdir(site_dir))
        except OSError:
            continue
        for entry in entries:
            stem, ext = os.path.splitext(entry)
            if ext != ".dist-info" or "-" not in stem:
                continue
            name, version = stem.rsplit("-", 1)
            if normalize_dist(name) == wanted:
                return version
    return None


def find_uv() -> Optional[str]:
    """Locate the uv binary: PATH first, then ~/.local/bin directly.

    The direct ~/.local/bin probe covers the same-session case where the tools
    phase just installed uv but the inherited PATH doesn't include it yet.
    """
    uv_bin = shutil.which("uv")
    if uv_bin:
        return uv_bin
    local_bin = os.path.expanduser("~/.local/bin")
    for name in ("uv", "uv.exe", "uv.EXE"):
        candidate = os.path.join(local_bin, name)
        if os.path.isfile(candidate):
            return candidate
    return None


def _target_failure(venv_path: str, messages: Sequence[str]) -> Result:
    """The failed result for an unmet released-package target.

    The remediation is ``bootstrap run``: the usual cause is a ledger that is
    ahead of the index (a release still propagating) or a clone that has not
    refreshed, and a full pass re-reads both.
    """
    return _venv_result(
        passed=False,
        message="released package target not met: " + "; ".join(messages),
        venv_path=venv_path,
        remediation_cmd="bootstrap run",
    )


def _is_stale_released_index_error(
    stderr: bytes | str, targets: Sequence[Tuple[str, str, Optional[str]]]
) -> Optional[str]:
    """Name a pinned target uv says is absent while an older release is available."""
    text = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else stderr
    for dist, _version, _installed in targets:
        pattern = rf"only\s+{re.escape(dist)}(?:\[[^\]]+\])?[^\n]*\bis available"
        if re.search(pattern, text, re.IGNORECASE):
            return dist
    return None


# uv wraps its error text across lines and quotes the file in backticks:
#   error: failed to remove file `<path>`: Access is
#          denied. (os error 5)
# The OS error codes are Windows' ERROR_ACCESS_DENIED (5),
# ERROR_SHARING_VIOLATION (32) and ERROR_LOCK_VIOLATION (33): the three ways a
# running process's open file refuses an installer's delete or rename.
_LOCKED_FILE_RE = re.compile(
    r"failed to [a-z ]*?`(?P<path>[^`]+)`:\s*(?P<why>[^()]*?)\s*\(os error (?P<code>\d+)\)",
    re.IGNORECASE,
)
_LOCK_OS_ERRORS = frozenset({"5", "32", "33"})


def locked_file_in_uv_error(stderr_text: str, venv_path: str) -> Optional[str]:
    """The file under ``venv_path`` that uv could not touch because it is in use.

    Returns the path as uv printed it, else None. Only a file under the venv
    counts: a refusal elsewhere is no evidence about this venv. A permission
    refusal that is not a Windows lock (``os error 13``) is not a lock either.
    """
    text = " ".join(stderr_text.split())
    for match in _LOCKED_FILE_RE.finditer(text):
        why = match.group("why").lower()
        locked = (
            match.group("code") in _LOCK_OS_ERRORS
            or "access is denied" in why
            or "used by another process" in why
        )
        path = match.group("path")
        if locked and _is_inside(Path(path), Path(venv_path)):
            return path
    return None


def _locked_failure(venv_path: str, locked_path: str) -> Result:
    """The failed result for a sync that a running process's open file blocked.

    The display label (``extras['display']``) carries the file's name and no
    path: display text never holds an absolute path, and the full text is in
    ``message`` and the log. Nothing is killed: stopping the holder is the
    user's call.
    """
    name = os.path.basename(locked_path.replace("\\", "/"))
    return Result(
        passed=False,
        subject=venv_path,
        message=(
            f"uv sync is blocked by a locked file: {locked_path} is held open by a "
            f"running process, usually one started from this venv ({venv_path}). "
            f"Stop that process, then run `bootstrap run` to finish the sync"
        ),
        remediation_cmd="bootstrap run",
        extras={
            "display": f"FAILED - {name} locked; stop the process using this venv",
        },
    )


# Default `uv sync` timeout. Plugin venvs and the engine's self-setup are small.
UV_SYNC_TIMEOUT_SECONDS = 120
# A project's own first sync can download several GB of wheels (CUDA torch), so
# project_venv allows 30 minutes. The SessionStart hook is non-blocking, so a
# long sync does not hold up the session.
PROJECT_VENV_SYNC_TIMEOUT_SECONDS = 1800


def ensure_venv(
    project_dir: str,
    venv_path: str,
    extras: Sequence[str] = (),
    check_imports: Sequence[str] = (),
    always_sync: bool = False,
    released_ledger: Optional[str] = None,
    sync_timeout: int = UV_SYNC_TIMEOUT_SECONDS,
) -> Tuple[Result, List[str]]:
    """Check a venv and remediate via ``uv sync``: check -> sync -> re-check.

    The single venv-remediation path shared by the engine's self-setup,
    per-plugin manifest, and project_venv phases (previously three diverging
    copies — B9).

    Args:
        project_dir: Directory holding the pyproject.toml (``uv sync --project``).
        venv_path: Target venv directory (``<dir>/.venv``); also exported as
            UV_PROJECT_ENVIRONMENT so the sync lands here rather than in
            project_dir/.venv.
        extras: Optional dependency extras (``--extra <name>`` each).
        check_imports: Module names that must import inside the venv.
        always_sync: Run ``uv sync`` even when the check already passes
            (self-setup keeps the engine venv current every session; a no-op
            sync is ~100ms).
        released_ledger: Path to the marketplace's ``data/package-targets.json``.
            When given, each registered package the project requires is held
            at its ledger target (``package_targets``): the targets join the
            stamp hash, a venv whose installed version differs is synced with
            ``uv sync -P <dist>==<target>``, and a target that cannot be
            resolved or installed is a FAILED result with no stamp written.
        sync_timeout: Seconds each ``uv sync`` run (including the stale-index
            retry) may take before it is killed and reported as an error
            (default ``UV_SYNC_TIMEOUT_SECONDS``, 120).

    Returns:
        (result, entries): the final check Result, plus unprefixed action
        messages describing every remediation step or failure. Per the
        logging contract, any attempted work or error produces an entry —
        nothing is swallowed. Callers prefix entries with their phase label
        (e.g. ``"venv: "``) and route the final result to ok/action entries.
    """
    data_dir = os.path.dirname(venv_path)
    entries: List[str] = []
    existed = os.path.isdir(venv_path)
    check_kwargs = {"extras": extras, "venv_path": venv_path}
    targets: List[Tuple[str, str]] = []
    target_errors: List[str] = []
    if released_ledger:
        targets, target_errors = package_targets(project_dir, released_ledger, extras)

    def _finish(final: Result) -> Tuple[Result, List[str]]:
        """Every return goes through here: an unresolved target is a failure.

        Whatever path ran (early exit, no uv, uv error, sync failure), a passing
        result with unresolved targets is converted, so no path can report a
        converged venv while a released-package target is unmet.
        """
        if target_errors and final.passed:
            entries.extend(e for e in target_errors if e not in entries)
            final = _target_failure(venv_path, target_errors)
        return final, entries

    result = check_venv(data_dir, project_dir, list(check_imports), **check_kwargs)
    content_hash = _project_content_hash(project_dir, targets)
    stamp_path = _venv_sync_stamp_path(venv_path)
    content_changed = content_hash is not None and _read_stamp(stamp_path) != content_hash
    behind = [
        (dist, version, installed_version(venv_path, dist))
        for dist, version in targets
        if installed_version(venv_path, dist) != version
    ]

    if result.passed and not always_sync and not content_changed and not behind:
        return _finish(result)

    extra_flags = " ".join(f"--extra {e}" for e in extras)
    # Every target is pinned on every sync, not only the ones behind: uv
    # re-resolves without a lockfile, so an unpinned sync triggered by a
    # declaration change would move a package already AT its target to the
    # newest release on the index, past the ledger.
    pin_flags = " ".join(f"-P {dist}=={version}" for dist, version in targets)
    uv_cmd = (f"uv sync --project {project_dir}" + (f" {extra_flags}" if extra_flags else "")
              + (f" {pin_flags}" if pin_flags else ""))
    if not result.passed:
        # The reason is part of the action entry: a re-sync triggered by a stale
        # editable install is otherwise indistinguishable from any other repair.
        entries.append(f"not ready, running `{uv_cmd}` - {result.message}")
    elif behind:
        for dist, version, installed in behind:
            entries.append(
                f"{dist} installed {installed or 'none'}, released target {version}; "
                f"running `{uv_cmd}`"
            )
    elif content_changed and not always_sync:
        entries.append(f"dependency declarations changed, running `{uv_cmd}`")

    uv_bin = find_uv()
    if not uv_bin:
        entries.append("uv not found on PATH or in ~/.local/bin")
        if behind:
            result = _target_failure(
                venv_path, [f"{dist} {version} (uv not found)" for dist, version, _i in behind]
            )
        return _finish(result)

    cmd = [uv_bin, "sync", "--project", project_dir]
    for e in extras:
        cmd.extend(["--extra", e])
    for dist, version in targets:
        cmd.extend(["-P", f"{dist}=={version}"])
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=venv_path)
    # Ensure ~/.local/bin is on PATH for uv's own child processes.
    local_bin = os.path.expanduser("~/.local/bin")
    if local_bin not in env.get("PATH", ""):
        env["PATH"] = local_bin + os.pathsep + env.get("PATH", "")
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, timeout=sync_timeout)
        if proc.returncode != 0 and behind:
            first_stderr = proc.stderr or b""
            stale_dist = _is_stale_released_index_error(first_stderr, behind)
            if stale_dist:
                first_error = (
                    first_stderr.decode("utf-8", errors="replace")
                    if isinstance(first_stderr, bytes) else str(first_stderr)
                ).strip()
                entries.append(
                    f"uv sync reported a stale released-package index for {stale_dist}; "
                    f"retrying once after 2 seconds: {first_error}"
                )
                time.sleep(2)
                proc = subprocess.run(cmd, env=env, capture_output=True, timeout=sync_timeout)
    except (subprocess.SubprocessError, OSError) as exc:
        entries.append(f"uv sync error: {exc}")
        if behind:
            result = _target_failure(venv_path, [f"uv sync error: {exc}"])
        return _finish(result)

    was_passing = result.passed
    result = check_venv(data_dir, project_dir, list(check_imports), **check_kwargs)
    if proc.returncode != 0:
        stderr = proc.stderr or b""
        stderr_text = (
            stderr.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes) else str(stderr)
        ).strip()
        # The FULL stderr, not the first 200 chars. uv reports the resolution
        # conflict that actually explains the failure well past that cut, and
        # the tail was unrecoverable -- the entry was the only copy. Length is
        # now a rendering concern: the record and the log keep everything, and
        # the collated display line shortens it (see messages.py).
        entries.append(f"uv sync failed (exit {proc.returncode}): {stderr_text}")
        locked_path = locked_file_in_uv_error(stderr_text, venv_path)
        if locked_path:
            # Whatever the re-check said, this venv cannot converge until the
            # holder exits, and a quiet log line would repeat on every pass.
            entries.append(f"locked file blocks uv sync: {locked_path}")
            result = _locked_failure(venv_path, locked_path)
        elif behind:
            # A pinned target that uv could not resolve or install is a miss,
            # however healthy the old venv still is.
            result = _target_failure(
                venv_path,
                [f"{dist} {version} (uv sync exit {proc.returncode})"
                 for dist, version, _installed in behind],
            )
        elif always_sync:
            result = _venv_result(
                passed=False,
                message=f"uv sync failed (exit {proc.returncode}): {stderr_text}",
                venv_path=venv_path,
                remediation_cmd=uv_cmd,
            )
    elif result.passed:
        missed = [
            f"{dist} is {installed_version(venv_path, dist) or 'not installed'}, "
            f"target {version}"
            for dist, version in targets
            if installed_version(venv_path, dist) != version
        ]
        if missed:
            entries.extend(missed)
            result = _target_failure(venv_path, missed)
        elif target_errors:
            entries.extend(target_errors)
            result = _target_failure(venv_path, target_errors)
        else:
            if not was_passing or behind:
                entries.append("created" if not existed else "re-synced")
            if content_hash is not None:
                try:
                    stamp_path.parent.mkdir(parents=True, exist_ok=True)
                    stamp_path.write_text(content_hash + "\n", encoding="utf-8")
                except OSError as exc:
                    entries.append(f"could not write venv dependency stamp: {exc}")
    else:
        entries.append(f"uv sync completed but re-check failed: {result.message}")
    return _finish(result)
