#!/usr/bin/env python3
"""discover_project_doc.py -- enumerate candidate PROJECT DOCUMENTS visible from a scan root.

A *project document* is a standalone reference doc that is NOT a SKILL.md, NOT a
CLAUDE.md / CLAUDE.local.md, and NOT inside a skill's references/ folder. These
are the docs the md-domain project-doc audit lane evaluates against the
cohesion-principles `project_reference_md` role + the skill-maturation pipeline:

    Docs/*.md, Docs/**/*.md.html (Markdeep), .claude/docs/*.md,
    <subsystem>/docs/*.md, README / NOTES / design docs / hand-off plans.

Skill-attached references (`*/skills/*/references/*.md`) and CLAUDE.md / SKILL.md
files are deliberately EXCLUDED -- they are audited by md-domain's skill audit
and claude-md audit lanes respectively. Vendored / generated trees are skipped,
as are symlinked and junctioned directories. `.txt` files count as docs only
when they are prose: not a tool input or license text named in
NON_DOC_TXT_PATTERNS (CMakeLists.txt, requirements*.txt, LICENSE*, ...), and
the first 16 KB reads as prose (at least 40% of non-blank lines carry three or
more words containing a letter), so ID lists, host lists and numeric tables are
not documents. Only `.txt` content is read for this; .md/.mdx/.rst never are.

Usage:
    python discover_project_doc.py           # numbered list, scan root = cwd
    python discover_project_doc.py --json    # JSON for the audit workflow
    python discover_project_doc.py --root PATH           # scan a specific subtree
    python discover_project_doc.py --path FILE [...]      # classify specific files only

For each candidate it emits mechanical signals the audit lanes consume:

    kind              project_doc | skill_reference | other_claude_artifact
    role_hint         readme | null -- docs judged under a special per-artifact
                      role (README = human-facing derived brief)
    generated         true when a machine_emitted_artifact provenance signal exists
    generation_record sidecar:<name> | marker:<line> | null -- the signal: a
                      generation-record sidecar, or a banner-shaped in-file
                      marker (a comment, @generated, a shouted DO NOT EDIT, or
                      a whole-line "this file is generated" statement); prose
                      that merely mentions generated files is not a marker
                      (generated docs are audited for provenance ONLY)
    lines             effective line count
    approx_tokens     ~chars/4
    inbound_citations number of OTHER text files that mention this doc by name
                      (0 == orphan: nothing in the load graph points here). The
                      scan covers the project tree AND installed plugin-cache
                      skills (SKILL.md + references) from the harness plugin
                      cache, so a doc referenced only by an installed plugin
                      skill is NOT reported as an orphan.
    cited_by          up to a few example citing paths (orphan triage)

Requires skills_kit_lib (shipped beside this script) for --include-dir
resolution; the dirwalk import falls back to a stdlib walk when that
module is absent.
"""

import argparse
import fnmatch
import json
import os
import re
import sys
from pathlib import Path
from typing import Iterable

# The shared walk lives in skills_kit_lib; make the plugin root importable
# regardless of which interpreter/venv launched this script.
_PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

# Sibling scripts are imported by module name; make this directory importable
# even when the module is loaded by path (importlib) rather than run directly.
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from project_root import PROJECT_MARKERS, find_project_root  # noqa: E402,F401
import vcs_ignore  # noqa: E402

try:
    from skills_kit_lib.dirwalk import is_link_dir, iter_dirs  # noqa: E402
except Exception:  # pragma: no cover - fallback when the lib is unavailable
    iter_dirs = None

    def is_link_dir(path):
        return os.path.islink(path) or os.path.isjunction(path)


SCAN_MAX_DEPTH = 8

# Extensions that count as a project document.
DOC_EXT = {".md", ".mdx", ".rst", ".txt"}
# .md.html is a compound suffix (Markdeep); handled by name, not Path.suffix.
MARKDEEP_SUFFIX = ".md.html"
# `.txt` stays a doc extension (notes.txt is a doc), but these `.txt` basenames
# are tool inputs, manifests or license texts, never project documents. fnmatch
# patterns over the lowercased basename; applied to the `.txt` extension only,
# so LICENSE.md and requirements.md are untouched.
NON_DOC_TXT_PATTERNS = (
    "cmakelists.txt", "requirements*.txt", "constraints*.txt",
    "license*", "licence*", "copying*", "copyright*", "notice*", "ofl*",
    "sources.txt", "robots.txt", "top_level.txt", "dependency_links.txt",
)

# Files that are other CLAUDE-artifacts, not project docs (audited elsewhere).
_NOT_PROJECT_DOC_NAMES = {"SKILL.md", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"}

# Directory names that are vendored, generated, or build output -- never project
# docs. Matched against any path segment.
_SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv",
    "site-packages", "dist", "build", "Intermediate", "Binaries", "Saved",
    "Engine", "ThirdParty", "External", "uvcache", "stubs", "Generated",
    "generated", ".mypy_cache", ".ruff_cache", "DerivedDataCache",
}

