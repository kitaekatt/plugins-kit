# Measured files

## Languages and extensions

The runner owns one table mapping a language to its file extensions. Pruning
uses it, and only it. A `languages` entry is the value in the first column:

| `languages` entry | Language | Extensions |
|---|---|---|
| `python` | Python | `.py` |
| `typescript` | TypeScript | `.ts` `.tsx` `.mts` `.cts` |
| `javascript` | JavaScript | `.js` `.jsx` `.mjs` `.cjs` |
| `gdscript` | GDScript | `.gd` |
| `cpp` | C++ | `.cpp` `.cc` `.cxx` `.c++` `.h` `.hpp` `.hh` `.hxx` |

Files whose extension is in the table but whose language is not in
`languages` are removed from the snapshot. Files with any other extension are
left in place, with their relative paths preserved. That includes manifests,
configs and data, and also source files of languages outside the table: the
tools read Clojure (`.clj` `.cljc` `.cljs` `.bb`, and `.cljd` for dryer), Java
(`.java`), Go (`.go`) and Rust (`.rs`) too, so such files under a source root
ARE measured. Add them to `exclude` to leave them out.

The two tools read the table's extensions per lane. dryer reads every
extension above except `.c++` and `.hxx`. crapper reads every extension above,
and scores JavaScript as TypeScript. Both skip, on their own, every file under a
directory named `test`, `tests`, `spec`, `specs` or `__tests__`, JavaScript and
TypeScript files named `*.test.*` or `*.spec.*`, and Python `conftest.py`,
`*_test.py` and `test_*.py`; the coverage table counts those as skipped, not
measured. Complexity is measured without coverage for every language:
`lanes.complexity.coverage` must be `false`, and a config that sets it to
`true` is refused. See each lane's reference.

The tools also skip, on their own, test files (`test_*.py`, `*_test.py`,
`conftest.py`, `*_test.go`, `*.test.ts`, `*.spec.ts` and the like) and the
directories named `test`, `tests`, `spec`, `specs`, `__tests__`, `vendor`,
`node_modules`, `build`, `dist`, `out`, `target`, `coverage`, `testdata`,
`venv`, `.venv` and `__pycache__`, among others, and `.d.ts` files. That holds even inside a
source root. The tools have no test file-name rule for C++, GDScript, Java or
Rust: a test file in those languages under a source root is measured unless a
skipped directory holds it. Add it to `exclude` to leave it out.

## Snapshot modes

The tools never run on the repository itself. The runner selects, from git's file list,
the files under `source_roots` and `test_roots` that survive `exclude` and `languages`, copies only those into a temporary directory, runs the lanes there, and removes the
directory when the run ends, whether it succeeded or failed. Any files a tool
writes beside the code it scans land in that copy, not in the target.

| Mode | Which files the runner selects from |
|---|---|
| `head` | The files committed at HEAD, with their committed content (`git archive HEAD`). Uncommitted edits and untracked files are not measured. |
| `working-tree` | Every file `git ls-files --cached --others --exclude-standard` lists that exists on disk: tracked files with their uncommitted edits, plus untracked files that are not git-ignored. Ignored files are not measured. |

Every report records the mode, the HEAD sha, and the paths `git status --porcelain`
lists (the config file itself is not counted; `report.md` names the paths), so a `head` report on a dirty tree says so.

## What a report says about coverage

`report.md` and `findings.json` (`target.coverage`) count extensions, folded to
lower case, over the files tracked in the target (all of git's file list, not
only the source roots) against the files handed to each lane (`measured`) and the files the
lane's tool skips as tests (`skipped (tests)`, per lane; also `skipped` in
`findings.json`, and `lanes[].detail.files_skipped_by_tool`). Files skipped as
tests are in neither the measured count nor `files_without_scored_functions`.
Files the tools skip for another reason (`vendor`, `build` and similar
directories, `.d.ts` files) still count as measured, and the complexity lane
lists them in `files_without_scored_functions`. The report table
lists every tracked extension in the language table above (`yes`), then every
other known source-language extension (`source, unmeasured`), then one
`other files: N` line for everything else (assets, data, config). The label
follows the table, not the tools: `.go`, `.java`, `.rs`, `.clj` and `.cljs`
show as `source, unmeasured`, and `.cljc`, `.cljd` and `.bb` count under
`other files`, although the tools measure such files under a source root.
`findings.json` keeps every
extension, each with `kind`: `measured`, `source-unmeasured` or `other`. A
duplication lane's status is `no-comparable-source` when fewer than two files in
the language table's languages are selected for dryer but at least one such file
is selected for some lane. Files of languages outside the table do not count
toward the two, so their duplication is not scanned in that case.
