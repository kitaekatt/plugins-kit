## Finding 4: the published copy carries no version marker

**Confirmed, with one nuance.**

`sync_shared_lib` (`shared_lib.py`) writes exactly two things under
`entry_dir = <shared_root>/<name>/`: the copied package tree at
`<entry_dir>/<name>/`, and a hash file:

```
hash_file = os.path.join(entry_dir, ".src.sha256")
...
with open(hash_file, "w", encoding="utf-8") as f:
    f.write(current + "\n")
```

`current` is `_hash_tree(src_pkg)`'s sha256 over every file's relative path and
bytes -- a change-detection fingerprint used only to decide whether to skip a
re-sync (`if os.path.isdir(dest_pkg) and _read_text(hash_file) == current:
return cached`). It carries no ordering and no relationship to the owning
plugin's semantic version; it cannot tell a consumer "this is newer than that."
Nothing else is written -- no `.version` file, no copy of the owner's
`plugin.json` version.

`library-consumption.md`'s cross-cutting section tells a consumer needing a
minimum capability to "probe for that capability at runtime... check for the
symbol, function, or behavior it actually needs (`hasattr`, a version constant
the library itself exports and documents, a try/except around the specific
call)." The nuance: that advice does not strictly require a version file
bootstrap itself writes -- if the *owner package's own source* defines something
like `__version__` in its `__init__.py`, `sync_shared_lib`'s `shutil.copytree`
carries it into the published copy unchanged, and a consumer probing
`pkg.__version__` would see it. But bootstrap's publish path supplies no such
marker itself, does not require one, and does not keep one in sync with the
owning plugin's `plugin.json` version if one happens to exist. A consumer with
no reason to expect the owner package to self-version has nothing on disk to
probe, exactly as the finding states.
