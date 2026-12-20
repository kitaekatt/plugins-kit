## Finding 6: `find_standalone_python` duplicates `interpreter_env.standalone_python` with a different POSIX path

**Confirmed.**

`find_standalone_python` (`shared_lib.py`):

```
base = os.path.join(os.path.expanduser("~"), ".local", "share",
                     "python-standalone", "python")
candidate = (os.path.join(base, "python.exe") if sys.platform == "win32"
             else os.path.join(base, "bin", "python3"))
return candidate if os.path.exists(candidate) else None
```

`standalone_python` (`interpreter_env.py`):

```
if windows:
    path = os.path.join(home, ".local", "share", "python-standalone",
                        "python", "python.exe")
else:
    path = os.path.join(home, ".local", "bin", "python3")
```

The Windows candidates agree byte-for-byte:
`<home>/.local/share/python-standalone/python/python.exe`. The POSIX
candidates do not:

- `find_standalone_python()`: `<home>/.local/share/python-standalone/python/bin/python3`
  -- checked directly against the filesystem with `os.path.exists`.
- `standalone_python()`: `<home>/.local/bin/python3` -- per its own docstring,
  "the symlink the hook maintains" (i.e. a separate path the SessionStart hook
  is responsible for keeping current, not the interpreter's own install
  layout).

These encode two different beliefs about where the canonical interpreter lives
on POSIX. `interpreter_env.py`'s module docstring names
`STANDALONE_DIR_REL = ".local/share/python-standalone"` as a literal "MIRRORED
(not linked) in session-bootstrap.sh, bootstrap.sh, bootstrap-display.sh,
shell/project-python.sh, and defaults/config.json good_python_dir; a drift test
asserts the spellings agree." `shared_lib.py` is not in that mirrored list and
is not covered by that drift test. Every existing test that touches
`find_standalone_python` (`tests/bootstrap/test_shared_lib.py`) stubs it out
with `monkeypatch.setattr(shared_lib, "find_standalone_python", lambda: ...)`
rather than checking it against `standalone_python()`'s answer, so the two are
free to diverge further with nothing noticing.

Practical consequence: if the symlink `standalone_python()` relies on and the
interpreter's own `bin/python3` layout `find_standalone_python()` checks for
ever disagree -- the symlink missing, stale, or pointing elsewhere, or the
standalone Python distribution not laying out `bin/python3` where expected --
the two functions can resolve to different files, or one can resolve and the
other return nothing. `_phase_shared_libs`'s owner broadcast uses
`find_standalone_python()` exclusively; every other engine-side reference to
"the standalone interpreter" (`begin_pass`, persistent PATH writes, and the
rest of `interpreter_env.py`) uses `standalone_python()`. `link_shared_lib`
treats a `None` interpreter as a silent soft-skip (`not python or not
os.path.exists(python)` -> `status="skipped"`), so a `find_standalone_python()`
miss produces no error, only a broadcast that quietly does not happen even
though `standalone_python()` would have resolved a real, working interpreter.