# Text file extensions that can plausibly *cite* a project doc (for the inbound
# citation / orphan scan). We read these to see who points at each candidate.
_CITER_EXT = {".md", ".mdx", ".rst", ".txt", ".yaml", ".yml", ".json"}

_SKILL_REF_RE = re.compile(r"[/\\]skills[/\\][^/\\]+[/\\]references[/\\]")

# --- machine_emitted_artifact role signals (cohesion-principles machine_emitted_artifact) ---
# A committed generated output is identified by a machine-readable generation-
# record sidecar next to it (e.g. top50.params.json for top50.md) or an in-file
# BANNER in the first ~20 lines. The audit then checks ONLY provenance, so a
# false positive silently exempts a hand-written doc from every other check:
# a marker must be banner-shaped, never a phrase that merely appears in prose.
#
# A banner line, anchored at line start, is one of:
#   - a comment (`<!--`, `//`, `;`, or a single `#`) whose text opens with a
#     generation phrase: "generated by|from|with|analysis", "auto-generated",
#     "this file/document is|was generated", or "do not edit|modify";
#   - `@generated`, with or without a comment opener;
#   - a shouted DO NOT EDIT / DO NOT MODIFY line (case-sensitive; any text
#     before it is uppercase, so "Do not edit by hand." prose never matches);
#   - a whole-line statement about the file itself: "This file/document
#     is|was (auto-)generated ...", at most `_STATEMENT_MAX_CHARS` long.
# Prose that names generated files ("generated by cmake" mid-sentence, "The
# config.h file is generated by cmake", "auto-generated files live in build/")
# matches none of these. A single `#` is a comment only outside markdown-syntax
# documents, where it is a heading; `generation_record` applies that.
# Local to this standalone script (no bootstrap import); the in-repo review
# detector bootstrap_lib/code_review/machine_emitted.py uses the same anchoring.
_GENERATION_SIDECAR_SUFFIXES = (".params.json", ".recipe.json", ".gen.json")
_STATEMENT_MAX_CHARS = 120
_MARKDOWN_SYNTAX_EXT = (".md", ".mdx", ".markdown", ".rst", ".md.html")
_GENERATION_PHRASE = (
    r"(?:(?:auto[- ]?)?generated[ \t]+(?:by|from|with|analysis)\b"
    r"|auto[- ]?generated\b"
    r"|this[ \t]+(?:file|document)[ \t]+(?:is|was)[ \t]+(?:auto[- ]?)?generated\b"
    r"|do[ \t]+not[ \t]+(?:edit|modify)\b)"
)
_COMMENT_BANNER_RE = re.compile(
    rf"^[ \t]*(?P<mark><!--|//|;|#(?!#))[ \t]*{_GENERATION_PHRASE}", re.IGNORECASE
)
_AT_GENERATED_RE = re.compile(r"^[ \t]*(?:<!--|//|;|#)?[ \t]*@generated\b")
_SHOUTED_BANNER_RE = re.compile(
    r"^[ \t]*(?:(?:<!--|//|;|#)[ \t]*)?[A-Z0-9 \t:!*=_-]{0,40}DO NOT (?:EDIT|MODIFY)\b"
)
_STATEMENT_RE = re.compile(
    r"^[ \t>*_]*this[ \t]+(?:file|document)[ \t]+(?:is|was)[ \t]+(?:auto[- ]?)?generated\b",
    re.IGNORECASE,
)


def _is_generation_banner(line: str, markdown_syntax: bool) -> bool:
    """True when `line` is a generation banner (see the shapes above)."""
    comment = _COMMENT_BANNER_RE.match(line)
    if comment and not (markdown_syntax and comment.group("mark") == "#"):
        return True
    if _AT_GENERATED_RE.match(line) or _SHOUTED_BANNER_RE.match(line):
        return True
    return bool(_STATEMENT_RE.match(line)) and len(line.strip()) <= _STATEMENT_MAX_CHARS


def _doc_stem(name: str) -> str:
    """Strip the doc extension, handling the compound Markdeep suffix."""
    lower = name.lower()
    if lower.endswith(MARKDEEP_SUFFIX):
        return name[: -len(MARKDEEP_SUFFIX)]
    return name[: -len(Path(name).suffix)] if Path(name).suffix else name


def generation_record(path: Path) -> str | None:
    """Provenance signal for the machine_emitted_artifact role, or None.

    Returns "sidecar:<name>" when a generation-record sidecar sits next to the
    artifact, "marker:<line>" when an in-file generation banner (see
    `_is_generation_banner`) appears in the first 20 lines.
    """
    stem = _doc_stem(path.name)
    for suffix in _GENERATION_SIDECAR_SUFFIXES:
        sidecar = path.with_name(stem + suffix)
        if sidecar.exists():
            return f"sidecar:{sidecar.name}"
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:4000]
    except OSError:
        return None
    markdown_syntax = path.name.lower().endswith(_MARKDOWN_SYNTAX_EXT)
    for line in head.splitlines()[:20]:
        if _is_generation_banner(line, markdown_syntax):
            return f"marker:{line.strip()[:120]}"
    return None


