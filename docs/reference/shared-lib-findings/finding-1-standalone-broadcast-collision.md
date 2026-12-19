## Finding 1: two marketplaces publishing one package name collide in the standalone broadcast

**Confirmed.**

`_phase_shared_libs` (`engine.py`) runs an owner phase and a consumer phase.
The owner phase's `shared_root` is already scoped per marketplace:

```
shared_root = os.path.join(os.path.dirname(ctx.data_dir), "_shared_libs")
```

`ctx.data_dir` is `<data_root>/<marketplace>/<plugin>`, so `shared_root` is
`<data_root>/<marketplace>/_shared_libs` -- distinct per marketplace. But the
broadcast target is not:

```
link_shared_lib(lib_name, find_standalone_python(), shared_root)
```

`find_standalone_python()` (`shared_lib.py`) always returns the same single,
machine-wide interpreter path regardless of marketplace. `link_shared_lib`
resolves that interpreter's site-packages (`purelib_of`) and writes
`os.path.join(site, f"{name}.pth")` -- keyed only by package name, in the one
site dir every standalone-Python consumer shares. If marketplace A and
marketplace B each declare a `shared_libs` entry named `foo`, both write
`foo.pth` into the same site dir, each pointing at its own marketplace's
`_shared_libs/foo/`. Whichever plugin's manifest is processed last -- within a
pass, or across passes over time -- silently overwrites the other's link; the
standalone interpreter can resolve only one marketplace's `foo` at a time, with
no diagnostic naming the collision.

The consumer side does not have this problem, and the code shows the fix was
deliberate there. `_shared_lib_convergence_sweep` (`engine.py`) derives its
`shared_root` per plugin via `_plugin_data_dir`, whose docstring explains that
an earlier version of this function keyed by the *engine's* marketplace alone
and "collides when two marketplaces ship same-named plugins... each engine
iterates ALL installed plugins and writes the foreign-marketplace plugin into
its own tree, so the per-plugin data dir AND the derived `_shared_libs` sync
target last-writer-win between the two copies." The sweep's own dedup key is
explicit about the same class of bug: `key = (getattr(plugin_info,
"marketplace", ""), plugin_info.name, lib_name)`, with the comment "Include
marketplace in the dedup key: same-named plugins from two marketplaces link
into their own trees and must not skip each other."

So the exact failure mode named in this finding was identified and fixed for
the owner's sync target and for every consumer venv's link target. The
standalone broadcast was not brought under that fix: `find_standalone_python()`
takes no marketplace argument, and there is exactly one standalone interpreter
machine-wide for it to target.
