"""The answer chain: phases by cost-class allow set, persistent re-selection, validation and grounding, and the
llm-kit probe (summary-on-commit-plan.md D2 and U3 checks; databench-integration-plan.md M5, U3 re-cut).

The chain runs against the real ``llm_kit`` library (its ``RunResult``, ``Attempt``, ``RunRequest``,
``BackendOptions`` and ``NoUsableRoutingTarget``) with a fake ``RunFn`` that stands in for ``declaration.run``:
it honours ``exclude`` and ``allow`` as llm-kit does, and replays scripted outcomes. No model is called.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from task_system import answer_chain
from task_system.answer_chain import (
    AnswerRejected, Allowed, LlmKitAbsent, NoAnswer, ask, check_answer, parse_allow, resolve_allow,
)
from task_system.answers_config import AnswersConfig
from task_system.answers_types import InputBundle, Question

LLM_KIT_LIB = (Path(__file__).resolve().parents[2] / "packages" / "katsoft-llm-kit" / "src").resolve()


@pytest.fixture
def llm(monkeypatch):
    """The real llm-kit library on sys.path for this test (the autouse conftest fixture hides it otherwise)."""
    monkeypatch.syspath_prepend(str(LLM_KIT_LIB))
    from llm_kit.dispatch import declaration  # noqa: PLC0415
    from llm_kit.registry import consent  # noqa: PLC0415

    return SimpleNamespace(declaration=declaration, consent=consent)


@pytest.fixture
def consent_file(llm, monkeypatch, tmp_path):
    """An empty consent location (no file yet) that llm-kit reads and writes for this test."""
    path = tmp_path / "consent.json"
    monkeypatch.setenv("LLM_KIT_CONSENT_FILE", str(path))
    return path


ORIENTATION_SCHEMA = {
    "type": "object", "required": ["headline", "next"], "additionalProperties": False,
    "properties": {"headline": {"type": "string", "maxLength": 100}, "next": {"type": "string", "maxLength": 60}},
}
DECISIONS_SCHEMA = {
    "type": "object", "required": ["decisions"], "additionalProperties": False,
    "properties": {"decisions": {"type": "array", "maxItems": 5, "items": {
        "type": "object", "required": ["item", "evidence"], "additionalProperties": False,
        "properties": {"item": {"type": "string"}, "evidence": {"type": "string"}, "default": {"type": "string"}},
    }}},
}


def make_question(schema=ORIENTATION_SCHEMA, grounding=(), models=None, effort=None, prompt="Answer as JSON.") -> Question:
    return Question(
        id="q", version=1, title="Q", applies_to=("active",), inputs=("plan_md",), max_input_chars=1000,
        script=None, prompt=prompt, answer_schema=schema, grounding=tuple(grounding), models=models,
        effort=effort, source=Path("q.yaml"), digest="0" * 64,
    )


BUNDLE = InputBundle(
    task_id="t", texts=(("plan_md", "Use the blue deploy lane.\nDefault: ship on Friday."),), truncated=(),
)
GOOD = json.dumps({"headline": "A headline", "next": "Do the next thing"})
CONFIG = AnswersConfig(models=("qwen", "luna", "haiku"), effort="medium", sources=())
CLASSES = {"qwen": "local", "qwen2": "local", "luna": "subscription", "haiku": "subscription", "sp": "metered"}


class FakeRun:
    """A ``declaration.run`` stand-in over a fake registry of ``{entry id: cost class}``.

    ``script[entry]`` is a list of outcomes, one consumed per dispatch: ``("ok", text)``, ``("halt", kind)``
    (llm-kit moves on to the next entry within the same run), or ``("error", message)`` (a task error that ends
    the run). Dispatching an entry with nothing scripted fails the test.
    """

    def __init__(self, llm, script, classes=CLASSES):
        self.d = llm.declaration
        self.script = {entry: list(outcomes) for entry, outcomes in script.items()}
        self.classes = classes
        self.calls: list[dict] = []
        self.dispatched: list[str] = []
        self.efforts: list[tuple[str, str | None]] = []

    def __call__(self, names, request, *, project_root, requirements, exclude, max_attempts, reachability_cache, allow):
        d = self.d
        self.calls.append({
            "names": list(names), "exclude": set(exclude), "allow": None if allow is None else set(allow),
            "requirements": requirements, "max_attempts": max_attempts, "options": request.options,
        })
        run_excluded = set(exclude)
        attempts: list = []
        while True:
            candidates = [
                n for n in names
                if n not in run_excluded and (allow is None or self.classes[n] in allow)
            ]
            if not candidates:
                raise d.NoUsableRoutingTarget(names, [], "process")
            entry = candidates[0]
            assert self.script.get(entry), f"{entry} was dispatched with nothing scripted"
            kind, payload = self.script[entry].pop(0)
            self.dispatched.append(entry)
            self.efforts.append((entry, request.options.effort))
            number = len(attempts) + 1
            if kind == "halt":
                attempts.append(d.Attempt(entry, number, None, halt=payload, outcome="halted"))
                run_excluded.add(entry)
                if len(attempts) >= max_attempts:
                    return d.RunResult(d.RUN_ATTEMPT_LIMIT, entry, None, tuple(attempts), "limit")
                continue
            if kind == "error":
                attempts.append(d.Attempt(entry, number, None, error=payload, outcome="failed"))
                return d.RunResult(d.RUN_FAILED, entry, None, tuple(attempts), f"task error: {payload}")
            attempts.append(d.Attempt(entry, number, None, outcome="completed"))
            return d.RunResult(d.RUN_COMPLETED, entry, SimpleNamespace(text=payload), tuple(attempts))


def classifier(entry_id: str) -> str:
    return CLASSES[entry_id]


ALL = ("local", "subscription", "metered")


class TestReselection:
    def test_a_halted_entry_is_never_selected_again(self, llm):
        # A halts inside run 1, B then fails with a task error (RUN_FAILED); run 2 must not return to A.
        run = FakeRun(llm, {"qwen": [("halt", "quota")], "qwen2": [("error", "bad")], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("qwen", "qwen2", "luna"), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert run.dispatched == ["qwen", "qwen2", "luna"]
        assert run.calls[1]["exclude"] == {"qwen", "qwen2"}
        assert asked.answerer.entry == "luna" and asked.answerer.tier == "subscription"
        assert asked.answerer.attempts == (
            ("qwen", "halted:quota"), ("qwen2", "failed"), ("luna", "completed"),
        )

    def test_the_exclusion_survives_the_phase_change(self, llm):
        run = FakeRun(llm, {"qwen": [("error", "bad")], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("qwen", "luna"), effort="medium", sources=())
        ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert run.calls[0]["allow"] == {"local"}
        assert run.calls[1]["allow"] == {"local"} and run.calls[1]["exclude"] == {"qwen"}
        assert run.calls[2]["allow"] == set(ALL) and run.calls[2]["exclude"] == {"qwen"}

    def test_every_entry_failing_is_reported_with_its_attempts(self, llm):
        run = FakeRun(llm, {"qwen": [("error", "x")], "luna": [("halt", "quota")]})
        config = AnswersConfig(models=("qwen", "luna"), effort="medium", sources=())
        with pytest.raises(NoAnswer) as caught:
            ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert caught.value.reason == "all-attempts-failed"
        assert caught.value.attempts == (("qwen", "failed"), ("luna", "halted:quota"))

    def test_a_run_that_reports_no_attempt_cannot_loop(self, llm):
        def silent(names, request, **kwargs):
            return llm.declaration.RunResult(llm.declaration.RUN_FAILED, None, None, (), "nothing")

        with pytest.raises(RuntimeError, match="no new attempt"):
            ask(make_question(), BUNDLE, CONFIG, allow=ALL, run=silent)


class TestPhases:
    def test_a_local_entry_is_dispatched_before_a_paid_one_listed_earlier(self, llm):
        run = FakeRun(llm, {"qwen": [("ok", GOOD)], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("luna", "qwen"), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert run.dispatched == ["qwen"]
        assert asked.answerer.entry == "qwen" and asked.answerer.tier == "local"
        assert run.calls[0]["allow"] == {"local"}

    def test_the_paid_phase_runs_only_when_the_local_phase_gave_no_answer(self, llm):
        run = FakeRun(llm, {"qwen": [("halt", "unreachable")], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("luna", "qwen"), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert run.dispatched == ["qwen", "luna"]
        assert asked.answerer.tier == "subscription"

    def test_local_only_runs_one_phase_and_never_dispatches_a_paid_entry(self, llm):
        run = FakeRun(llm, {"qwen": [("error", "x")], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("qwen", "luna"), effort="medium", sources=())
        with pytest.raises(NoAnswer):
            ask(make_question(), BUNDLE, config, allow=["local"], run=run, classify=classifier)
        assert run.dispatched == ["qwen"]
        assert {frozenset(call["allow"]) for call in run.calls} == {frozenset({"local"})}

    def test_nothing_usable_under_the_allowed_classes_is_a_waiting_state(self, llm):
        run = FakeRun(llm, {"luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("luna",), effort="medium", sources=())
        with pytest.raises(NoAnswer) as caught:
            ask(make_question(), BUNDLE, config, allow=["local"], run=run)
        assert caught.value.reason == "no-usable-entry" and caught.value.attempts == ()
        assert run.dispatched == []

    def test_consent_scope_without_metered_never_dispatches_a_metered_entry(self, llm, consent_file):
        llm.consent.update_config({"metered": False, "subscription": True}, scope="task-kit", path=consent_file)
        run = FakeRun(llm, {"sp": [("ok", GOOD)], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("sp", "luna"), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, run=run, classify=classifier)
        assert run.dispatched == ["luna"] and asked.answerer.entry == "luna"
        metered_only = AnswersConfig(models=("sp",), effort="medium", sources=())
        with pytest.raises(NoAnswer) as caught:
            ask(make_question(), BUNDLE, metered_only, run=run, classify=classifier)
        assert run.dispatched == ["luna"]
        # the failure names the exact command that lifts the block
        assert "llm-kit consent set --scope task-kit --metered on" in caught.value.detail

    def test_no_consent_file_is_the_default_policy_with_a_hint(self, llm, consent_file):
        assert not consent_file.exists()
        allowed = resolve_allow(None)
        assert allowed.classes == {"local", "subscription"} and allowed.source == "consent"
        assert "llm-kit consent set --scope task-kit --metered on" in allowed.note
        assert not consent_file.exists()  # reading creates nothing

    def test_the_scope_overrides_the_global_policy(self, llm, consent_file):
        llm.consent.update_config({"metered": True}, path=consent_file)
        assert resolve_allow(None).classes == {"local", "subscription", "metered"}
        llm.consent.update_config({"metered": False}, scope="task-kit", path=consent_file)
        assert resolve_allow(None).classes == {"local", "subscription"}
        # A scoped value takes precedence over the global value in either direction.
        llm.consent.update_config({"metered": False}, path=consent_file)
        llm.consent.update_config({"metered": True}, scope="task-kit", path=consent_file)
        assert resolve_allow(None).classes == {"local", "subscription", "metered"}

    def test_a_disabled_local_class_is_respected_in_every_phase(self, llm, consent_file):
        llm.consent.update_config({"local": False}, scope="task-kit", path=consent_file)
        allowed = resolve_allow(None)
        assert allowed.classes == {"subscription"}
        run = FakeRun(llm, {"qwen": [("ok", GOOD)], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("qwen", "luna"), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, run=run, classify=classifier)
        assert run.dispatched == ["luna"] and asked.answerer.tier == "subscription"
        assert [call["allow"] for call in run.calls] == [{"subscription"}]  # no local-only phase 1
        local_only = AnswersConfig(models=("qwen",), effort="medium", sources=())
        with pytest.raises(NoAnswer) as caught:
            ask(make_question(), BUNDLE, local_only, run=run, classify=classifier)
        assert caught.value.reason == "no-usable-entry" and run.dispatched == ["luna"]
        assert "llm-kit consent set --scope task-kit --local on" in caught.value.detail

    def test_a_malformed_consent_file_fails_loudly_naming_the_file(self, llm, consent_file):
        consent_file.write_text("{not json", encoding="utf-8")
        with pytest.raises(answer_chain.ConsentConfigInvalid) as caught:
            resolve_allow(None)
        assert str(consent_file) in str(caught.value)
        run = FakeRun(llm, {"luna": [("ok", GOOD)]})
        with pytest.raises(answer_chain.ConsentConfigInvalid):
            ask(make_question(), BUNDLE, CONFIG, run=run)
        assert run.dispatched == []

    def test_an_explicit_allow_overrides_consent(self, llm, consent_file):
        llm.consent.update_config({"subscription": False, "metered": True}, path=consent_file)
        # the layer allows metered; the host's explicit set does not
        run = FakeRun(llm, {"sp": [("ok", GOOD)]})
        config = AnswersConfig(models=("sp",), effort="medium", sources=())
        with pytest.raises(NoAnswer):
            ask(make_question(), BUNDLE, config, allow=["local", "subscription"], run=run)
        assert run.dispatched == []
        # the layer allows nothing beyond local; the host's explicit set allows subscription
        llm.consent.update_config({"subscription": False, "metered": False}, path=consent_file)
        run = FakeRun(llm, {"luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("luna",), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, allow=["subscription"], run=run, classify=classifier)
        assert asked.answerer.entry == "luna"

    def test_an_explicit_allow_does_not_read_consent(self, llm, consent_file):
        consent_file.write_text("{not json", encoding="utf-8")  # reading it would raise
        assert resolve_allow(["subscription"]).classes == {"subscription"}

    def test_an_explicit_allow_is_exactly_the_named_classes(self, llm):
        assert resolve_allow([]).classes == set()
        assert resolve_allow(["metered"]).classes == {"metered"}
        run = FakeRun(llm, {"qwen": [("ok", GOOD)]})
        config = AnswersConfig(models=("qwen",), effort="medium", sources=())
        with pytest.raises(NoAnswer) as caught:
            ask(make_question(), BUNDLE, config, allow=["subscription"], run=run)
        assert caught.value.reason == "no-usable-entry" and run.dispatched == []

    def test_unknown_and_retired_classes_fail_loudly(self, llm):
        with pytest.raises(ValueError, match="unknown cost class"):
            resolve_allow(["bogus"])
        with pytest.raises(ValueError, match="not the string"):
            resolve_allow("subscription")
        assert parse_allow("subscription, metered") == ("subscription", "metered")
        with pytest.raises(ValueError):
            parse_allow("subscription,gold")
        for old, new in (("free", "local"), ("usage", "subscription"), ("spend", "metered")):
            with pytest.raises(ValueError, match=f"{old!r} is now {new!r}"):
                parse_allow(old)
            with pytest.raises(ValueError, match=f"{old!r} is now {new!r}"):
                resolve_allow([old])
        given = Allowed(frozenset({"local"}), "explicit")
        assert resolve_allow(given) is given

    def test_the_default_classifier_names_the_class_of_a_paid_answer(self, llm, monkeypatch):
        entry = SimpleNamespace(kind="harness", harness="codex")
        api = answer_chain.probe_llm_kit()
        probed = []
        fake = SimpleNamespace(**{**api.__dict__})
        object.__setattr__(fake, "discover_model_entries", lambda project_root=None: {"luna": entry})
        object.__setattr__(fake, "probe_harness_auth", lambda names, cwd: probed.append(list(names)) or {"codex": "auth"})
        seen = {}

        def classify(e, *, entries, harness_auth):
            seen.update(entry=e, auth=dict(harness_auth))
            return SimpleNamespace(cost_class="subscription")

        object.__setattr__(fake, "classify", classify)
        assert answer_chain._default_classifier(fake, None)("luna") == "subscription"
        assert probed == [["codex"]] and seen["entry"] is entry and seen["auth"] == {"codex": "auth"}


class TestRequest:
    def test_the_configured_effort_reaches_luna(self, llm):
        run = FakeRun(llm, {"luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("luna",), effort="medium", sources=())
        ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert run.efforts == [("luna", "medium")]
        assert run.calls[0]["requirements"]["params"] == ["effort"]
        assert set(run.calls[0]["requirements"]["guarantees"]) == {"filesystem-write", "shell-exec", "subagent-spawn"}

    def test_the_question_overrides_effort_and_models(self, llm):
        run = FakeRun(llm, {"haiku": [("ok", GOOD)]})
        question = make_question(models=("haiku",), effort="high")
        asked = ask(question, BUNDLE, CONFIG, allow=ALL, run=run, classify=classifier)
        assert run.calls[0]["names"] == ["haiku"] and run.efforts == [("haiku", "high")]
        assert asked.answerer.effort == "high"

    def test_the_prompt_and_inputs_are_the_request(self, llm):
        seen = []

        def run(names, request, **kwargs):
            seen.append(request)
            return llm.declaration.RunResult(
                llm.declaration.RUN_COMPLETED, "qwen", SimpleNamespace(text=GOOD),
                (llm.declaration.Attempt("qwen", 1, None, outcome="completed"),),
            )

        ask(make_question(prompt="SYSTEM"), BUNDLE, CONFIG, allow=["local"], run=run)
        assert seen[0].system == "SYSTEM" and seen[0].prompt == BUNDLE.prompt_text()
        assert seen[0].options.client_id == "task-kit:answers" and seen[0].options.timeout_s == 180.0

    def test_a_deadline_bounds_the_call_and_stops_the_chain(self, llm):
        run = FakeRun(llm, {"qwen": [("ok", GOOD)]})
        ask(make_question(), BUNDLE, CONFIG, allow=["local"], run=run, deadline=130.0, clock=lambda: 100.0)
        assert run.calls[0]["options"].timeout_s == 30.0
        with pytest.raises(NoAnswer) as caught:
            ask(make_question(), BUNDLE, CONFIG, allow=["local"], run=run, deadline=100.0, clock=lambda: 100.0)
        assert caught.value.reason == "deadline" and len(run.calls) == 1

    def test_a_script_only_question_cannot_be_asked(self, llm):
        with pytest.raises(ValueError, match="no prompt"):
            ask(make_question(prompt=None), BUNDLE, CONFIG, allow=["local"], run=FakeRun(llm, {}))


class TestValidation:
    def test_a_rejected_answer_re_selects_with_the_rejected_entry_excluded(self, llm):
        run = FakeRun(llm, {"qwen": [("ok", "not json")], "luna": [("ok", GOOD)]})
        config = AnswersConfig(models=("qwen", "luna"), effort="medium", sources=())
        asked = ask(make_question(), BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert run.dispatched == ["qwen", "luna"]
        assert asked.answerer.attempts == (("qwen", "rejected: the text is not a JSON object"), ("luna", "completed"))

    def test_an_ungrounded_default_is_rejected(self, llm):
        question = make_question(DECISIONS_SCHEMA, grounding=("decisions[].evidence", "decisions[].default"))
        invented = json.dumps({"decisions": [{"item": "d", "evidence": "Use the blue deploy lane.", "default": "ship on Monday"}]})
        grounded = json.dumps({"decisions": [{"item": "d", "evidence": "Use the blue deploy lane.", "default": "ship on Friday"}]})
        run = FakeRun(llm, {"qwen": [("ok", invented)], "luna": [("ok", grounded)]})
        config = AnswersConfig(models=("qwen", "luna"), effort="medium", sources=())
        asked = ask(question, BUNDLE, config, allow=ALL, run=run, classify=classifier)
        assert asked.answerer.entry == "luna"
        assert asked.answerer.attempts[0][1].startswith("rejected: decisions[].default: not quoted from the inputs")
        only = AnswersConfig(models=("qwen",), effort="medium", sources=())
        run = FakeRun(llm, {"qwen": [("ok", invented)]})
        with pytest.raises(NoAnswer) as caught:
            ask(question, BUNDLE, only, allow=["local"], run=run)
        assert caught.value.reason == "all-attempts-failed"

    def test_grounding_ignores_line_breaks_and_an_absent_optional_field(self):
        question = make_question(DECISIONS_SCHEMA, grounding=("decisions[].evidence", "decisions[].default"))
        value = {"decisions": [{"item": "d", "evidence": "deploy lane. Default:"}]}
        assert check_answer(question, BUNDLE, value) == value

    def test_grounding_survives_typographic_punctuation_in_the_inputs(self):
        bundle = InputBundle("t", (("plan_md", "It\u2019s a \u201cquoted\u201d line"),), ())
        question = make_question(DECISIONS_SCHEMA, grounding=("decisions[].evidence",))
        value = {"decisions": [{"item": "d", "evidence": "It\u2019s a \u201cquoted\u201d line"}]}
        assert check_answer(question, bundle, value)["decisions"][0]["evidence"] == "It's a \"quoted\" line"

    def test_typographic_punctuation_becomes_ascii(self):
        value = {"headline": "a \u2014 b \u2013 c \u2026 d \u2192 e \u2018f\u2019 \u201cg\u201d", "next": "x"}
        assert check_answer(make_question(), BUNDLE, value)["headline"] == "a -- b -- c ... d -> e 'f' \"g\""

    @pytest.mark.parametrize("value,fragment", [
        ({"headline": "caf\u00e9", "next": "x"}, "non-ASCII"),
        ({"headline": "two\nlines", "next": "x"}, "more than one line"),
        ({"headline": "   ", "next": "x"}, "empty"),
        ({"headline": "h"}, "missing required 'next'"),
        ({"headline": "h", "next": "x", "extra": "y"}, "unexpected key 'extra'"),
        ({"headline": "h" * 101, "next": "x"}, "longer than 100"),
        ({"headline": 3, "next": "x"}, "expected a string"),
        ([1], "not a JSON object"),
    ])
    def test_rejections(self, value, fragment):
        with pytest.raises(AnswerRejected, match=fragment):
            check_answer(make_question(), BUNDLE, value)

    def test_conversion_happens_before_the_length_check(self):
        with pytest.raises(AnswerRejected, match="longer than 60"):
            check_answer(make_question(), BUNDLE, {"headline": "h", "next": "\u2014" * 31})

    def test_a_code_fence_is_tolerated_and_prose_is_not(self):
        assert answer_chain.parse_answer("```json\n{\"a\": 1}\n```") == {"a": 1}
        assert answer_chain.parse_answer("  {\"a\": 1}  ") == {"a": 1}
        with pytest.raises(AnswerRejected):
            answer_chain.parse_answer("Here you go: {\"a\": 1}")
        with pytest.raises(AnswerRejected):
            answer_chain.parse_answer("[1]")


def _write_package(root: Path, files: dict[str, str]) -> None:
    """Write a package tree under ``root``: ``files`` maps a path relative to ``root`` to its source."""
    for relative, source in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")


def _fake_llm_kit_files(*, harness_auth_source: str = "def probe_harness_auth(names, cwd):\n    return {}\n") -> dict[str, str]:
    """A minimal ``llm_kit`` tree holding every module the probe imports. Its ``run`` takes no ``allow``."""
    package = "llm_kit"
    return {
        f"{package}/__init__.py": "",
        f"{package}/dispatch/__init__.py": "",
        f"{package}/dispatch/declaration.py": (
            "RUN_COMPLETED = 'completed'\nclass RunRequest: pass\nclass NoUsableRoutingTarget(Exception): pass\n"
            "def run(names, request): return None\n"
        ),
        f"{package}/completion/__init__.py": "",
        f"{package}/completion/types.py": "class BackendOptions: pass\n",
        f"{package}/registry/__init__.py": "",
        f"{package}/registry/consent.py": (
            "class ConsentConfigError(ValueError): pass\nFROM_DEFAULT = 'default'\ndef policy(scope=None): return None\n"
        ),
        f"{package}/registry/cost.py": "def classify(*a, **k): return None\n",
        f"{package}/registry/models.py": "def discover_model_entries(*a, **k): return {}\n",
        f"{package}/registry/model_endpoints.py": "HARNESS_KIND = 'harness'\n",
        f"{package}/adapters/__init__.py": "",
        f"{package}/adapters/harness_auth.py": harness_auth_source,
    }


class TestLlmKitProbe:
    """The pin in task-kit's pyproject guarantees the symbols, so the probe tells only absent from present.

    Red: restore a signature or version probe in ``probe_llm_kit`` and the library without ``allow`` is refused; make
    it swallow a non-``llm_kit`` ``ModuleNotFoundError`` and the broken-dependency test passes it off as absent.
    """

    def test_absent_library(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "llm_kit", None)
        with pytest.raises(LlmKitAbsent) as caught:
            ask(make_question(), BUNDLE, CONFIG, allow=["local"], run=lambda *a, **k: None)
        assert "not importable" in str(caught.value)
        assert "bootstrap run" in str(caught.value)
        assert "claude plugin" not in str(caught.value)
        assert caught.value.state == "absent"

    def test_the_probe_reads_no_version_or_signature(self, monkeypatch, tmp_path):
        _write_package(tmp_path, _fake_llm_kit_files())
        monkeypatch.syspath_prepend(str(tmp_path))
        api = answer_chain.probe_llm_kit()
        assert api.RUN_COMPLETED == "completed"
        assert "allow" not in inspect.signature(api.run).parameters

    def test_a_missing_dependency_inside_the_library_is_not_called_absent(self, monkeypatch, tmp_path):
        _write_package(tmp_path, _fake_llm_kit_files(harness_auth_source="import a_dependency_nobody_installed_xyz\n"))
        monkeypatch.syspath_prepend(str(tmp_path))
        with pytest.raises(ModuleNotFoundError) as caught:
            answer_chain.probe_llm_kit()
        assert caught.value.name == "a_dependency_nobody_installed_xyz"
        assert not isinstance(caught.value, LlmKitAbsent)

    def test_the_probe_accepts_the_real_library(self, llm):
        api = answer_chain.probe_llm_kit()
        assert api.run is llm.declaration.run