def role_hint(path: Path) -> str | None:
    """Named-role hint for docs judged under a special per-artifact role:
    'readme' (human-facing derived brief, cohesion-principles readme_md)."""
    if path.name.lower().split(".")[0] == "readme":
        return "readme"
    return None


# The project-root walk is shared with discover_coverage.py -- import rather
# than copy so the marker set cannot drift. Re-exported under the historical
# names because this module is the one callers and tests reach it through.
#
# Used here to scope the inbound-citation (orphan) scan to the whole project even
# when only a subdirectory is being audited -- a doc under .claude/docs is cited
# from CLAUDE.md / skills elsewhere in the repo, so an orphan check that only
# scanned .claude/docs would false-positive on nearly everything.
_PROJECT_MARKERS = PROJECT_MARKERS


def _config_dir() -> Path:
    """The harness config dir: $CLAUDE_CONFIG_DIR if set, else ~/.claude."""
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".claude"


def _read_enabled_plugin_names(config_dir: Path, project_root: Path | None) -> set[str]:
    """Best-effort set of ENABLED plugin names from settings.json files.

    Reads `enabledPlugins` from the user (`<config>/settings.json`) and project
    (`<project>/.claude/settings.json` + `settings.local.json`) settings. The
    field's shape has varied across harness versions, so accept all of:
        {"name@marketplace": true, ...}
        ["name@marketplace", ...]
        {"marketplace": {"name": true, ...}, ...}
    Returns bare plugin names (the part before any '@'). An EMPTY result means
    "could not determine" -- the caller then falls back to every cached plugin
    (over-inclusion only ever removes a false orphan, never adds one).
    """
    names: set[str] = set()
    setting_files = [config_dir / "settings.json"]
    if project_root is not None:
        setting_files += [
            project_root / ".claude" / "settings.json",
            project_root / ".claude" / "settings.local.json",
        ]
    for sf in setting_files:
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        ep = data.get("enabledPlugins") if isinstance(data, dict) else None
        if isinstance(ep, dict):
            for key, val in ep.items():
                if isinstance(val, dict):
                    for name, flag in val.items():
                        if flag:
                            names.add(str(name).split("@", 1)[0])
                elif val:
                    names.add(str(key).split("@", 1)[0])
        elif isinstance(ep, list):
            for key in ep:
                names.add(str(key).split("@", 1)[0])
    return names


def _highest_version_dir(plugin_dir: Path) -> Path | None:
    """The highest-version subdir of a cached plugin (lexical sort proxy)."""
    version_dirs = [d for d in plugin_dir.iterdir() if d.is_dir()]
    if not version_dirs:
        return None
    version_dirs.sort(key=lambda d: d.name)
    return version_dirs[-1]


def plugin_cache_citer_files(config_dir: Path, project_root: Path | None):
    """Yield citer files from installed plugin-cache skills.

    Harness cache layout: `<config>/plugins/cache/<marketplace>/<plugin>/<version>/`.
    For each plugin the highest version dir is scanned; its skills/ subtree (or
    the whole install if there is no skills/) contributes SKILL.md + reference
    docs as inbound-citation sources. When an enabled-plugin set is resolvable
    it filters to those; otherwise every cached plugin is included. Cached
    plugins come from the harness's configured marketplaces by construction.
    """
    cache_root = config_dir / "plugins" / "cache"
    if not cache_root.is_dir():
        return
    enabled = _read_enabled_plugin_names(config_dir, project_root)
    try:
        mkt_dirs = sorted(d for d in cache_root.iterdir() if d.is_dir())
    except OSError:
        return
    for mkt_dir in mkt_dirs:
        try:
            plugin_dirs = sorted(d for d in mkt_dir.iterdir() if d.is_dir())
        except OSError:
            continue
        for plugin_dir in plugin_dirs:
            if enabled and plugin_dir.name not in enabled:
                continue
            chosen = _highest_version_dir(plugin_dir)
            if chosen is None:
                continue
            skills_root = chosen / "skills"
            base = skills_root if skills_root.is_dir() else chosen
            for f in _walk_files(base):
                if f.suffix.lower() in _CITER_EXT or f.name.lower().endswith(
                    MARKDEEP_SUFFIX
                ):
                    yield f


def is_doc_file(name: str) -> bool:
    """True when a filename looks like a project document by extension, minus
    the `.txt` basenames in NON_DOC_TXT_PATTERNS."""
    lower = name.lower()
    if lower.endswith(MARKDEEP_SUFFIX):
        return True
    suffix = Path(name).suffix.lower()
    if suffix == ".txt" and any(fnmatch.fnmatchcase(lower, pat) for pat in NON_DOC_TXT_PATTERNS):
        return False
    return suffix in DOC_EXT


