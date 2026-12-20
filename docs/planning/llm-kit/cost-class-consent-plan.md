# llm-kit cost classes and per-machine consent (S1) -- plan

Status: superseded by [consent-design.md](../shared-lib-packaging/consent-design.md). The class names `free`, `usage` and `spend` in the body below were renamed to `local`, `subscription` and `metered`.

Plan revision: 2 by opus 2026-10-21 after a codex/sol cross-check (verdict UNSOUND on revision 1); source design docs/planning/task-kit-dashboard/databench-integration-review.md.


I changed no files. **[E]** means I checked it (file:line, or a command run on this machine). **[H]** means it is a hypothesis.

Premises ([E]/[H] evidence behind the interfaces): [cost-class-consent-plan-premises.md](cost-class-consent-plan-premises.md). Should read when checking the evidence for an interface rule below.

### Interfaces

**`registry/cost.py`** (created by this plan; pure, layer 0):
```python
FREE, USAGE, SPEND = "free", "usage", "spend"; COST_CLASSES = (FREE, USAGE, SPEND)
SUBSCRIPTION, METERED, UNKNOWN = "subscription", "metered", "unknown"
BILLING_DIVERTING_VARS: tuple[str, ...]          # == claude_bg's 8 names
@dataclass(frozen=True) class HarnessAuth: state: str; reason: str
@dataclass(frozen=True) class CostVerdict: cost_class: str; reason: str
def is_unmetered(entry: EndpointEntry) -> bool
def normalize_allow(allow: Iterable[str] | None) -> frozenset[str] | None  # ValueError on unknown
def classify(entry: EndpointEntry | None, *, entries: Mapping[str, EndpointEntry] | None = None,
             harness_auth: Mapping[str, HarnessAuth] | None = None) -> CostVerdict
def cost_class(entry, **kw) -> str
```
Rules, applied in order:
1. `entry is None` -> spend, reason "no registry entry: billing undeclared".
2. `kind == "harness"` with `h = (entry.harness or "").lower()`:
   - If `h` is `claude` or `codex` and `harness_auth[h].state == SUBSCRIPTION`, the entry is usage.
   - Otherwise (including a missing key) it is spend, with the reason taken from the auth record.
   - opencode or any other harness is spend.
3. `kind == "transport"` with `frontdoor: true`: tiers are the transport entries in `entries` whose `routing.group == entry.model`. The entry is free only if that set is non-empty and every tier is unmetered. Otherwise it is spend, with the reason "no tiers declared for group G" or "tier T metered". The entry's own `billing` does not count.
4. Any other transport is free if it is unmetered, and spend otherwise.
5. Any other kind is spend.

**`adapters/harness_auth.py`** (created by this plan; does I/O; never raises):
```python
def claude_auth(env: Mapping[str, str] | None = None, *, runner=subprocess.run, timeout_s: float = 10) -> HarnessAuth
def codex_auth(env: Mapping[str, str] | None = None, *, codex_home: Path | None = None) -> HarnessAuth
def probe_harness_auth(harnesses: Iterable[str], env=None) -> dict[str, HarnessAuth]
```
- **`claude_auth`:** if any diverting variable is set and non-empty, the result is METERED and names the variable. Otherwise it runs `claude auth status`. `authMethod == "claude.ai"` with `apiProvider == "firstParty"` gives SUBSCRIPTION. Any other value gives METERED. A launch failure, timeout or parse failure gives UNKNOWN.
- **`codex_auth`:** a non-empty `CODEX_API_KEY` or `OPENAI_API_KEY` in the environment gives METERED. The auth file is `$CODEX_HOME/auth.json`, or `~/.codex/auth.json` when `CODEX_HOME` is unset. `auth_mode == "chatgpt"` with a null or empty `OPENAI_API_KEY` gives SUBSCRIPTION, but only if `config.toml` (read with tomllib) selects no `model_provider` other than `openai`, at top level or in the active `profile`, and does not set `forced_login_method = "api"`. A missing or unreadable file gives UNKNOWN. Anything else gives METERED. Secrets are never logged, and reasons name fields, not values.

**`registry/consent.py`** (created by this plan):
```python
def default_consent_path() -> Path   # Path.home()/".claude/plugins/data/plugins-kit/llm-kit/consent.json", per call
@dataclass(frozen=True) class Consent:
    usage: bool; spend: bool; source: str  # file|absent|unreadable
    path: Path; note: str
    @property allowed -> frozenset[str]
def load_consent(path: Path | None = None) -> Consent      # catches OSError/decode/schema -> free-only + note
def save_consent(*, usage: bool, spend: bool, path: Path | None = None) -> Path  # errors propagate
```
- File format: `{"schema":1,"usage":bool,"spend":bool,"updated_at":iso}`. Only real booleans are accepted.
- Save is atomic: write a tmp file in the same directory, then `Path.replace`.
- Callers that opt in must print `Consent.note` themselves. The floor does not carry it.

