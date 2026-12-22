# Commands

## Proposing a config: `init`

`code_audit.py init --target <dir>` prints a proposed config.yaml to stdout and
writes nothing. It counts `git ls-files` extensions and proposes the languages
the lanes read. Source roots are top-level directories holding supported files, except test and
vendored directories; hidden directories count when git tracks supported files
in them. Each such top-level directory is proposed as the deepest directory
holding all its supported files: `artsource/wood-shader-lab/...` proposes
`artsource/wood-shader-lab`, and a top whose files span several subdirectories is
proposed as the top itself (`src/a/x.py` and `src/b/y.py` give `src`). A
top-level directory with exactly one supported file is not rooted: init lists
that file in a comment as a stray. Top-level directories
named `test`, `tests`, `spec`, `specs` or `__tests__` become `test_roots`;
nested ones are not proposed. The comment block lists every source-language
extension no lane reads with its count (`.go`, `.rs`, ...) and one `other
files: N` line for the rest. It exits 2 when no tracked file has an extension a
lane reads or no source root can be proposed. Review the output with the user,
then save it as the config.

## Running against a config

With the config in place, a run from any directory:

```
"${BOOTSTRAP_PYTHON:?requires bootstrap >= 0.120.0}" "${CLEAN_CODE_KIT_ROOT:?requires a bootstrap engine pass; run bootstrap run}/scripts/code_audit.py" run --target <dir>
```

`--target` may be any directory inside the repository (default: the current
directory); the target is the top level of the repository containing it.
`--lane <name>` (repeatable) limits the run to the named lanes, enabled or
not; without it every lane with `enabled: true` runs. `--snapshot
head|working-tree` overrides the config's mode.

On success stdout carries one line per lane run, in registry order
(`<lane>: <status>, <n> findings, <seconds> s`), and the last line is
`REPORT <absolute report directory>`.