TXT_PROSE_READ_BYTES = 16384
# A line is prose-like with >= 3 whitespace-separated tokens containing a letter.
# 0.4 keeps notes full of short bullets/headings (typically 50-90% prose-like)
# and rejects one-token-per-line lists and numeric tables (0%).
TXT_PROSE_MIN_WORDS = 3
TXT_PROSE_MIN_SHARE = 0.4


def is_prose_txt(path: Path) -> bool:
    """True when the first TXT_PROSE_READ_BYTES of a `.txt` read as prose.
    A read error propagates (fail loudly)."""
    with path.open("rb") as fh:
        head = fh.read(TXT_PROSE_READ_BYTES).decode("utf-8", errors="ignore")
    lines = [ln for ln in head.splitlines() if ln.strip()]
    if not lines:
        return False
    prose = sum(
        1 for ln in lines
        if sum(1 for tok in ln.split() if any(c.isalpha() for c in tok))
        >= TXT_PROSE_MIN_WORDS
    )
    return prose / len(lines) >= TXT_PROSE_MIN_SHARE


def classify_kind(path: Path) -> str:
    """Classify a doc-shaped path into the kind the audit cares about."""
    name = path.name
    if name in _NOT_PROJECT_DOC_NAMES:
        return "other_claude_artifact"
    posix = path.as_posix()
    if _SKILL_REF_RE.search(posix) or _SKILL_REF_RE.search(str(path)):
        return "skill_reference"
    return "project_doc"


def _has_skipped_segment(path: Path, root: Path) -> bool:
    try:
        rel_parts = path.relative_to(root).parts
    except ValueError:
        rel_parts = path.parts
    return any(part in _SKIP_DIRS for part in rel_parts)


# Per-root cache of _walk_files' result, so the candidate scan and the citer
# scan -- two independent callers over the SAME tree in the common case --
# cost one directory walk rather than one each. Keyed by the resolved root
# path; a process that discovers under two different roots (e.g. --root
# scoped to a subdirectory with a wider --citer-root) still walks each once.
_WALK_CACHE: dict[str, list[Path]] = {}


def _walk_files(
    root: Path,
    include_dirs: Iterable[str] = (),
    skipped_out: list[Path] | None = None,
):
    """Yield every file under root, honoring depth + skip-dir rules.

    Uses skills_kit_lib.dirwalk when present (shared excludes); otherwise a
    bounded stdlib walk with the same skip-dir set. Cached per (resolved root,
    include_dirs) pair (see `_WALK_CACHE`): repeated calls for the same tree
    and the same include_dirs replay the cached list instead of re-walking the
    filesystem. `include_dirs` and `skipped_out` mirror discover_claude_md.py /
    discover_skill.py's iter_dirs plumbing -- a directory pruned as noise
    (tmp/, Build/) can be opted back in, and every directory actually pruned
    that way (not the doc-specific `_SKIP_DIRS`/`_has_skipped_segment` prune
    below, which is unaffected) is appended to `skipped_out` when given.
    """
    include_key = tuple(sorted(include_dirs))
    key = (str(Path(root).resolve()), include_key)
    cached = _WALK_CACHE.get(key)
    if cached is not None:
        yield from cached
        return

    collected: list[Path] = []
    if iter_dirs is not None:
        for dir_path, files in iter_dirs(
            root, SCAN_MAX_DEPTH, include_dirs=include_dirs, skipped_out=skipped_out
        ):
            if _has_skipped_segment(dir_path, root):
                continue
            for fname in files:
                collected.append(dir_path / fname)
    else:
        # Fallback: manual bounded walk.
        root_depth = len(root.parts)
        stack = [root]
        while stack:
            current = stack.pop()
            try:
                entries = list(current.iterdir())
            except OSError:
                continue
            for entry in entries:
                if entry.is_dir():
                    if entry.name in _SKIP_DIRS or is_link_dir(entry):
                        continue
                    if len(entry.parts) - root_depth >= SCAN_MAX_DEPTH:
                        continue
                    stack.append(entry)
                elif entry.is_file():
                    collected.append(entry)

    _WALK_CACHE[key] = collected
    yield from collected


