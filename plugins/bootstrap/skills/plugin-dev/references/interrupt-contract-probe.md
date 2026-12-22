# Interrupt contract: probing for the module

## Probing for the module

A shared-lib link pins no version, and a long-running process keeps the copy
it imported. Probe before recording any wait, and hold two constants of your
own: the contract literal you need and the bootstrap version that carries it.
`CONTRACT_V1` is carried by bootstrap 0.137.0. The probe distinguishes four
states:

1. `import bootstrap_lib` raises `ModuleNotFoundError`: absent. Tell the user
   to run `claude plugin install bootstrap@plugins-kit`.
2. `from bootstrap_lib import interrupt_contract` raises `ModuleNotFoundError`
   with `exc.name == "katsoft_contracts"`: the katsoft-contracts distribution
   is missing from this venv; declare `katsoft-contracts>=1.0,<2` in the
   plugin's pyproject.toml (bootstrap installs it); updating bootstrap does
   not fix it. The message shown to the user names an update of your plugin,
   not the manifest.
3. Too old or stale, when any of these holds:
   - `bootstrap_lib.interrupt_contract` does not import;
   - `SUPPORTED_CONTRACTS` is missing, or your literal is not in it;
   - a function you call is missing;
   - `inspect.signature(<function>).bind(<the exact arguments you pass>)`
     raises `TypeError`.

   Tell the user to run `claude plugin update bootstrap@plugins-kit` and
   restart, naming the version from YOUR constant.
4. Otherwise: usable.

Never read the version for a message from the module: a stale module cannot
know the version that replaced it.

```python
import inspect

REQUIRED_CONTRACT = "plugins-kit.interrupt-contract/v1"
INTERRUPT_CONTRACT_BOOTSTRAP = "0.137.0"
PLUGIN_REF = "<your-plugin>@<marketplace>"  # your plugin, as users install it

# Every call your plugin makes, with the exact arguments it passes.
_CALLS = (
    ("check_request", (), {
        "envelope": "", "kind": "", "request_schema": {}, "payload": {},
        "expires_in_s": None, "accepted_envelopes": (), "owner": "",
        "validator": None,
    }),
    ("validate_input", ({}, None), {"validator": None}),
    ("decision_outcome", ("answer",), {"input": None, "reason": None}),
    ("same_resolution", (), {
        "stored_outcome": "", "stored_input_json": None, "stored_reason": None,
        "outcome": "", "input": None, "reason": None,
    }),
    ("resolution_document", (), {
        "resolution_envelope": "", "interrupt_id": "", "kind": "",
        "outcome": "", "input": None, "payload": {}, "resolved_at": 0.0,
    }),
)


def _interrupt_contract():
    try:
        import bootstrap_lib  # noqa: F401
    except ModuleNotFoundError as exc:
        raise MySupportError(
            "interrupts need bootstrap: "
            "claude plugin install bootstrap@plugins-kit"
        ) from exc
    too_old = (
        f"interrupts need bootstrap >= {INTERRUPT_CONTRACT_BOOTSTRAP}: "
        "claude plugin update bootstrap@plugins-kit, then restart"
    )
    try:
        from bootstrap_lib import interrupt_contract as module
    except ModuleNotFoundError as exc:
        if exc.name == "katsoft_contracts":
            raise MySupportError(
                f"interrupts need katsoft-contracts, which {PLUGIN_REF}'s "
                f"venv lacks: claude plugin update {PLUGIN_REF}, then restart"
            ) from exc
        raise MySupportError(too_old) from exc
    except ImportError as exc:
        raise MySupportError(too_old) from exc
    if REQUIRED_CONTRACT not in getattr(module, "SUPPORTED_CONTRACTS", ()):
        raise MySupportError(too_old)
    for name, args, kwargs in _CALLS:
        function = getattr(module, name, None)
        if not callable(function):
            raise MySupportError(too_old)
        try:
            inspect.signature(function).bind(*args, **kwargs)
        except (TypeError, ValueError) as exc:
            raise MySupportError(too_old) from exc
    return module
```

Probe the validator the same way, with a constant of your own for the
`katsoft-llm-kit` release that carries the subset (the `llm_kit` library carries
`llm-scripting-kit.json-schema-subset/v1` in every release):

- `llm_kit` does not import: absent. The `katsoft-llm-kit` distribution is
  missing from this plugin's venv; declare `katsoft-llm-kit>=A.B,<N` in the
  plugin's pyproject.toml (bootstrap installs it). Installing the llm-kit plugin
  does not fix it. As in state 2, the message shown to the user names an update
  of your plugin.
- `llm_kit.schema.json_schema` does not import, its
  `SUPPORTED_SUBSETS` is missing or lacks the literal, `check_schema` or
  `validate` is not callable, or `check_schema({}, subset=...)` or
  `validate({}, None, subset=...)` does not bind: too old or stale. Raise the
  lower bound of that requirement to the release in your constant; bootstrap
  then updates the venv, and the user restarts.

Hold the subset literal in your own module as a string; do not read it from
either module for a message. Run both probes before the first write, so that
no wait is recorded under rules your plugin could not load.

Choose the edge class (REQUIRED, REFUSE, or DEGRADE) for your plugin with
[optional-plugin-dependencies](optional-plugin-dependencies.md). A wait
recorded without the contract would be read as a checked wait, so a plugin
that can work without waiting REFUSES the waiting verbs, and a plugin that
cannot is REQUIRED. A plugin that calls the module declares
`"shared_lib_imports": ["bootstrap_lib"]` in its `bootstrap.json` and declares
`katsoft-contracts>=1.0,<2` in its pyproject.toml (bootstrap 0.161.0 and later
resolve the module from that distribution), and a
REQUIRED edge sets `requires_bootstrap` to the version that carries the call
shapes it uses.