**`dispatch/declaration.py` changes:**
- Add `DISPOSITION_SWITCHED_OFF = "switched-off"`. `Disposition` gains `cost_class: Optional[str] = None`, which `to_json` emits only when it is not None.
- `describe(..., allow=None, harness_auth=None)` and `run(..., allow=None)`:
  - `run` normalizes `allow` once through `normalize_allow` and passes the frozenset on every attempt.
  - When `allow` is None, `describe` does no classification and no auth probing.
  - Otherwise `describe` probes auth lazily, once, only for the claude/codex harnesses it meets, unless the caller supplies `harness_auth`. `run` probes once and reuses the result across attempts.
- **Where the check sits:** after the unroutable checks and before the requirements matcher. It calls `classify(merged, entries=entries, harness_auth=...)`. When the class is not allowed, the entry gets `settle(SWITCHED_OFF, f"{cls} not allowed: {reason}")` with its `cost_class` set.
- `Ranking` gains `switched_off: tuple[Disposition, ...] = field(default=(), repr=False)`.
  - When the tuple is non-empty, `render()` adds a line `Switched off: <id> (<class>), ...` and `to_json()` adds a `"switched_off"` key.
  - When it is empty, the output is byte-identical to the output before this change.
  - The docstrings must state that switched-off entries are shown, not hidden.
- `NoUsableRoutingTarget` gains a `switched_off_ids` property. Its message is unchanged apart from the per-entry detail.

**`frontdoor/acceptance.py`:** `is_paid(entry)` becomes `not is_unmetered(entry)`.

**CLI:**
- `cli/consent.py`: `llm-kit consent show [--json]` and `consent set [--usage on|off] [--spend on|off]` (partial update; exit 2 if neither flag is given).
- `cli/__init__.py`: add the `"consent"` group and its branch in `_run_group`.
- `cli/models.py`: `models describe --allow free,usage`.

Units and checks C1-C20: [cost-class-consent-plan-units-and-checks.md](cost-class-consent-plan-units-and-checks.md). Must read when implementing or verifying S1.

### Repo rules
- **Opinion razor:** the only seam this plan adds is the consent file, and you ruled on it. Its free-only default applies only to callers that pass `allow`.
- **Write path:** one user-scoped path added by this plan, from `default_consent_path()`. It is not derived from the script's location.
- **Shipped model families:** S1 changes no shipped declaration. An opted-in caller running an all-harness declaration with no consent hits the floor, and the caller prints `note`.
- **Consumers in S2 and S3:** probe the `allow` keyword (`inspect.signature`) and `llm_kit.registry.consent.load_consent`, and give different messages for "absent" and "too old" (plugins/CLAUDE.md, "Optional use of another plugin", ~L504-506).

### Version bump and publishing
- llm-kit goes **0.3.2 -> 0.4.0** in `plugin.json` and `pyproject.toml`. `requires_bootstrap` stays at 0.157.0, because the plan adds no `bootstrap_lib` call.
- Docs: a "Cost classes and consent" section in llm-kit's CLAUDE.md and README.
- Publish with `uv run python scripts/publish.py` (pre-authorized, CLAUDE.md:5).
- Smoke-test with `claudx`: `llm-kit consent show`, `consent set --usage on`, and `models describe <ids> --allow free,usage`. The last one exercises the real `claude auth status` and codex auth probes.

### Critical files for implementation
- katsoft-libs `packages/katsoft-llm-kit/src/llm_kit/dispatch/declaration.py`
- katsoft-libs `packages/katsoft-llm-kit/src/llm_kit/registry/model_endpoints.py`
- katsoft-libs `packages/katsoft-llm-kit/src/llm_kit/adapters/codex_backend.py`
- katsoft-libs `packages/katsoft-llm-kit/src/llm_kit/pipeline/execution/drivers/claude_bg.py`
- katsoft-libs `packages/katsoft-llm-kit/src/llm_kit/frontdoor/acceptance.py`
- katsoft-libs `packages/katsoft-llm-kit/src/llm_kit/cli/__init__.py`

Amendment 2a (codex auth through `codex doctor --json`; replaces the codex premises, the `codex_auth` spec and C8-C9): [cost-class-consent-plan-amendment-2a.md](cost-class-consent-plan-amendment-2a.md). Must read when implementing or reviewing `codex_auth`.