def measure(path: Path) -> tuple[int, int]:
    """Return (effective_lines, approx_tokens) for a doc, best-effort."""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return (0, 0)
    lines = [ln for ln in text.splitlines()]
    # Effective lines: drop trailing blank lines.
    while lines and not lines[-1].strip():
        lines.pop()
    return (len(lines), len(text) // 4)


def collect_candidates(
    root: Path,
    include_dirs: Iterable[str] = (),
    skipped_out: list[Path] | None = None,
) -> list[Path]:
    out: list[Path] = []
    for path in _walk_files(root, include_dirs=include_dirs, skipped_out=skipped_out):
        if not is_doc_file(path.name):
            continue
        if _has_skipped_segment(path, root):
            continue
        if path.suffix.lower() == ".txt" and not is_prose_txt(path):
            continue
        out.append(path)
    # Drop paths the project's VCS ignore rules cover (build artifacts like
    # *.egg-info that the skip-dir set does not enumerate). Explicit --path
    # nominations bypass this by construction -- they never go through
    # collect_candidates. Shared with discover_coverage.py / coverage_subjects.py
    # via vcs_ignore.ignored_paths, which asks "do the ignore rules COVER this
    # path" (git --no-index; p4 when there is no git project; nothing excluded
    # otherwise) rather than "does git currently track it" -- see vcs_ignore's
    # module docstring for why that distinction matters.
    ignored = vcs_ignore.ignored_paths(out, root=root)
    if ignored:
        out = [p for p in out if p not in ignored]
    out.sort(key=lambda p: str(p))
    return out


# A citation mention is the longest run of path-like characters (word chars,
# ".", "/", "\\", "-") immediately preceding and including a candidate
# basename, not itself preceded by another such character -- so "api/README.md"
# is recovered whole rather than as a bare "README.md" hit.
_MENTION_CHARS = r"[\w./\\-]"


def _compile_mention_regex(basenames: set[str]):
    """One alternation over every candidate basename, or None when there are
    none to look for. Longer basenames are tried first so a name that is a
    prefix of another (rare, but possible with compound suffixes) does not
    shadow it."""
    if not basenames:
        return None
    alts = "|".join(re.escape(n) for n in sorted(basenames, key=len, reverse=True))
    # The optional path prefix is a run of complete path SEGMENTS, each ending
    # in a separator -- never a bare run of name characters. A greedy
    # character-class prefix would eat "release-" out of "release-notes.md"
    # and credit "notes.md" instead; requiring the prefix to end in a
    # separator means a basename can only match where a basename starts.
    # The trailing lookahead stops "notes.md" matching inside "notes.md.bak"
    # while still allowing a sentence-ending period ("see docs/cited.md.").
    # The segment class must not contain a separator: with a backslash in both
    # the segment class and the separator class, a run of "\\uXXXX" escapes
    # (JSON) can be split in 2**n ways and the match backtracks exponentially.
    prefix = r"((?:[\w.-]+[/\\])*)"
    return re.compile(rf"(?<!{_MENTION_CHARS}){prefix}({alts})(?![\w-]|\.\w)")


_SIMPLE_NAME_RE = re.compile(r"[\w.-]+")
_MENTION_CHAR_RE = re.compile(_MENTION_CHARS)
_NON_MENTION_CHAR_RE = re.compile(r"[^\w./\\-]")
_SEPARATOR_RE = re.compile(r"[/\\]")
_WORD_CHAR_RE = re.compile(r"\w")


class _RegexMentionScanner:
    """The reference regex itself, for name sets the fast scanner cannot take."""

    def __init__(self, basenames: set[str]):
        self._rx = _compile_mention_regex(basenames)

    def mentions(self, text: str):
        for match in self._rx.finditer(text):
            yield match.group(1), match.group(2)


class _AnchoredMentionScanner:
    """Yields exactly the (prefix, name) pairs `_compile_mention_regex` would.

    The regex tries every candidate name at every word start, so its cost
    grows with the name count times the text size; on large generated JSON
    citers that ran to tens of minutes. This scanner first finds each name's
    ANCHOR (its last extension, such as ".md", or the whole name when it has
    none) with one small regex, then applies the reference regex's rule only
    to the run of path characters around each hit:

    * A mention starts where a run of path characters starts (the regex's
      lookbehind), so there is at most one mention per run.
    * The prefix is whole segments ending in a separator; the regex's greedy
      prefix takes the DEEPEST segment start where a name matches.
    * At that start, the longest name wins whose next character passes
      `(?![\\w-]|\\.\\w)`.

    Only valid when every name is made of `[\\w.-]` characters: then every
    name lies inside one run. `_compile_mention_scanner` checks that.
    """

    def __init__(self, basenames: set[str]):
        self._names = basenames
        self._lengths = sorted({len(n) for n in basenames}, reverse=True)
        anchors = set()
        for name in basenames:
            dot = name.rfind(".")
            anchors.add(name[dot:] if dot > 0 and dot < len(name) - 1 else name)
        self._anchor_re = re.compile(
            "|".join(re.escape(a) for a in sorted(anchors, key=len, reverse=True))
        )

    def mentions(self, text: str):
        run_end = -1
        for hit in self._anchor_re.finditer(text):
            if hit.start() < run_end:
                continue  # This run was already scanned.
            start = hit.start()
            while start > 0 and _MENTION_CHAR_RE.match(text, start - 1):
                start -= 1
            after = _NON_MENTION_CHAR_RE.search(text, hit.start())
            run_end = after.start() if after else len(text)
            found = self._match_run(text, start, run_end)
            if found is not None:
                yield found

    def _match_run(self, text: str, start: int, end: int):
        seg_starts = [start]
        seg_ends = []
        for sep in _SEPARATOR_RE.finditer(text, start, end):
            pos = sep.start()
            seg_ends.append(pos)
            if pos == seg_starts[-1]:
                break  # An empty segment: the prefix cannot reach past it.
            seg_starts.append(pos + 1)
        if len(seg_ends) < len(seg_starts):
            seg_ends.append(end)
        for seg_start, seg_end in zip(reversed(seg_starts), reversed(seg_ends)):
            for length in self._lengths:
                stop = seg_start + length
                if stop > seg_end:
                    continue
                name = text[seg_start:stop]
                if name not in self._names:
                    continue
                if stop < seg_end and not (
                    text[stop] == "." and not _WORD_CHAR_RE.match(text, stop + 1)
                ):
                    continue
                return text[start:seg_start], name
        return None


def _compile_mention_scanner(basenames: set[str]):
    """The citer scanner for these candidate names, or None when there are none.

    Its `mentions(text)` yields the (prefix, name) pairs the reference regex
    `_compile_mention_regex` matches, in order.
    """
    if not basenames:
        return None
    if all(_SIMPLE_NAME_RE.fullmatch(n) for n in basenames):
        return _AnchoredMentionScanner(basenames)
    return _RegexMentionScanner(basenames)


def resolve_path_reference(
    target: str,
    citer_dir: Path,
    root: Path,
    known: dict[str, Path],
) -> Path | None:
    """The known file a path written in a citer names, or None.

    The path is tried relative to the citer's directory first, then relative
    to the project root; `known` maps normalized path strings to files. Shared
    by the inbound index and the read-reach closure so both resolve a link the
    same way.
    """
    target = target.replace("\\", "/")
    for base in (citer_dir, root):
        hit = known.get(os.path.normpath(os.path.join(str(base), target)))
        if hit is not None:
            return hit
    return None


def _resolve_mention(
    mention: str,
    name: str,
    by_basename: dict[str, list[Path]],
    citer_dir: Path | None = None,
    root: Path | None = None,
    by_path: dict[str, Path] | None = None,
) -> Path | None:
    """Which candidate (if any) a single citation mention refers to.

    This is a POLICY choice, not just a bugfix detail, because a basename alone
    is ambiguous whenever two candidates share it (two README.md files in
    different directories being the common case):

      * A mention that names an existing candidate relative to the citer's
        directory, or else relative to the project root, credits that
        candidate (see `resolve_path_reference`).
      * If exactly one candidate in the whole tree carries this basename, the
        mention is unambiguous regardless of whether it was path-qualified --
        credit that candidate.
      * Otherwise, a mention that carries a path separator is resolved by
        SUFFIX match against each same-named candidate's path: "api/README.md"
        matches a candidate whose path ends with "/api/README.md" (or equals
        it outright). Exactly one match credits that candidate; zero or more
        than one credits nobody, rather than guessing.
      * A bare mention (no separator) with more than one same-named candidate
        is ambiguous and credits nobody.
    """
    if by_path is not None and citer_dir is not None and root is not None:
        hit = resolve_path_reference(mention, citer_dir, root, by_path)
        if hit is not None:
            return hit
    same_name = by_basename.get(name, [])
    if len(same_name) == 1:
        return same_name[0]
    if "/" in mention or "\\" in mention:
        normalized = mention.replace("\\", "/")
        hits = [
            c for c in same_name
            if c.as_posix() == normalized or c.as_posix().endswith("/" + normalized)
        ]
        if len(hits) == 1:
            return hits[0]
    return None


def _index_citer(
    path: Path,
    scanner,
    by_basename: dict[str, list[Path]],
    inbound: dict[str, set[str]],
    root: Path | None = None,
    by_path: dict[str, Path] | None = None,
) -> None:
    """Record which candidates a single citer file's body mentions."""
    if scanner is None:
        return
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return
    spath = str(path)
    for prefix, name in scanner.mentions(text):
        credited = _resolve_mention(
            prefix + name, name, by_basename, path.parent, root, by_path
        )
        if credited is None:
            continue
        if str(credited) == spath:
            continue  # Exact-path self-citation exclusion.
        inbound[str(credited)].add(spath)


def build_inbound_index(
    root: Path,
    candidates: list[Path],
    extra_citer_files=None,
    include_dirs: Iterable[str] = (),
) -> dict[str, list[Path]]:
    """One pass over citer files: map each candidate PATH -> citing files.

    Keyed by the candidate's own path, not its basename -- see
    `_resolve_mention` for the resolution policy this enforces when two
    candidates share a basename. This is the orphan signal: an empty list
    means nothing points at the doc.

    Citer sources are the project tree under `root` PLUS `extra_citer_files` --
    files outside the project tree (installed plugin-cache skills) that are still
    part of the load graph. A doc referenced only by an installed plugin skill is
    therefore NOT an orphan.
    """
    by_basename: dict[str, list[Path]] = {}
    for candidate in candidates:
        by_basename.setdefault(candidate.name, []).append(candidate)
    by_path = {os.path.normpath(str(c)): c for c in candidates}
    scanner = _compile_mention_scanner(set(by_basename))
    inbound: dict[str, set[str]] = {str(c): set() for c in candidates}

    citers = [
        path
        for path in _walk_files(root, include_dirs=include_dirs)
        if (
            path.suffix.lower() in _CITER_EXT
            or path.name.lower().endswith(MARKDEEP_SUFFIX)
        )
        and not _has_skipped_segment(path, root)
    ]
    # Citers obey the same VCS ignore policy as subjects (collect_candidates):
    # a copy of the tree under an ignored directory (an agent worktree) is
    # not part of the project's load graph.
    ignored = vcs_ignore.ignored_paths(citers, root=root)
    for path in citers:
        if path in ignored:
            continue
        _index_citer(path, scanner, by_basename, inbound, root, by_path)

    # Extra citers live OUTSIDE the project tree (plugin cache), so the
    # in-tree skip-segment check does not apply -- index them directly.
    for path in extra_citer_files or ():
        _index_citer(path, scanner, by_basename, inbound)

    return {key: sorted(Path(s) for s in paths) for key, paths in inbound.items()}


def describe(path: Path, inbound: dict[str, list[Path]], root: Path) -> dict:
    kind = classify_kind(path)
    lines, approx_tokens = measure(path)
    citing = inbound.get(str(path), [])
    # Self-citation is already excluded during indexing (by exact path
    # equality); filtered again here as a cheap no-op safety net.
    citing = [c for c in citing if c != path]
    # cited_by is a sample of at most 5 citers; inbound_citations is the
    # full count.
    cited_by = []
    for c in citing[:5]:
        try:
            cited_by.append(str(c.relative_to(root)))
        except ValueError:
            cited_by.append(str(c))
    gen_record = generation_record(path)
    return {
        "path": str(path),
        "kind": kind,
        "role_hint": role_hint(path),
        "generated": gen_record is not None,
        "generation_record": gen_record,
        "lines": lines,
        "approx_tokens": approx_tokens,
        "inbound_citations": len(citing),
        "cited_by": cited_by,
    }


from skills_kit_lib.include_dirs import (  # noqa: E402
    INCLUDE_DIRS_ENV,
    resolve_include_dirs as _resolve_include_dirs,
)


PROJECT_DOC_GROUPS = ("agent-read", "unread", "all")


def classify_read_reach(
    records: list[dict], project_root: Path, include_dirs, exclude=None
) -> None:
    """Set `readReach` on each project_doc record (read_reach.py).

    The seeds are the project's skill and CLAUDE.md / AGENTS.md subjects, found
    from the project root so a subdirectory audit still sees every seed.
    `exclude` (a PathExcluder) drops matching seeds and chain links; the
    records must already be filtered by it.
    """
    # Imported here: read_reach imports this module.
    import discover_claude_md
    import discover_skill
    import read_reach

    seeds = [path for path, *_ in discover_skill.collect_skill_md(
        project_root, include_references=True, include_dirs=include_dirs)]
    seeds += [path for path, _ in discover_claude_md.discover(project_root, include_dirs=include_dirs)]
    docs = [r for r in records if r["kind"] == "project_doc"]
    groups, _ = read_reach.classify(
        (Path(r["path"]) for r in docs), seeds, project_root, exclude=exclude
    )
    for r in docs:
        r["readReach"] = groups[r["path"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a numbered list")
    parser.add_argument("--root", default=None,
                        help="candidate scan root -- where project docs are enumerated (default: cwd)")
    parser.add_argument("--citer-root", default=None,
                        help="root for the inbound-citation (orphan) scan. Default: the project "
                             "root (.git ancestor) of the candidates, else --root. Decoupled from "
                             "--root so auditing a subdirectory (e.g. .claude/docs) still detects "
                             "citations from CLAUDE.md / skills elsewhere in the project.")
    parser.add_argument("--path", action="append", default=None,
                        help="classify only this file (repeatable); skips the candidate tree walk")
    parser.add_argument("--skip-plugin-cache", action="store_true",
                        help="do NOT index installed plugin-cache skills as citation sources "
                             "(default: index them, so a doc referenced only by an installed "
                             "plugin skill is not falsely reported as an orphan)")
    parser.add_argument("--config-dir", default=None,
                        help="harness config dir holding plugins/cache (default: $CLAUDE_CONFIG_DIR "
                             "or ~/.claude). Rarely needed; mainly for testing.")
    parser.add_argument(
        "--include-dir", action="append", default=None, metavar="NAME",
        help="directory NAME to walk into even though it would otherwise be pruned "
             "as noise (repeatable). Falls back to the MD_DOMAIN_INCLUDE_DIRS "
             "environment variable (os.pathsep-separated) when omitted.",
    )
    parser.add_argument(
        "--project-docs", choices=PROJECT_DOC_GROUPS, default=None,
        help="read-reach group of project docs to list: agent-read (default for the walk), "
             "unread, or all. A --path file is listed whatever its group unless this is given.",
    )
    args = parser.parse_args()

    root = Path(args.root).resolve() if args.root else Path.cwd().resolve()
    include_dirs = _resolve_include_dirs(args.include_dir)
    skipped_dirs: list[Path] = []

    if args.path:
        candidates = [Path(p).resolve() for p in args.path]
    else:
        candidates = collect_candidates(root, include_dirs=include_dirs, skipped_out=skipped_dirs)

    # The citer scan root is decoupled from the candidate root: an orphan check
    # must see the WHOLE project (a .claude/docs doc is cited from CLAUDE.md /
    # skills outside that folder). Default to the candidates' .git project root;
    # fall back to --root when there is no git boundary.
    if args.citer_root:
        citer_root = Path(args.citer_root).resolve()
    else:
        anchor = candidates[0].parent if candidates else root
        # VCS marker (git/hg/svn/p4) -> an explicit --root -> cwd. `root` already
        # holds the explicit --root when one was given (or cwd otherwise), so
        # falling back to it here -- rather than straight to cwd -- is what makes
        # a marker-less --root scanned from a different process cwd resolve
        # correctly instead of silently indexing citations from cwd.
        citer_root = find_project_root(anchor) or root

    # Installed plugin-cache skills are part of the load graph but live outside
    # the project tree, so scan them as additional citation sources (unless
    # disabled). A repo doc referenced only by an installed plugin skill is not
    # an orphan.
    extra_citers = None
    if not args.skip_plugin_cache:
        config_dir = Path(args.config_dir).expanduser() if args.config_dir else _config_dir()
        extra_citers = list(plugin_cache_citer_files(config_dir, project_root=citer_root))

    import config_exclude

    excluder = config_exclude.load(citer_root, "discover_project_doc")
    if excluder is None:
        return 1
    excluded = [p for p in candidates if excluder.excluded(p)]
    candidates = [p for p in candidates if not excluder.excluded(p)]

    inbound = build_inbound_index(
        citer_root, candidates, extra_citer_files=extra_citers, include_dirs=include_dirs
    )
    records = [describe(p, inbound, citer_root) for p in candidates]
    classify_read_reach(records, citer_root, include_dirs, exclude=excluder)
    group = args.project_docs or ("all" if args.path else "agent-read")
    if group != "all":
        records = [r for r in records if r["kind"] != "project_doc" or r["readReach"] == group]

    skipped = sorted(
        (str(_relative_or_self(p, root)), "link" if is_link_dir(p) else "noise-name")
        for p in skipped_dirs
    )
    skipped_rel = [rel for rel, _ in skipped]

    if args.json:
        # Same shape as discover_claude_md.py / discover_skill.py: a flat LIST
        # unchanged for the common case of no skips, plus one "skipped_dir"
        # record (no "path"/other file keys) appended per pruned directory.
        payload = [{"index": i + 1, **rec} for i, rec in enumerate(records)]
        payload.extend({"skipped_dir": rel, "reason": reason} for rel, reason in skipped)
        payload.extend(config_exclude.record(excluder, p) for p in excluded)
        print(json.dumps(payload, indent=2))
        return 0

    if excluded:
        print(f"excluded {len(excluded)} file(s) by the exclude_paths config:")
        for p in excluded:
            print(f"  - {excluder.relative(p)}")
        print()
    if not records:
        print(f"No project documents found under {root}.")
    else:
        print(f"Project documents under {root}:\n")
    for i, rec in enumerate(records, start=1):
        try:
            display = Path(rec["path"]).relative_to(root)
        except ValueError:
            display = rec["path"]
        orphan = "ORPHAN" if rec["inbound_citations"] == 0 else f"{rec['inbound_citations']} ref"
        kind = rec["kind"]
        tag = "proj-doc" if kind == "project_doc" else (
            "skill-ref" if kind == "skill_reference" else "claude-art")
        extras = ""
        if rec.get("generated"):
            extras += " [generated]"
        if rec.get("role_hint"):
            extras += f" [{rec['role_hint']}]"
        print(f"  {i:>3}. [{tag:<10}] [{rec['lines']:>4}L] [{orphan:<7}] {display}{extras}")

    if skipped_rel:
        print(f"\nskipped {len(skipped_rel)} directory/ies pruned as noise names or links "
              "(--include-dir opts a noise name back in; a symlink or junction is never walked):")
        for rel in skipped_rel:
            print(f"  - {rel}")
    return 0


def _relative_or_self(path: Path, root: Path) -> Path:
    try:
        return path.relative_to(root)
    except ValueError:
        return path


if __name__ == "__main__":
    # A config file needs pyyaml to read `exclude_paths:`; the vendored guard
    # (stdlib-only) re-execs under the skills-kit venv, a no-op when already there.
    _PLUGIN_SCRIPTS = _PLUGIN_ROOT / "scripts"
    if str(_PLUGIN_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_PLUGIN_SCRIPTS))
    import bootstrap_guard

    bootstrap_guard.reexec_under_plugin_venv("skills-kit")
    sys.exit(main())
