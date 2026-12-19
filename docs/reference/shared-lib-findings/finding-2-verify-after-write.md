## Finding 2: a failed import verification leaves the new link installed

**Confirmed at review time (2026-09-20). Fixed in bootstrap 0.123.0
(2026-09-20).**

`link_shared_lib` (`shared_lib.py`) wrote the `.pth` file before checking that
the import it promises actually works:

```
try:
    write_atomic(pth, desired + "\n")
except OSError as e:
    return SharedLibResult(name, "failed", f"failed to write {pth}: {e}")

if not _verify_import(python, name):
    return SharedLibResult(name, "failed", f"wrote {pth} but `import {name}` still fails")
return SharedLibResult(name, "linked", f"linked -> {pth}")
```

On a failed `_verify_import`, the function returned `status="failed"`, but the
`.pth` it had just written was already on disk -- nothing removed it. A
consumer venv, or the standalone interpreter, was left with a working path
entry pointing at a package that did not actually import cleanly under that
interpreter.

This compounded because the function's own cache check runs before any of the
above:

```
pth = os.path.join(site, f"{name}.pth")
desired = 'import sys; sys.path.insert(0, r"%s")' % entry_dir
if _read_text(pth) == desired:
    return SharedLibResult(name, "cached", f"linked (cached, {pth})")
```

Once a failed attempt had written `desired` to `pth`, every later pass read
that content back unchanged and returned `"cached"` -- without calling
`_verify_import` again. A link that never actually verified was therefore
treated as settled after its first failure, not retried.

Contrast with `sync_shared_lib` (the owner-side publish, same file), whose
`verify_python` check runs against the *staged* copy (`stage_root`) before
`_swap_directory` installs it as `dest_pkg`:

```
proc = subprocess.run([verify_python, "-c",
    f"import sys; sys.path.insert(0, {stage_root!r}); import {name}"], ...)
if proc.returncode != 0:
    return SharedLibResult(name, "failed", ...)
...
_swap_directory(stage_pkg, dest_pkg)
```

A failed owner verification leaves the previously-published (working) copy in
place, because the swap never happens. `link_shared_lib` had no staging step to
verify against before committing -- it wrote directly to the final path -- so
it lacked the safety property `sync_shared_lib` has. Pre-write verification was
never an option for `link_shared_lib` the way it is for `sync_shared_lib`: the
`.pth` is what makes `import <name>` resolve in the first place, so a check
run before the write would fail by construction.

**The fix is a rollback, not a reorder.** `link_shared_lib` now reads the
`.pth`'s exact prior content (`_read_raw`, unstripped, distinct from the
`_read_text` the cache check uses) immediately before the write, so it has a
true "prior state" to return to -- the file's previous bytes, or `None` when
there was no prior `.pth` at all. When `_verify_import` still fails after the
write, `_rollback_pth` either restores that prior content byte-for-byte
(`write_atomic`, so the restore is itself torn-write-safe) or removes the file
when there was nothing to restore. Either way, the next pass's cache check at
the top of `link_shared_lib` misses -- it will not find `desired` sitting in
`pth` -- so a never-verified link is retried instead of being trusted forever.
A rollback that itself fails (e.g. the file cannot be removed or rewritten) is
never swallowed: `_rollback_pth` reports it back through the `SharedLibResult`
message so a reader can tell a cleanly-retried failure from one that left a
broken `.pth` in place needing manual attention. Tests:
`TestLinkRollback` in `tests/bootstrap/test_shared_lib.py`, including two
control tests (a successful link still writes; a genuinely current link still
hits the cache path unchanged) so the rollback tests cannot pass vacuously.
