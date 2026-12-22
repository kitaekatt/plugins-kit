# Execution events: consumer probe

How a consumer probes for `bootstrap_lib.execution_event`, the module that
validates the envelope specified in [execution-events](execution-events.md).

## Probing for the module

A shared-lib link pins no version, and a long-running process keeps the copy
it imported. Probe before writing any fact or dispatching any call, and hold
two constants of your own: `REQUIRED_SCHEMA` (`SCHEMA_V1`, or a later literal
if you emit a later revision) and the bootstrap version that shipped it. The
probe distinguishes four states:

1. `import bootstrap_lib` raises `ModuleNotFoundError`: absent. Tell the user
   to run `claude plugin install bootstrap@plugins-kit`.
2. `from bootstrap_lib import execution_event` raises `ModuleNotFoundError`
   with `exc.name == "katsoft_contracts"`: the katsoft-contracts distribution
   is missing from this venv; declare `katsoft-contracts>=1.0,<2` in the
   plugin's pyproject.toml (bootstrap installs it); updating bootstrap does
   not fix it. The message shown to the user names an update of your plugin,
   not the manifest.
3. Too old or stale, when any of these holds:
   - `bootstrap_lib.execution_event` does not import;
   - `SUPPORTED_SCHEMAS` is missing, or `REQUIRED_SCHEMA` is not in it;
   - a callable you invoke is missing;
   - `inspect.signature(<constructor>).bind(**<the exact keywords you pass>)`
     raises `TypeError`, where the constructor is `make_event` or `Emitter`.

   Tell the user to run `claude plugin update bootstrap@plugins-kit` and
   restart, naming the version from YOUR constant.
4. Otherwise: usable.

Never read the version for a message from the module: a stale module cannot
know the version that replaced it.

The example below is a v1 emitter. A v2 emitter sets `REQUIRED_SCHEMA` to
`SCHEMA_V2`'s literal (and requires `SCHEMA_V1` too if it writes v1 events),
binds `schema=` among the keywords it checks, and names bootstrap 0.136.0, the
version that shipped v2. A v3 emitter does the same with `SCHEMA_V3`'s literal
and names bootstrap 0.137.0, the version that shipped v3; when it constructs
an `Emitter`, it binds `schema=` in that constructor's keywords too. A module
that supports `SCHEMA_V1` but not the literal you need is a too-old module,
and its message may say so (`supports ... but not /v3`).

```python
import inspect

REQUIRED_SCHEMA = "plugins-kit.execution-event/v1"
EXECUTION_EVENT_BOOTSTRAP = "0.135.0"
PLUGIN_REF = "<your-plugin>@<marketplace>"  # your plugin, as users install it


def _execution_event():
    try:
        import bootstrap_lib  # noqa: F401
    except ModuleNotFoundError as exc:
        raise MySupportError(
            "execution events need bootstrap: "
            "claude plugin install bootstrap@plugins-kit"
        ) from exc
    too_old = (
        f"execution events need bootstrap >= {EXECUTION_EVENT_BOOTSTRAP}: "
        "claude plugin update bootstrap@plugins-kit, then restart"
    )
    try:
        from bootstrap_lib import execution_event as module
    except ModuleNotFoundError as exc:
        if exc.name == "katsoft_contracts":
            raise MySupportError(
                f"execution events need katsoft-contracts, which {PLUGIN_REF}'s "
                f"venv lacks: claude plugin update {PLUGIN_REF}, then restart"
            ) from exc
        raise MySupportError(too_old) from exc
    except ImportError as exc:
        raise MySupportError(too_old) from exc
    if REQUIRED_SCHEMA not in getattr(module, "SUPPORTED_SCHEMAS", ()):
        raise MySupportError(too_old)
    make_event = getattr(module, "make_event", None)
    if not callable(make_event):
        raise MySupportError(too_old)
    try:
        inspect.signature(make_event).bind(
            seq=0, run_id="r", event="result", plugin="p", at=None,
            unit_id=None, attempt_id=None, payload=None,
        )
    except TypeError as exc:
        raise MySupportError(too_old) from exc
    return module
```

Choose the edge class (REQUIRED, REFUSE, or DEGRADE) for your plugin with
[optional-plugin-dependencies](optional-plugin-dependencies.md). A plugin that
calls the module declares `"shared_lib_imports": ["bootstrap_lib"]` in its
`bootstrap.json` and declares `katsoft-contracts>=1.0,<2` in its
pyproject.toml (bootstrap 0.161.0 and later resolve the module from that
distribution), and a REQUIRED edge sets `requires_bootstrap` to the version
that shipped the call shape it uses.

## Why a stale module is safe

- A process that imported a v1-only module validates every v1 event exactly as
  any later module does, because v1 is frozen.
- The same process refuses an event written under a later revision at
  `schema`, with a named error.
- An emitter that needs a later revision finds it missing at its own probe,
  before any fact is written.
- `bootstrap_lib.execution_event` is an alias of
  `katsoft_contracts.execution_event` (through the stdlib-only
  `bootstrap_lib._contracts_alias`), and that module imports only the standard
  library, so a process holding copies of two `bootstrap_lib` generations
  cannot break it internally; both resolve to the one installed
  katsoft-contracts module.
