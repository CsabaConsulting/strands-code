"""Native setup branch: availability order, pinned Jev list, closed aborts (MODEL-04).

Hermetic: TYPESAFE_API_KEY is deleted by default (the dev shell
exports it — every test pins key presence explicitly), the daemon
probe is stubbed (no network), and both catalog fetches serve
minimal fixtures. Mirrors the TestRouteSetup stub conventions.
"""

from __future__ import annotations

import sys

import pytest
import yaml

import strands_code_cli.routing.core as routing_mod
import strands_code_cli.routing.strategy as routing_strategy_mod
import strands_code_cli.routing.validate as routing_validate_mod
from strands_code_cli.dispatch.core import dispatch
from strands_code_cli.dispatch.route_setup import _SETUP_DONE
from strands_code_cli.routing.strategy import (
    NATIVE_JEV_ALIAS,
    NATIVE_JEV_PIN,
    load_strategy,
)
from strands_code_cli.routing.transports import EngineResult
from strands_code_cli.session.session_index import SessionIndex


@pytest.fixture(autouse=True)
def _hermetic_native_env(monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr(
        routing_validate_mod, "local_engine_ready", lambda base, tag: True
    )


def _setup_paths(monkeypatch, tmp_path):
    """Point both strategy defaults at tmp files; return (repo, global)."""
    repo = tmp_path / "repo" / ".agent" / "routing.yaml"
    glob = tmp_path / "home" / "routing.yaml"
    monkeypatch.setattr(
        routing_strategy_mod, "default_repo_strategy_path", lambda: repo
    )
    monkeypatch.setattr(
        routing_strategy_mod, "default_global_strategy_path", lambda: glob
    )
    return (repo, glob)


def _scripted_radio(monkeypatch, picks):
    """Serve scripted radio picks; return the (title, options) call log."""
    import strands_code_cli.ui.choice as choice_mod

    calls: list = []
    queue = list(picks)

    def _fake(title, options, default=0):
        calls.append((title, list(options)))
        return queue.pop(0)

    monkeypatch.setattr(choice_mod, "radio_choice", _fake)
    return calls


def _scripted_input(monkeypatch, lines):
    """Serve scripted input() lines in order."""
    queue = list(lines)
    monkeypatch.setattr("builtins.input", lambda *args: queue.pop(0))


_SETUP_CHAT = [
    {
        "id": "good/cheap",
        "context_length": 64000,
        "pricing": {"prompt": "0.00000004", "completion": "0"},
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
    },
]
"""Minimal chat catalog: one priced chat-shaped row."""

_SETUP_DECISIONS = [
    {
        "id": "decide/cheap",
        "context_length": 64000,
        "pricing": {"prompt": "0.00000004", "completion": "0"},
        "architecture": {"output_modalities": ["decisions"]},
    },
]
"""Minimal decisions catalog: one priced decisions-shaped row."""


def _setup_catalog(monkeypatch):
    """Serve the minimal catalogs for both setup fetches."""
    import strands_code_cli.cost.live_pricing as live_pricing_mod

    monkeypatch.setattr(
        live_pricing_mod,
        "fetch_openrouter_models",
        lambda: [dict(entry) for entry in _SETUP_CHAT],
    )
    monkeypatch.setattr(
        live_pricing_mod,
        "fetch_openrouter_decision_models",
        lambda: [dict(entry) for entry in _SETUP_DECISIONS],
    )


def _run_setup(tmp_path):
    return dispatch(
        "/route setup", session_id="s", index=SessionIndex(tmp_path / "index")
    )


class TestSetupOrderProposal:
    def test_key_present_proposal_starts_with_native(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            ["repo", "good/cheap", "decide/cheap", NATIVE_JEV_PIN],
        )
        _scripted_input(monkeypatch, ["", "", "", "deep work goes big", ""])
        action, message = _run_setup(tmp_path)
        self._assert_native_proposal_saved(
            repo_path, global_path, action, message, capsys.readouterr().out
        )

    @staticmethod
    def _assert_native_proposal_saved(
        repo_path, global_path, action: str, message: str, out: str
    ) -> None:
        assert action == "reply" and "saved" in message
        assert repo_path.exists() and not global_path.exists()
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["order"] == ["native", "openrouter", "local"]
        assert data["engine"]["native_model"] == NATIVE_JEV_PIN
        assert data["engine"]["skip_notes"] is True
        assert "engine order native, openrouter, local" in message
        assert f"native {NATIVE_JEV_PIN}" in message
        assert "Proposed engine order: native, openrouter, local" in out
        assert "local link will skip" not in out

    def test_key_absent_proposes_openrouter_local_while_offering_all_five(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        calls = _scripted_radio(
            monkeypatch,
            [
                "repo",
                "local",  # builder first
                "openrouter",  # builder fallback
                _SETUP_DONE,
                "good/cheap",
                "decide/cheap",
            ],
        )
        _scripted_input(monkeypatch, ["no", "", "", "d", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        offered = {value for _, opts in calls for value, _ in opts}
        assert {"native", "decisions_api", "openrouter", "local", "llm"} <= offered
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["order"] == ["local", "openrouter"]
        assert "native_model" not in data["engine"]
        assert "engine order local, openrouter" in message
        out = capsys.readouterr().out
        assert "Proposed engine order: openrouter, local" in out

    def test_decisions_api_and_llm_setup_auto_enables_routing_state(
        self, tmp_path, monkeypatch
    ):
        from strands_code_cli.routing.strategy import RoutingState
        from strands_code_cli.routing.transports import DECISIONS_API_DEFAULT_MODEL

        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setenv("JEV_API_KEY", "test-jev-key")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            [
                "repo",
                "decisions_api",
                "llm",
                _SETUP_DONE,
                "good/cheap",
                _SETUP_DONE,
            ],
        )
        _scripted_input(
            monkeypatch,
            [
                "no",  # custom order
                "",  # decisions_api_model default
                "openai/gpt-4o-mini",  # llm_model
                "",  # skip_notes yes
                "cheap asks",
                "",
            ],
        )
        state = RoutingState(initial="off")
        action, message = dispatch(
            "/route setup",
            session_id="s",
            index=SessionIndex(tmp_path / "index"),
            routing=state,
        )
        assert action == "reply"
        assert state.is_on() is True
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["order"] == ["decisions_api", "llm"]
        assert data["engine"]["decisions_api_model"] == DECISIONS_API_DEFAULT_MODEL
        assert data["engine"]["llm_model"] == "openai/gpt-4o-mini"
        assert "decisions_api" in message and "llm openai/gpt-4o-mini" in message

    def test_daemon_unready_prints_skip_note(self, tmp_path, monkeypatch, capsys):
        _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: False
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", "good/cheap", "decide/cheap"])
        _scripted_input(monkeypatch, ["", "", "", "d", ""])
        action, _ = _run_setup(tmp_path)
        assert action == "reply"
        assert "local link will skip" in capsys.readouterr().out

    def test_proposal_unrecognized_twice_aborts(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo"])
        _scripted_input(monkeypatch, ["maybe", "huh"])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()


class TestSetupOrderBuilder:
    def test_tty_builder_writes_custom_order_without_openrouter(
        self, tmp_path, monkeypatch
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            [
                "repo",
                "native",  # builder primary
                "local",  # builder fallback (openrouter skipped)
                _SETUP_DONE,
                "good/cheap",  # lone candidate: no done round
                NATIVE_JEV_PIN,  # native pick (no decider: openrouter unlisted)
            ],
        )
        _scripted_input(monkeypatch, ["no", "", "", "d", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["order"] == ["native", "local"]
        assert "decision_model" not in data["engine"]
        assert data["engine"]["local_model"] == "nimble"
        assert data["engine"]["native_model"] == NATIVE_JEV_PIN
        assert "engine order native, local" in message

    def test_off_tty_typed_order_reprompts_once_then_writes(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(
            monkeypatch,
            [
                "2",  # scope: repo
                "no",  # decline the proposal
                "bogus, local",  # attempt 1: one unknown engine
                "local, openrouter",  # attempt 2: valid order written
                "good/cheap",  # candidates
                "decide/cheap",  # decider
                "",  # local tag takes nimble
                "",  # skip notes stay on
                "cheap first",
                "",
            ],
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["order"] == ["local", "openrouter"]
        assert "bogus" in capsys.readouterr().out

    def test_off_tty_typed_order_second_unknown_aborts(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(
            monkeypatch,
            ["2", "no", "bogus", "also-bogus"],
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()

    def test_tty_builder_esc_aborts(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", None])  # ESC at primary
        _scripted_input(monkeypatch, ["no"])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()


class TestSetupNativePick:
    def _run_with_native_pick(self, tmp_path, monkeypatch, pick):
        _setup_catalog(monkeypatch)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        calls = _scripted_radio(
            monkeypatch, ["repo", "good/cheap", "decide/cheap", pick]
        )
        _scripted_input(monkeypatch, ["", "", "", "d", ""])
        return _run_setup(tmp_path), calls

    def test_native_offer_is_exactly_pin_and_alias(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        (action, _), calls = self._run_with_native_pick(
            tmp_path, monkeypatch, NATIVE_JEV_PIN
        )
        assert action == "reply"
        native_calls = [opts for title, opts in calls if "Jev" in title]
        assert len(native_calls) == 1
        assert [value for value, _ in native_calls[0]] == [
            NATIVE_JEV_PIN,
            NATIVE_JEV_ALIAS,
        ]
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["native_model"] == NATIVE_JEV_PIN

    def test_alias_choice_prints_drift_warning(self, tmp_path, monkeypatch, capsys):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        (action, _), _ = self._run_with_native_pick(
            tmp_path, monkeypatch, NATIVE_JEV_ALIAS
        )
        assert action == "reply"
        out = capsys.readouterr().out
        assert "moving alias" in out
        assert "snapshot" in out
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["native_model"] == NATIVE_JEV_ALIAS

    def test_pin_choice_prints_no_warning(self, tmp_path, monkeypatch, capsys):
        _setup_paths(monkeypatch, tmp_path)
        (action, _), _ = self._run_with_native_pick(
            tmp_path, monkeypatch, NATIVE_JEV_PIN
        )
        assert action == "reply"
        assert "moving alias" not in capsys.readouterr().out


class TestSetupAbortAndRoundTrip:
    def test_abort_at_native_pick_writes_nothing(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", "good/cheap", "decide/cheap", None])
        _scripted_input(monkeypatch, ["", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()

    def test_abort_at_skip_notes_writes_nothing(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", "good/cheap", "decide/cheap"])
        _scripted_input(monkeypatch, ["", "", "maybe", "huh"])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()

    def test_payload_round_trips_through_loader(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            ["repo", "good/cheap", "decide/cheap", NATIVE_JEV_PIN],
        )
        _scripted_input(monkeypatch, ["", "", "no", "d", ""])
        action, _ = _run_setup(tmp_path)
        assert action == "reply"
        strategy = load_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=repo_path
        )
        assert strategy is not None
        assert strategy.engine.order == ["native", "openrouter", "local"]
        assert strategy.engine.native_model == NATIVE_JEV_PIN
        assert strategy.engine.skip_notes is False
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["skip_notes"] is False


def _run_validate(tmp_path):
    return dispatch(
        "/route validate", session_id="s", index=SessionIndex(tmp_path / "index")
    )


def _write_strategy_file(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


_NATIVE_FILE = (
    "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
    "directives: d\n"
    f"engine: {{order: [native], native_model: {NATIVE_JEV_PIN}}}\n"
)
"""Valid native-listed strategy for the live-ping tests."""


def _stub_ping(monkeypatch, result):
    """Serve one canned ping result; return the call-kwarg log."""
    calls: list = []

    def _fake(**kwargs):
        calls.append(kwargs)
        return result

    monkeypatch.setattr(routing_mod, "decide_via_typesafe", _fake)
    return calls


class TestValidatePing:
    def test_ping_ok_names_serving_snapshot(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(repo_path, _NATIVE_FILE)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        calls = _stub_ping(
            monkeypatch,
            EngineResult(answers={"ping": {"choice": "a"}}, model="jev-1.13.0"),
        )
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy VALID")
        assert "native: engine ok (snapshot jev-1.13.0)" in message
        assert len(calls) == 1
        assert calls[0]["native_model"] == NATIVE_JEV_PIN
        assert list(calls[0]["questions"]) == ["ping"]
        assert calls[0]["questions"]["ping"]["type"] == "choice"

    @pytest.mark.parametrize("code", ["HTTP 401", "HTTP 403"])
    def test_ping_rejected_key_fails_with_key_fix(self, tmp_path, monkeypatch, code):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(repo_path, _NATIVE_FILE)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        _stub_ping(monkeypatch, EngineResult(answers=None, error=code))
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy INVALID")
        assert "native: INVALID — TypeSafe key rejected" in message
        assert "fix: set TYPESAFE_API_KEY" in message

    def test_ping_unknown_model_fails_with_model_fix(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(repo_path, _NATIVE_FILE)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        _stub_ping(monkeypatch, EngineResult(answers=None, error="HTTP 400"))
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy INVALID")
        assert "native: INVALID — unknown native model" in message
        assert f"fix: set engine.native_model to {NATIVE_JEV_PIN}" in message

    @pytest.mark.parametrize("error", ["timeout", "refused", "unreachable"])
    def test_ping_transport_failure_warns_leaving_valid(
        self, tmp_path, monkeypatch, error
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(repo_path, _NATIVE_FILE)
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        _stub_ping(monkeypatch, EngineResult(answers=None, error=error))
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy VALID")
        assert f"native ping inconclusive ({error})" in message

    def test_key_absent_skips_ping_without_calling(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(repo_path, _NATIVE_FILE)
        calls = _stub_ping(monkeypatch, EngineResult(answers={"ping": {}}, model="x"))
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy VALID")
        assert "native ping skipped" in message
        assert calls == []

    def test_no_ping_when_native_unlisted(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(
            repo_path,
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [local], local_model: nimble}\n",
        )
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        calls = _stub_ping(monkeypatch, EngineResult(answers={"ping": {}}, model="x"))
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy VALID")
        assert "native:" not in message
        assert calls == []

    def test_no_ping_when_file_invalid(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _write_strategy_file(
            repo_path,
            "candidates: []\n"
            "directives: d\n"
            f"engine: {{order: [native], native_model: {NATIVE_JEV_PIN}}}\n",
        )
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        calls = _stub_ping(monkeypatch, EngineResult(answers={"ping": {}}, model="x"))
        action, message = _run_validate(tmp_path)
        assert action == "reply"
        assert message.startswith("Routing strategy INVALID")
        assert "native: engine ok" not in message
        assert "native ping" not in message
        assert calls == []


class TestSetupCatalogSanitization:
    @pytest.mark.parametrize(
        "poisoned_id",
        [
            "bad\x1b[31mid",
            "bad\x1b]0;title\x07id",
            "bad\nid",
            "bad\x07id",
        ],
    )
    def test_catalog_and_decision_entries_reject_ansi_or_control_ids(self, poisoned_id):
        from strands_code_cli.dispatch.route_setup import (
            _setup_catalog_entries,
            _setup_decision_entries,
        )

        chat_rows = [
            {
                "id": poisoned_id,
                "pricing": {"prompt": "0.00000001", "completion": "0"},
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
            },
            {
                "id": "good/chat",
                "pricing": {"prompt": "0.00000002", "completion": "0"},
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
            },
        ]
        decision_rows = [
            {
                "id": poisoned_id,
                "context_length": 64000,
                "pricing": {"prompt": "0.00000001", "completion": "0"},
                "architecture": {"output_modalities": ["decisions"]},
            },
            {
                "id": "good/decide",
                "context_length": 64000,
                "pricing": {"prompt": "0.00000002", "completion": "0"},
                "architecture": {"output_modalities": ["decisions"]},
            },
        ]
        assert [e["id"] for e in _setup_catalog_entries(chat_rows)] == ["good/chat"]
        assert [e["id"] for e in _setup_decision_entries(decision_rows)] == [
            "good/decide"
        ]

    def test_typed_pickers_strip_ansi_from_labels(self, monkeypatch):
        import io

        from rich.console import Console

        import strands_code_cli.dispatch.route_setup as dispatch_mod

        buf = io.StringIO()
        monkeypatch.setattr(
            dispatch_mod,
            "console",
            Console(file=buf, width=400, highlight=False, no_color=True),
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(monkeypatch, ["bad/id\x1b[31m", "good/a"])
        picked = dispatch_mod._setup_pick_candidates_typed(
            [{"id": "good/a", "label": "good/a \x1b[31m($1/1M)\x1b[0m"}]
        )
        assert picked == ["good/a"]
        _scripted_input(monkeypatch, ["bad\x1b[31m", "decide/a"])
        decided = dispatch_mod._setup_pick_decision(
            [{"id": "decide/a", "label": "decide/a \x1b]0;x\x07($1/1M)"}],
            typed_only=False,
        )
        assert decided == "decide/a"
        out = buf.getvalue()
        assert "\x1b" not in out
        assert "good/a ($1/1M)" in out
        assert "decide/a ($1/1M)" in out

    def test_clean_catalog_model_id_rejects_spaces_commas_controls_and_bidi(self):
        from strands_code_cli.dispatch.route_setup import _clean_catalog_model_id

        for bad in (
            "openai/gpt-5 evil",
            "openai/gpt-5,evil",
            "openai/gpt-5\t",
            "openai/gpt-5\n",
            "openai/gpt-5\x0b",
            "openai/gpt-5\x85",
            "openai/gpt-5\u202eevil",
            "openai/gpt-5\x9b31m",
            "openai/gpt-5\x1b[>4;2m",
        ):
            assert _clean_catalog_model_id(bad) is None, f"expected None for {bad!r}"
        assert _clean_catalog_model_id("  good/chat:free  ") == "good/chat:free"

    def test_setup_manual_model_prompts_reject_unsafe_chars_with_reprompt(
        self, monkeypatch
    ):
        import strands_code_cli.dispatch.route_setup as dispatch_mod

        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        for bad in ("nimble bad", "id\x1b[31m", "id\x9b31m", "id\u202e"):
            _scripted_input(monkeypatch, [bad, "nimble"])
            assert dispatch_mod._setup_local_model() == "nimble"
            _scripted_input(monkeypatch, [bad, bad])
            assert dispatch_mod._setup_local_model() is None

            _scripted_input(monkeypatch, [bad, "decide/ok"])
            assert dispatch_mod._setup_pick_decision([], typed_only=True) == "decide/ok"
            _scripted_input(monkeypatch, [bad, bad])
            assert dispatch_mod._setup_pick_decision([], typed_only=True) is None

            _scripted_input(monkeypatch, [f"{bad}, ok/one", "ok/one, ok/two"])
            assert dispatch_mod._setup_typed_id_list("Candidates") == [
                "ok/one",
                "ok/two",
            ]
            _scripted_input(monkeypatch, [bad, bad])
            assert dispatch_mod._setup_typed_id_list("Candidates") is None

    def test_setup_prompt_interrupt_empty_and_meta_owner_resolution(
        self, monkeypatch, tmp_path
    ):
        import strands_code_cli.dispatch.route_setup as dispatch_mod
        from strands_code_cli.model.provider_config import ProviderConfig
        from strands_code_cli.session.session_index import SessionIndex

        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        monkeypatch.setattr(
            "builtins.input", lambda *a: (_ for _ in ()).throw(EOFError())
        )
        assert dispatch_mod._setup_prompt_model_id("Model: ") is None
        assert dispatch_mod._setup_typed_id_list("Candidates") is None

        _scripted_input(monkeypatch, [""])
        assert dispatch_mod._setup_typed_id_list("Candidates") is None
        _scripted_input(monkeypatch, [" , , "])
        assert dispatch_mod._setup_typed_id_list("Candidates") is None

        import strands_code_cli.model.model_switch as switch_mod
        import strands_code_cli.model.resolve as resolve_mod

        ProviderConfig(
            model="meta/muse-spark-1.3", base_url="https://meta.example/v1"
        ).save()
        seen: dict[str, object] = {}
        monkeypatch.setattr(switch_mod, "upstream_supports_meta", lambda: False)
        monkeypatch.setattr(
            resolve_mod,
            "build_meta_model",
            lambda target, **kw: seen.update({"target": target, **kw}) or object(),
        )
        action, payload = dispatch(
            "/model meta/muse-spark-1.3",
            session_id="s1",
            index=SessionIndex(tmp_path / "idx"),
            current_model="bedrock/amazon.nova-micro-v1:0",
        )
        assert (action, payload) == ("model", "meta/muse-spark-1.3")
        assert seen == {
            "target": "meta/muse-spark-1.3",
            "base_url": "https://meta.example/v1",
        }


class TestRouteSetupLevelsAndPrefixing:
    def test_default_levels_for_model_derives_reasoning_and_off(self):
        from strands_code_cli.routing.core import default_levels_for_model

        assert default_levels_for_model("anthropic/claude-sonnet-4-6") == [
            "low",
            "medium",
            "high",
        ]
        assert default_levels_for_model("openai/gpt-5.2") == ["low", "medium", "high"]
        assert default_levels_for_model(
            "litellm/openrouter/meta-llama/llama-3.3-70b-instruct"
        ) == ["off"]
        assert default_levels_for_model(
            "litellm/openrouter/anthropic/claude-sonnet-4.6"
        ) == ["off"]
        assert default_levels_for_model("openai/gpt-4o") == ["off"]

    def test_setup_openrouter_catalog_prefixes_and_validates_end_to_end(
        self, tmp_path, monkeypatch
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        import strands_code_cli.cost.live_pricing as live_pricing_mod

        rows = [
            {
                "id": "anthropic/claude-sonnet-4.6",
                "context_length": 200000,
                "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
            },
            {
                "id": "litellm/openrouter/qwen/qwen3-coder",
                "context_length": 128000,
                "pricing": {"prompt": "0.000001", "completion": "0.000002"},
                "architecture": {
                    "input_modalities": ["text"],
                    "output_modalities": ["text"],
                },
            },
        ]
        monkeypatch.setattr(
            live_pricing_mod, "fetch_openrouter_models", lambda: list(rows)
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            [
                "repo",
                "anthropic/claude-sonnet-4.6",
                "litellm/openrouter/qwen/qwen3-coder",
                "decide/cheap",
            ],
        )
        _scripted_input(monkeypatch, ["", "", "", "d", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply" and "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["candidates"] == [
            {
                "id": "litellm/openrouter/anthropic/claude-sonnet-4.6",
                "levels": ["off"],
            },
            {
                "id": "litellm/openrouter/qwen/qwen3-coder",
                "levels": ["off"],
            },
        ]
        v_action, v_message = _run_validate(tmp_path)
        assert v_action == "reply" and v_message.startswith("Routing strategy VALID")
        loaded = load_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=repo_path
        )
        assert loaded is not None and [c.id for c in loaded.candidates] == [
            "litellm/openrouter/anthropic/claude-sonnet-4.6",
            "litellm/openrouter/qwen/qwen3-coder",
        ]

    def test_setup_offline_manual_entry_keeps_prefix_and_emits_levels(
        self, tmp_path, monkeypatch
    ):
        import strands_code_cli.cost.live_pricing as live_pricing_mod

        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        monkeypatch.setattr(live_pricing_mod, "fetch_openrouter_models", lambda: None)
        monkeypatch.setattr(
            live_pricing_mod, "fetch_openrouter_decision_models", lambda: None
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo"])
        _scripted_input(
            monkeypatch,
            [
                "",
                "anthropic/claude-sonnet-4-6, openai/gpt-4o",
                "decide/cheap",
                "",
                "",
                "d",
                "",
            ],
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply" and "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["candidates"] == [
            {"id": "anthropic/claude-sonnet-4-6", "levels": ["low", "medium", "high"]},
            {"id": "openai/gpt-4o", "levels": ["off"]},
        ]
        v_action, v_message = _run_validate(tmp_path)
        assert v_action == "reply" and v_message.startswith("Routing strategy VALID")
