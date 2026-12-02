"""Strategy file load/merge tests (MODEL-03 tracer).

Covers the strategy-file aspect of routing: fail-soft load, per-entry
warn-and-skip, repo-wins precedence, symlink refusal.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

import pytest
import yaml

import strands_code_cli.routing.core as routing_mod
import strands_code_cli.routing.strategy as routing_strategy_mod
import strands_code_cli.routing.transports as routing_transports_mod
import strands_code_cli.routing.validate as routing_validate_mod
from strands_code_cli.dispatch.core import dispatch
from strands_code_cli.dispatch.route_setup import (
    _SETUP_DONE,
    _setup_decision_entries,
)
from strands_code_cli.routing.strategy import (
    RoutingCandidate,
    load_strategy,
    save_strategy,
)
from strands_code_cli.routing.validate import validate_strategy
from strands_code_cli.session.session_index import SessionIndex


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def _strategy_yaml(candidates="[{id: a/1}]", extra=""):
    return (
        f"candidates: {candidates}\n"
        "directives: trivial asks go cheap\n"
        "engine: {order: [openrouter], decision_model: cheap/decider}\n"
        f"{extra}"
    )


def _valid_strategy_yaml(
    candidates="[{id: anthropic/claude-haiku-4-5, levels: [low]}]", extra=""
):
    return _strategy_yaml(candidates=candidates, extra=extra)


class TestStrategyLoad:
    def test_missing_pair_yields_none(self, tmp_path):
        assert (
            load_strategy(
                global_path=tmp_path / "nope-global.yaml",
                repo_path=tmp_path / "nope-repo.yaml",
            )
            is None
        )

    def test_valid_global_loads(self, tmp_path):
        path = _write(tmp_path / "routing.yaml", _strategy_yaml())
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert [c.id for c in strategy.candidates] == ["a/1"]
        assert strategy.directives == "trivial asks go cheap"
        assert strategy.engine.decision_model == "cheap/decider"
        assert strategy.quiet is False
        assert strategy.source == path

    def test_corrupt_yaml_warns_and_yields_none(self, tmp_path):
        path = _write(tmp_path / "routing.yaml", "candidates: [unclosed\n")
        assert (
            load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml") is None
        )

    def test_non_mapping_yaml_yields_none(self, tmp_path):
        path = _write(tmp_path / "routing.yaml", "- just\n- a\n- list\n")
        assert (
            load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml") is None
        )

    def test_unknown_top_level_keys_warn_and_default(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(extra="mystery: 42\n"),
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert [c.id for c in strategy.candidates] == ["a/1"]

    def test_entry_with_unknown_keys_skips_only_that_entry(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(
                candidates=(
                    "\n"
                    "  - {id: good/1, levels: [low, high], tier: small,"
                    " benchmarks: {swe_verified: 70, pulled: '2026-10-01'}}\n"
                    "  - {id: bad/1, bogus: true}\n"
                    "  - {tier: missing-id}\n"
                )
            ),
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.candidates == [
            RoutingCandidate(
                id="good/1",
                tier="small",
                levels=["low", "high"],
                benchmarks={"swe_verified": 70, "pulled": "2026-10-01"},
            )
        ]

    def test_repo_content_wins_whole_file_over_global(self, tmp_path):
        home = _write(
            tmp_path / "global.yaml",
            _strategy_yaml(candidates="[{id: global/1}]", extra="quiet: true\n"),
        )
        repo = _write(
            tmp_path / "repo.yaml",
            _strategy_yaml(candidates="[{id: repo/1}]"),
        )
        strategy = load_strategy(global_path=home, repo_path=repo)
        assert strategy is not None
        assert [c.id for c in strategy.candidates] == ["repo/1"]
        assert strategy.quiet is False  # whole-file: no field merge with global
        assert strategy.source == repo

    def test_corrupt_repo_falls_back_to_global(self, tmp_path):
        home = _write(tmp_path / "global.yaml", _strategy_yaml())
        repo = _write(tmp_path / "repo.yaml", "candidates: [unclosed\n")
        strategy = load_strategy(global_path=home, repo_path=repo)
        assert strategy is not None
        assert [c.id for c in strategy.candidates] == ["a/1"]

    def test_symlinked_path_raises_value_error(self, tmp_path):
        target = _write(tmp_path / "real.yaml", _strategy_yaml())
        link = tmp_path / "link.yaml"
        link.symlink_to(target)
        with pytest.raises(ValueError, match="symlink"):
            load_strategy(global_path=link, repo_path=tmp_path / "absent.yaml")
        with pytest.raises(ValueError, match="symlink"):
            load_strategy(global_path=tmp_path / "absent.yaml", repo_path=link)

    def test_empty_candidates_means_routing_off_shape(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            "directives: nothing to choose\n",
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.candidates == []

    def test_knobs_default_when_absent(self, tmp_path):
        path = _write(tmp_path / "routing.yaml", _strategy_yaml())
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.tie_margin == routing_strategy_mod.DEFAULT_TIE_MARGIN
        assert (
            strategy.confidence_threshold
            == routing_strategy_mod.DEFAULT_CONFIDENCE_THRESHOLD
        )

    def test_knobs_load_explicit_values(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(extra="tie_margin: 0.1\nconfidence_threshold: 0.6\n"),
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.tie_margin == 0.1
        assert strategy.confidence_threshold == 0.6

    def test_knob_wrong_type_warns_and_defaults(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(extra="tie_margin: wide\nconfidence_threshold: true\n"),
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert strategy.tie_margin == routing_strategy_mod.DEFAULT_TIE_MARGIN
        # YAML bools are not numbers: true must not become 1.0.
        assert strategy.confidence_threshold == (
            routing_strategy_mod.DEFAULT_CONFIDENCE_THRESHOLD
        )
        assert "tie_margin" in caplog.text
        assert "confidence_threshold" in caplog.text

    def test_knob_out_of_range_warns_and_defaults(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(extra="tie_margin: 2.0\nconfidence_threshold: -1.0\n"),
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert strategy.tie_margin == routing_strategy_mod.DEFAULT_TIE_MARGIN
        assert strategy.confidence_threshold == (
            routing_strategy_mod.DEFAULT_CONFIDENCE_THRESHOLD
        )
        assert "outside 0..1" in caplog.text

    def test_criteria_loads_onto_candidate(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(candidates="[{id: a/1, criteria: 'Cheap small model'}]"),
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.candidates[0].criteria == "Cheap small model"
        bare = _write(tmp_path / "bare.yaml", _strategy_yaml())
        plain = load_strategy(global_path=bare, repo_path=tmp_path / "absent.yaml")
        assert plain is not None
        assert plain.candidates[0].criteria is None

    def test_criteria_wrong_type_skips_entry(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(candidates="[{id: a/1, criteria: [not, prose]}]"),
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.candidates == []

    def test_save_round_trips_new_keys(self, tmp_path):
        data = {
            "candidates": [{"id": "a/1", "criteria": "Cheap small model"}],
            "directives": "d",
            "tie_margin": 0.1,
            "confidence_threshold": 0.6,
            "engine": {"order": ["openrouter"], "decision_model": "c/d"},
        }
        path = save_strategy(data, "repo", repo_path=tmp_path / "r.yaml")
        strategy = load_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert strategy is not None
        assert strategy.tie_margin == 0.1
        assert strategy.confidence_threshold == 0.6
        assert strategy.candidates[0].criteria == "Cheap small model"

    def test_ordered_engines_load(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: [native, openrouter], native_model: jev-1.13.0,"
            " decision_model: cheap/decider, skip_notes: false}\n",
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.engine.order == ["native", "openrouter"]
        assert strategy.engine.native_model == "jev-1.13.0"
        assert strategy.engine.skip_notes is False

    def test_order_defaults_when_absent(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            "candidates: [{id: a/1}]\ndirectives: d\n"
            "engine: {decision_model: cheap/decider}\n",
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert strategy.engine.order == ["openrouter", "local"]
        assert strategy.engine.native_model is None
        assert strategy.engine.skip_notes is True

    def test_order_dedups_and_drops_unknown(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "routing.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: [native, bogus, native, openrouter]}\n",
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert strategy.engine.order == ["native", "openrouter"]
        assert "bogus" in caplog.text

    def test_order_wrong_type_warns_and_defaults(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "routing.yaml",
            "candidates: [{id: a/1}]\ndirectives: d\nengine: {order: native}\n",
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert strategy.engine.order == ["openrouter", "local"]
        assert "'order' (not a list)" in caplog.text

    def test_native_model_wrong_type_warns_and_defaults(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "routing.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: [native], native_model: 42}\n",
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert strategy.engine.native_model is None
        assert "'native_model' (not a string)" in caplog.text

    def test_skip_notes_wrong_type_warns_and_defaults_true(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "routing.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: [native], skip_notes: sometimes}\n",
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert strategy.engine.skip_notes is True
        assert "'skip_notes' (not true/false)" in caplog.text


_SETUP_CATALOG = [
    {
        "id": "good/cheap",
        "context_length": 32000,
        "pricing": {"prompt": "0.00000010", "completion": "0.00000020"},
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
        "supported_parameters": ["temperature", "response_format"],
    },
    {
        "id": "good/pricey",
        "context_length": 200000,
        "pricing": {"prompt": "0.00000300", "completion": "0.00001500"},
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
        "supported_parameters": ["temperature"],
    },
    {
        "id": "good/unpriced",
        "context_length": 64000,
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
        "supported_parameters": ["structured_outputs"],
    },
    {"id": "vendor/embed-large", "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "vendor/rerank-pro", "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "broken/entry", "pricing": {"prompt": "n/a"}},
    "not-a-dict",
    {"id": ""},
]
"""Fixture /models payload: priced, unpriced, non-chat, and malformed rows."""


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


_SETUP_DECISIONS = [
    {
        "id": "decide/cheap",
        "context_length": 64000,
        "pricing": {"prompt": "0.00000004", "completion": "0"},
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["decisions"],
        },
    },
    {
        "id": "decide/pricey",
        "context_length": 32000,
        "pricing": {"prompt": "0.00000020", "completion": "0"},
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["text", "decisions"],
        },
    },
    {
        "id": "decide/unpriced",
        "context_length": 128000,
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["decisions"],
        },
    },
    {
        "id": "~decide/alias",
        "context_length": 64000,
        "pricing": {"prompt": "0.00000001", "completion": "0"},
        "architecture": {"output_modalities": ["decisions"]},
    },
    {
        "id": "decide/zero-ctx",
        "context_length": 0,
        "pricing": {"prompt": "0.00000001", "completion": "0"},
        "architecture": {"output_modalities": ["decisions"]},
    },
    {
        "id": "chat/only",
        "context_length": 64000,
        "pricing": {"prompt": "0.00000001", "completion": "0"},
        "architecture": {"output_modalities": ["text"]},
    },
    {"id": "broken/decider", "pricing": {"prompt": "n/a"}},
    "not-a-dict",
    {"id": ""},
]
"""Fixture decisions catalog: valid, alias, zero-context, chat-only, malformed."""


def _setup_catalog(monkeypatch, payload=None, decisions=None):
    """Serve fixture catalogs (deep-ish copies) for both setup fetches."""
    import strands_code_cli.cost.live_pricing as live_pricing_mod

    rows = payload if payload is not None else _SETUP_CATALOG
    monkeypatch.setattr(
        live_pricing_mod,
        "fetch_openrouter_models",
        lambda: [dict(e) if isinstance(e, dict) else e for e in rows],
    )
    decision_rows = decisions if decisions is not None else _SETUP_DECISIONS
    monkeypatch.setattr(
        live_pricing_mod,
        "fetch_openrouter_decision_models",
        lambda: [dict(e) if isinstance(e, dict) else e for e in decision_rows],
    )


def _run_setup(tmp_path):
    return dispatch(
        "/route setup", session_id="s", index=SessionIndex(tmp_path / "index")
    )


def _assert_repo_setup_payload(action, message, data, repo_path, global_path):
    """Assert the full-run setup wrote the repo file with pick-order content."""
    assert action == "reply" and repo_path.exists() and not global_path.exists()
    assert [c["id"] for c in data["candidates"]] == [
        "litellm/openrouter/good/pricey",
        "litellm/openrouter/good/cheap",
    ]
    assert all(c["levels"] == ["off"] for c in data["candidates"])
    assert data["directives"] == "trivial asks go cheap\ndeep work goes big"
    assert data["engine"] == {
        "order": ["openrouter", "local"],
        "skip_notes": True,
        "decision_model": "decide/cheap",
        "local_model": "nimble",
    }
    for token in (
        "(repo)",
        "2 candidates",
        "engine order openrouter, local",
        "/route validate",
        "Manual /model always wins",
    ):
        assert token in message


def _assert_setup_catalog_hygiene(calls):
    """Assert price-ascending offers with non-chat/malformed rows hidden."""
    first_pick = [value for value, _ in calls[1][1]]
    assert first_pick == [
        "good/cheap",
        "good/pricey",
        "broken/entry",
        "good/unpriced",
        _SETUP_DONE,
    ]
    offered = [value for _, opts in calls for value, _ in opts]
    assert "vendor/embed-large" not in offered and "vendor/rerank-pro" not in offered
    decision_pick = [value for value, _ in calls[4][1]]
    assert decision_pick == ["decide/cheap", "decide/pricey", "decide/unpriced"]
    for hidden in ("~decide/alias", "decide/zero-ctx", "chat/only"):
        assert hidden not in decision_pick


class TestRouteSetup:
    def test_full_run_writes_repo_scope_in_pick_order(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        calls = _scripted_radio(
            monkeypatch,
            [
                "repo",  # scope
                "good/pricey",  # candidate 1 (not cheapest: pick order wins)
                "good/cheap",  # candidate 2
                _SETUP_DONE,  # done
                "decide/cheap",  # decision model (decisions catalog)
            ],
        )
        _scripted_input(
            monkeypatch,
            [
                "",  # accept the proposed order
                "",  # local tag takes nimble
                "",  # skip notes stay on
                "trivial asks go cheap",
                "deep work goes big",
                "",
            ],
        )
        action, message = _run_setup(tmp_path)
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        _assert_repo_setup_payload(action, message, data, repo_path, global_path)
        # Catalog hygiene: price-ascending offer, non-chat and malformed
        # rows never offered, unpriced chat-shaped rows offered last.
        _assert_setup_catalog_hygiene(calls)

    def test_global_scope_run_writes_global_path(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            ["global", "good/cheap", _SETUP_DONE, "decide/cheap"],
        )
        _scripted_input(
            monkeypatch,
            ["", "", "", "", "yes"],  # proposal, tag, skip, empty directives + confirm
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert global_path.exists() and not repo_path.exists()
        data = yaml.safe_load(global_path.read_text(encoding="utf-8"))
        assert [c["id"] for c in data["candidates"]] == [
            "litellm/openrouter/good/cheap"
        ]
        assert data["directives"] == ""
        assert data["engine"]["order"] == ["openrouter", "local"]
        assert "(global)" in message

    def test_esc_mid_flow_writes_nothing(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", None])  # ESC at the primary radio
        _scripted_input(monkeypatch, ["no"])  # decline the proposal first
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()

    def test_empty_input_aborts_off_tty(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(monkeypatch, [""])  # empty scope answer aborts
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()

    def test_done_with_zero_picks_reprompts(self, tmp_path, monkeypatch, capsys):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            [
                "repo",
                _SETUP_DONE,  # done with zero picks: re-prompted
                "good/cheap",
                _SETUP_DONE,
                "decide/cheap",
            ],
        )
        _scripted_input(monkeypatch, ["", "", "", "d", ""])
        action, _ = _run_setup(tmp_path)
        assert action == "reply"
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert [c["id"] for c in data["candidates"]] == [
            "litellm/openrouter/good/cheap"
        ]
        assert "at least one candidate" in capsys.readouterr().out

    def test_off_tty_comma_list_reprompts_once_then_writes_valid_subset(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(
            monkeypatch,
            [
                "2",  # scope: repo
                "",  # accept the proposed order
                "good/cheap, bogus/model",  # attempt 1: one unknown id
                "good/cheap, good/pricey",  # attempt 2: valid subset written
                "decide/cheap",  # decision model (decisions catalog)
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
        assert [c["id"] for c in data["candidates"]] == [
            "litellm/openrouter/good/cheap",
            "litellm/openrouter/good/pricey",
        ]
        assert "bogus/model" in capsys.readouterr().out

    def test_catalog_fetch_failure_offers_typed_id_path(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        import strands_code_cli.cost.live_pricing as live_pricing_mod

        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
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
                "custom/alpha, custom/beta",
                "custom/decider",
                "",
                "",
                "hands on",
                "",
            ],
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert [c["id"] for c in data["candidates"]] == [
            "custom/alpha",
            "custom/beta",
        ]
        assert data["engine"]["decision_model"] == "custom/decider"
        assert "manually" in capsys.readouterr().out

    def test_local_engine_run_captures_local_model(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            ["repo", "good/cheap", _SETUP_DONE, "decide/pricey"],
        )
        _scripted_input(monkeypatch, ["", "tev1:0.8b", "", "side note", ""])
        action, _ = _run_setup(tmp_path)
        assert action == "reply"
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"] == {
            "order": ["openrouter", "local"],
            "skip_notes": True,
            "decision_model": "decide/pricey",
            "local_model": "tev1:0.8b",
        }

    def test_decision_entries_drop_alias_zero_context_and_chat_only(self):
        entries = _setup_decision_entries(_SETUP_DECISIONS)
        assert [entry["id"] for entry in entries] == [
            "decide/cheap",
            "decide/pricey",
            "decide/unpriced",
        ]
        assert entries[0]["label"].endswith("(price n/a)") is False
        assert "per 1M" in entries[0]["label"]
        assert entries[2]["label"].endswith("(price n/a)")
        assert _setup_decision_entries(None) == []
        assert _setup_decision_entries({"id": "x"}) == []
        assert _setup_decision_entries("nope") == []

    def test_unreachable_decisions_catalog_falls_back_to_typed_id(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        import strands_code_cli.cost.live_pricing as live_pricing_mod

        # Chat catalog fine, decisions catalog down: candidates pick
        # from the radio, the decider falls back to a typed id with
        # no default assumed.
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(
            live_pricing_mod, "fetch_openrouter_decision_models", lambda: None
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", "good/cheap", _SETUP_DONE])
        _scripted_input(monkeypatch, ["", "custom/decider", "", "", "hands on", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert [c["id"] for c in data["candidates"]] == [
            "litellm/openrouter/good/cheap"
        ]
        assert data["engine"]["decision_model"] == "custom/decider"
        assert "Decisions catalog unreachable" in capsys.readouterr().out

    def test_useless_decisions_catalog_falls_back_to_typed_id(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        # Reachable but nothing usable (alias + zero-context only).
        _setup_catalog(
            monkeypatch,
            decisions=[
                {"id": "~d/alias", "context_length": 1},
                {"id": "d/zero", "context_length": 0},
            ],
        )
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(monkeypatch, ["repo", "good/cheap", _SETUP_DONE])
        _scripted_input(monkeypatch, ["", "typed/decider", "", "", "d", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["decision_model"] == "typed/decider"
        assert "No usable decision models" in capsys.readouterr().out

    def test_abort_at_decider_writes_nothing(self, tmp_path, monkeypatch):
        repo_path, global_path = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(
            monkeypatch,
            [
                "2",  # scope: repo
                "",  # accept the proposed order
                "good/cheap",  # candidates
                "",  # decider: empty aborts
            ],
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists() and not global_path.exists()

    def test_off_tty_decider_reprompts_once_then_aborts(
        self, tmp_path, monkeypatch, capsys
    ):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
        _scripted_input(
            monkeypatch,
            [
                "2",
                "",
                "good/cheap",
                "bogus/decider",  # attempt 1: unknown, re-prompted
                "bogus/again",  # attempt 2: unknown, aborts
            ],
        )
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "no changes written" in message
        assert not repo_path.exists()
        assert "Unknown decision model" in capsys.readouterr().out

    def test_setup_never_prompts_for_keys(self, tmp_path, monkeypatch, capsys):
        _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            ["repo", "good/cheap", _SETUP_DONE, "decide/cheap"],
        )
        _scripted_input(monkeypatch, ["", "", "", "d", ""])
        action, message = _run_setup(tmp_path)
        assert action == "reply"
        assert "saved" in message
        out = capsys.readouterr().out.lower()
        assert "api_key" not in out
        assert "api key" not in out

    def test_local_model_empty_takes_nimble_default(self, tmp_path, monkeypatch):
        repo_path, _ = _setup_paths(monkeypatch, tmp_path)
        _setup_catalog(monkeypatch)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda b, t: True
        )
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        _scripted_radio(
            monkeypatch,
            ["repo", "good/cheap", _SETUP_DONE, "decide/cheap"],
        )
        _scripted_input(monkeypatch, ["", "", "", "side note", ""])
        action, _ = _run_setup(tmp_path)
        assert action == "reply"
        data = yaml.safe_load(repo_path.read_text(encoding="utf-8"))
        assert data["engine"]["local_model"] == "nimble"

    def test_save_strategy_refuses_symlinked_target(self, tmp_path):
        target = tmp_path / "real.yaml"
        target.write_text("candidates: []\n", encoding="utf-8")
        link = tmp_path / "link.yaml"
        link.symlink_to(target)
        with pytest.raises(ValueError, match="symlink"):
            save_strategy({"candidates": [{"id": "a/1"}]}, "repo", repo_path=link)

    def test_save_strategy_drops_api_key_shaped_keys(self, tmp_path, caplog):
        import logging

        data = {
            "candidates": [{"id": "a/1"}],
            "directives": "d",
            "api_key": "sk-live-123",
            "engine": {
                "order": ["openrouter"],
                "decision_model": "c/d",
                "API_KEY": "sk-live-456",
            },
        }
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            path = save_strategy(
                data, "global", global_path=tmp_path / "cfg" / "g.yaml"
            )
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "api_key" not in saved
        assert "API_KEY" not in saved.get("engine", {})
        assert saved["candidates"] == [{"id": "a/1"}]
        assert saved["engine"]["decision_model"] == "c/d"
        assert "sk-live" not in path.read_text(encoding="utf-8")
        assert "secret-shaped" in caplog.text
        assert path.parent.stat().st_mode & 0o777 == 0o700

    def test_save_strategy_drops_typesafe_key_shaped_keys(self, tmp_path, caplog):
        import logging

        data = {
            "candidates": [{"id": "a/1"}],
            "directives": "d",
            "TYPESAFE_API_KEY": "ts-[REDACTED]",
            "engine": {
                "order": ["native"],
                "native_model": "jev-1.13.0",
                "TYPESAFE_API_KEY": "ts-[REDACTED]",
            },
        }
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            path = save_strategy(
                data, "global", global_path=tmp_path / "cfg" / "g.yaml"
            )
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "TYPESAFE_API_KEY" not in saved
        assert "TYPESAFE_API_KEY" not in saved.get("engine", {})
        assert saved["engine"]["native_model"] == "jev-1.13.0"
        assert saved["engine"]["order"] == ["native"]
        assert "ts-[REDACTED]" not in path.read_text(encoding="utf-8")
        assert "secret-shaped" in caplog.text

    def test_save_strategy_refuses_zero_usable_candidates(self, tmp_path):
        with pytest.raises(ValueError, match="zero usable candidates"):
            save_strategy(
                {"candidates": [], "directives": "d"},
                "repo",
                repo_path=tmp_path / "r.yaml",
            )
        with pytest.raises(ValueError, match="zero usable candidates"):
            save_strategy(
                {"candidates": [{"bogus": True}]},
                "repo",
                repo_path=tmp_path / "r.yaml",
            )
        assert not (tmp_path / "r.yaml").exists()

    def test_docs_routing_examples_are_valid_yaml(self):
        text = (Path(__file__).parents[2] / "docs" / "ROUTING.md").read_text(
            encoding="utf-8"
        )
        blocks = re.findall(r"```yaml\n(.*?)```", text, re.DOTALL)
        examples = [block for block in blocks if "candidates:" in block]
        assert len(examples) == 2
        for example in examples:
            data = yaml.safe_load(example)
            assert {"candidates", "directives", "engine"} <= set(data)
            assert data["candidates"] and all("id" in c for c in data["candidates"])
            assert data["engine"]["decision_model"]


def _seed_cache_ids(tmp_path, filename, ids):
    """Seed one isolated OpenRouter disk cache file with the given ids."""
    (tmp_path / "cache" / filename).write_text(
        json.dumps(
            {
                "fetched_at": 0,
                "models": {i: {"in": 1.0, "out": 2.0} for i in ids},
            }
        ),
        encoding="utf-8",
    )


def _seed_catalog_ids(tmp_path, ids):
    """Seed the isolated OpenRouter chat disk cache with the given ids."""
    _seed_cache_ids(tmp_path, "openrouter-models.json", ids)


def _seed_decision_ids(tmp_path, ids):
    """Seed the isolated decisions disk cache with the given ids."""
    _seed_cache_ids(tmp_path, "openrouter-decision-models.json", ids)


class TestRouteValidate:
    @pytest.fixture(autouse=True)
    def _empty_cache(self, tmp_path, monkeypatch):
        cache = tmp_path / "cache"
        cache.mkdir(exist_ok=True)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(cache))

    def test_valid_file_reports_clean_naming_winning_source(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(tmp_path / "repo.yaml", _valid_strategy_yaml())
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert report.source == path
        text = report.format()
        assert text.startswith("Routing strategy VALID")
        assert str(path) in text
        assert "candidate #0 anthropic/claude-haiku-4-5: ok" in text
        assert "known in the cached decisions catalog" in text
        assert "directives: present" in text

    def test_unchecked_catalog_stays_valid(self, tmp_path):
        path = _write(tmp_path / "repo.yaml", _valid_strategy_yaml())
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        text = report.format()
        assert "unchecked" in text and "/cost refresh" in text

    def test_long_directives_validate_with_warning(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            f"directives: {'d' * 5000}\n"
            "engine: {order: [openrouter], decision_model: cheap/decider}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True  # a warning, never a failure
        text = report.format()
        assert "directives: present (5000 chars)" in text
        # Match the line content: the tmp path itself carries the
        # test name, so a bare "warning" substring would false-hit.
        assert "warning: directives exceed ~4K chars" in text

    def test_directives_warning_boundary(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])

        def _validate_with(directives: str) -> str:
            path = _write(
                tmp_path / "repo.yaml",
                "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
                f"directives: {directives}\n"
                "engine: {order: [openrouter], decision_model: cheap/decider}\n",
            )
            report = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=path
            )
            assert report.valid is True
            return report.format()

        assert "exceed ~4K chars" not in _validate_with("d" * 4096)
        assert "exceed ~4K chars" in _validate_with("d" * 4097)

    def test_openrouter_prefixed_id_matches_verbatim(self, tmp_path):
        # UAT R1: openrouter/auto is a genuine catalog id — the
        # aggregator-prefix strip must not mangle it into "auto".
        _seed_decision_ids(tmp_path, ["openrouter/auto"])
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [openrouter], decision_model: openrouter/auto}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "known in the cached decisions catalog" in report.format()

    def test_unknown_decision_model_reports_engine_failure(self, tmp_path):
        _seed_decision_ids(tmp_path, ["other/model"])
        path = _write(tmp_path / "repo.yaml", _strategy_yaml())
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert text.startswith("Routing strategy INVALID")
        assert "not in the cached decisions catalog" in text
        assert "fix: pick a live id from the decisions listing" in text

    def test_corrupt_file_reports_invalid_with_loader_reason(self, tmp_path):
        repo = _write(tmp_path / "repo.yaml", "candidates: [unclosed\n")
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=repo)
        assert report.valid is False
        text = report.format()
        assert f"repo strategy {repo} is unreadable" in text
        assert "fix: repair the YAML" in text
        listed = _write(tmp_path / "listed.yaml", "- just\n- a\n- list\n")
        report = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=listed
        )
        assert report.valid is False
        assert "not a mapping" in report.format()

    def test_corrupt_repo_falls_back_to_global_with_note(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        repo = _write(tmp_path / "repo.yaml", "candidates: [unclosed\n")
        home = _write(tmp_path / "global.yaml", _valid_strategy_yaml())
        report = validate_strategy(global_path=home, repo_path=repo)
        assert report.valid is True
        assert report.source == home
        assert "using the global file instead" in report.format()

    def test_entry_with_unknown_keys_reports_skip_reason_with_fix(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(
            tmp_path / "repo.yaml",
            _valid_strategy_yaml(
                candidates=(
                    "\n"
                    "  - {id: anthropic/claude-haiku-4-5, levels: [low]}\n"
                    "  - {id: bad/1, bogus: true}\n"
                )
            ),
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "candidate #0 anthropic/claude-haiku-4-5: ok" in text
        assert "candidate #1: SKIP — unknown keys: ['bogus']" in text
        assert "fix: remove the unknown keys from candidates[1]" in text

    def test_missing_decision_model_with_order_openrouter(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\ndirectives: d\nengine: {order: [openrouter]}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "with no decision_model" in text
        assert "fix: set engine.decision_model" in text

    def test_missing_local_model_with_order_local(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\ndirectives: d\nengine: {order: [local]}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "with no local_model" in text
        assert "fix: set engine.local_model" in text

    def test_local_order_with_model_reports_valid(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [local], local_model: qwen3:8b}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "engine: local model qwen3:8b — ok" in report.format()

    def test_empty_order_reports_valid_disabled(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\nengine: {order: []}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "disabled by config" in report.format()

    def test_empty_candidates_list_reports_invalid(self, tmp_path):
        missing = _write(tmp_path / "missing.yaml", "directives: d\n")
        report = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=missing
        )
        assert report.valid is False
        assert "no usable candidates" in report.format()
        empty = _write(
            tmp_path / "empty.yaml",
            "candidates: []\ndirectives: d\n"
            "engine: {order: [openrouter], decision_model: c/d}\n",
        )
        report = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=empty
        )
        assert report.valid is False
        assert "no usable candidates" in report.format()

    def test_no_strategy_file_reports_invalid(self, tmp_path):
        report = validate_strategy(
            global_path=tmp_path / "absent-global.yaml",
            repo_path=tmp_path / "absent-repo.yaml",
        )
        assert report.valid is False
        text = report.format()
        assert "no strategy file found" in text
        assert "fix: run /route setup" in text

    def test_symlinked_path_reports_invalid_without_raising(self, tmp_path):
        target = _write(tmp_path / "real.yaml", _strategy_yaml())
        link = tmp_path / "link.yaml"
        link.symlink_to(target)
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=link)
        assert report.valid is False
        assert "symlink" in report.format()

    def test_unknown_top_level_keys_are_notes_not_failures(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml", _valid_strategy_yaml(extra="mystery: 42\n")
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "unknown top-level keys ignored" in report.format()

    def test_skip_reason_matches_loader_warning(self, tmp_path, caplog):
        import logging

        path = _write(
            tmp_path / "repo.yaml",
            _valid_strategy_yaml(
                candidates=(
                    "\n"
                    "  - {id: anthropic/claude-haiku-4-5, levels: [low]}\n"
                    "  - {id: bad/1, bogus: true}\n"
                )
            ),
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "absent.yaml"
            )
        assert strategy is not None
        assert [c.id for c in strategy.candidates] == ["anthropic/claude-haiku-4-5"]
        assert "Ignoring routing candidate #1 (unknown keys: ['bogus'])" in caplog.text
        report = validate_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert "candidate #1: SKIP — unknown keys: ['bogus']" in report.format()

    def test_validate_dispatch_never_writes_or_fetches(self, tmp_path, monkeypatch):
        import urllib.request

        import strands_code_cli.routing.transports as transports

        repo = _write(tmp_path / "r.yaml", _valid_strategy_yaml())
        monkeypatch.setattr(
            routing_strategy_mod, "default_repo_strategy_path", lambda: repo
        )
        monkeypatch.setattr(
            routing_strategy_mod,
            "default_global_strategy_path",
            lambda: tmp_path / "g.yaml",
        )

        def _boom(*args, **kwargs):
            raise AssertionError("validate must not touch the network")

        monkeypatch.setattr(urllib.request, "urlopen", _boom)
        monkeypatch.setattr(transports, "make_async_client", _boom)
        monkeypatch.setattr(transports, "make_sync_client", _boom)
        index = SessionIndex(tmp_path / "index")
        before = {
            path: path.read_bytes() if path.is_file() else None
            for path in tmp_path.rglob("*")
        }
        action, message = dispatch("/route validate", session_id="s", index=index)
        after = {
            path: path.read_bytes() if path.is_file() else None
            for path in tmp_path.rglob("*")
        }
        assert action == "reply"
        assert message.startswith("Routing strategy VALID")
        assert str(repo) in message
        assert after == before

    def test_27_candidates_fail_naming_cap(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        rows = "\n".join(f"  - {{id: openai/m-{n}, levels: [off]}}" for n in range(27))
        path = _write(
            tmp_path / "repo.yaml", _valid_strategy_yaml(candidates=f"\n{rows}\n")
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "27 entries" in text
        assert "26-candidate cap" in text
        assert "fix: keep at most 26 candidates" in text

    def test_26_candidates_pass_cap(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        rows = "\n".join(f"  - {{id: openai/m-{n}, levels: [off]}}" for n in range(26))
        path = _write(
            tmp_path / "repo.yaml", _valid_strategy_yaml(candidates=f"\n{rows}\n")
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True

    def test_knob_out_of_range_fails_with_fix(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            _strategy_yaml(extra="tie_margin: 2.0\nconfidence_threshold: -1.0\n"),
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "tie_margin: INVALID — 2.0 is outside 0..1" in text
        assert "confidence_threshold: INVALID — -1.0 is outside 0..1" in text
        assert "fix: set tie_margin to a number between 0 and 1" in text
        assert "fix: set confidence_threshold to a number between 0 and 1" in text

    def test_knob_wrong_type_fails_with_fix(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            _strategy_yaml(extra="tie_margin: wide\n"),
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "tie_margin: INVALID — 'wide' is not a number" in text
        assert "fix: set tie_margin to a number between 0 and 1" in text

    def test_knob_defaults_reported(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(tmp_path / "repo.yaml", _valid_strategy_yaml())
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        text = report.format()
        assert "tie_margin: 0.04 (default)" in text
        assert "confidence_threshold: 0.62 (default)" in text
        assert "switch_margin: 0.0 (default)" in text

    def test_explicit_knobs_reported(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(
            tmp_path / "repo.yaml",
            _valid_strategy_yaml(
                extra="tie_margin: 0.1\nconfidence_threshold: 0.6\nswitch_margin: 0.05\n"
            ),
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        text = report.format()
        assert "tie_margin: 0.1" in text
        assert "confidence_threshold: 0.6" in text
        assert "switch_margin: 0.05" in text
        assert "(default)" not in text

    def test_criteria_wrong_type_fails_with_fix(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(
            tmp_path / "repo.yaml",
            _valid_strategy_yaml(
                candidates="[{id: anthropic/claude-haiku-4-5, levels: [low], criteria: [not, prose]}]"
            ),
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "candidate #0: SKIP — 'criteria' not a string" in text
        assert "fix: make candidates[0].criteria a string" in text

    def test_criteria_present_passes(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        path = _write(
            tmp_path / "repo.yaml",
            _valid_strategy_yaml(
                candidates="[{id: anthropic/claude-haiku-4-5, levels: [low], criteria: 'Cheap small model'}]"
            ),
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "candidate #0 anthropic/claude-haiku-4-5: ok" in report.format()

    def test_chat_only_model_as_decider_fails_with_decisions_fix(self, tmp_path):
        # Known in the chat cache but absent from the decisions
        # cache: the decider check reads the decisions ids only.
        _seed_catalog_ids(tmp_path, ["chat/only"])
        _seed_decision_ids(tmp_path, ["other/decider"])
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: [openrouter], decision_model: chat/only}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "not in the cached decisions catalog" in text
        assert "fix: pick a live id from the decisions listing" in text

    def test_decisions_catalog_id_as_decider_validates(self, tmp_path):
        _seed_decision_ids(tmp_path, ["decide/yes"])
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [openrouter], decision_model: decide/yes}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "known in the cached decisions catalog" in report.format()

    def test_validate_makes_zero_network_calls(self, tmp_path, monkeypatch):
        import strands_code_cli.routing.transports as transports

        _seed_decision_ids(tmp_path, ["cheap/decider"])
        calls = []

        def _count(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("validate must not touch the network")

        monkeypatch.setattr(urllib.request, "urlopen", _count)
        monkeypatch.setattr(transports, "make_async_client", _count)
        monkeypatch.setattr(transports, "make_sync_client", _count)
        path = _write(tmp_path / "repo.yaml", _valid_strategy_yaml())
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert calls == []

    def test_docs_routing_examples_validate_verbatim(self, tmp_path):
        text = (Path(__file__).parents[2] / "docs" / "ROUTING.md").read_text(
            encoding="utf-8"
        )
        blocks = re.findall(r"```yaml\n(.*?)```", text, re.DOTALL)
        examples = [block for block in blocks if "candidates:" in block]
        assert len(examples) == 2
        deciders = set()
        for example in examples:
            engine = yaml.safe_load(example).get("engine") or {}
            if engine.get("decision_model"):
                deciders.add(engine["decision_model"])
        assert deciders, "examples carry no decider to seed"
        _seed_decision_ids(tmp_path, sorted(deciders))
        for pos, example in enumerate(examples):
            path = _write(tmp_path / f"example-{pos}.yaml", example)
            report = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=path
            )
            assert report.valid is True, report.format()

    @pytest.mark.parametrize("model", ["jev-1.13.0", "jev-latest"])
    def test_native_verified_ids_validate_with_ok_line(self, tmp_path, model):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            f"engine: {{order: [native], native_model: {model}}}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert f"engine: native model {model} — ok" in report.format()

    @pytest.mark.parametrize(
        "model", ["jev-1.13", "typesafe/jev-1.13", "no-such-model"]
    )
    def test_native_unverified_strings_fail_naming_pin(self, tmp_path, model):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            f"engine: {{order: [native], native_model: {model}}}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "not a verified native id" in text
        assert "fix: set engine.native_model to jev-1.13.0" in text

    def test_native_missing_model_fails_with_setup_fix(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\ndirectives: d\nengine: {order: [native]}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "order lists native with no native_model" in text
        assert "fix: set engine.native_model" in text
        assert "/route setup" in text

    def test_unknown_order_entry_fails_naming_entry(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: [native, bogus], native_model: jev-1.13.0}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "unknown engine 'bogus' in engine.order" in text
        assert "fix: remove 'bogus' from engine.order" in text

    def test_order_not_a_list_fails_with_fix(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            "engine: {order: native, decision_model: cheap/decider}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "engine.order is not a list" in text
        assert "fix: set engine.order to a list" in text

    def test_unknown_primary_key_ignored_while_order_drives(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {primary: local, order: [native],"
            " native_model: jev-1.13.0}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        text = report.format()
        assert "engine: native model jev-1.13.0 — ok" in text
        assert (
            "note: unknown engine keys ignored: ['primary'] "
            "(legacy 'primary' was retired — use engine.order)"
        ) in text

    def test_unknown_other_engine_key_emits_generic_note(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {bogus_key: 1, order: [native],"
            " native_model: jev-1.13.0}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert (
            "note: unknown engine keys ignored: ['bogus_key'] "
            "(the loader warns and continues)"
        ) in report.format()

    def test_empty_order_disables_routing_cleanly(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\nengine: {order: []}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True
        assert "engine: order empty — routing disabled by config" in report.format()

    def test_ordered_openrouter_and_local_judge_per_engine(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        bare = _write(
            tmp_path / "bare.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [openrouter, local]}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=bare)
        assert report.valid is False
        text = report.format()
        assert "order lists openrouter with no decision_model" in text
        assert "order lists local with no local_model" in text
        full = _write(
            tmp_path / "full.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [openrouter, local],"
            " decision_model: cheap/decider, local_model: nimble}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=full)
        assert report.valid is True
        text = report.format()
        assert "known in the cached decisions catalog" in text
        assert "engine: local model nimble — ok" in text
        assert "engine: local model nimble — ok" in text  # dedup guard


class TestBoolLevelNormalization:
    def test_false_level_parses_to_off_string(self):
        candidate = routing_strategy_mod._parse_candidate(
            {"id": "x", "levels": ["auto", False]}, 0
        )
        assert candidate is not None
        assert candidate.levels == ["auto", "off"]

    def test_true_level_parses_to_on_string(self):
        candidate = routing_strategy_mod._parse_candidate(
            {"id": "x", "levels": [True]}, 0
        )
        assert candidate is not None
        assert candidate.levels == ["on"]

    def test_unquoted_off_yaml_loads_usable_candidate(self, tmp_path):
        path = _write(
            tmp_path / "routing.yaml",
            _strategy_yaml(candidates="\n  - {id: x, levels: [auto, off]}\n"),
        )
        strategy = load_strategy(global_path=path, repo_path=tmp_path / "absent.yaml")
        assert strategy is not None
        assert [c.id for c in strategy.candidates] == ["x"]
        assert strategy.candidates[0].levels == ["auto", "off"]

    def test_skip_reason_accepts_bool_levels(self):
        assert (
            routing_strategy_mod._candidate_skip_reason(
                {"id": "x", "levels": ["auto", False]}, 0
            )
            is None
        )

    def test_int_level_still_skips(self):
        assert (
            routing_strategy_mod._candidate_skip_reason(
                {"id": "x", "levels": ["auto", 3]}, 0
            )
            == "'levels' not a string list"
        )
        assert (
            routing_strategy_mod._parse_candidate({"id": "x", "levels": ["auto", 3]}, 0)
            is None
        )


class TestOptInDecisionsAPIAndLLMStrategy:
    def test_order_accepts_decisions_api_and_llm(self, tmp_path):
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: [low]}]\n"
            "directives: d\n"
            "engine: {order: [decisions_api, llm], llm_model: openai/gpt-4o-mini}\n",
        )
        strategy = load_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert (
            strategy is not None
            and strategy.engine.order == ["decisions_api", "llm"]
            and strategy.engine.decisions_api_model is None
            and strategy.engine.llm_model == "openai/gpt-4o-mini"
        )

        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        text = report.format()
        assert (
            report.valid is True
            and "decisions_api model ~typesafe/jev-latest — ok" in text
            and "llm model openai/gpt-4o-mini — ok" in text
        )

        for eng in ("decisions_api", "llm"):
            extra = (
                f"engine: {{order: [{eng}]"
                + (", llm_model: openai/gpt-4o-mini" if eng == "llm" else "")
                + "}\n"
            )
            p_path = _write(
                tmp_path / f"{eng}.yaml",
                f"candidates: [{{id: anthropic/claude-haiku-4-5, levels: [low]}}]\ndirectives: d\n{extra}",
            )
            p_strategy = load_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=p_path
            )
            assert p_strategy is not None and p_strategy.engine.order == [eng]
            assert (
                validate_strategy(
                    global_path=tmp_path / "absent.yaml", repo_path=p_path
                ).valid
                is True
            )

    def test_missing_llm_model_fails_validation_and_validate_makes_zero_network_calls(
        self, tmp_path, monkeypatch
    ):
        import strands_code_cli.routing.transports as transports

        def _no_net(*_a, **_kw):
            raise AssertionError("validate_strategy must make zero network calls")

        monkeypatch.setattr(transports, "make_async_client", _no_net)
        monkeypatch.setattr(transports, "make_sync_client", _no_net)
        path = _write(
            tmp_path / "repo.yaml",
            "candidates: [{id: a/1}]\ndirectives: d\nengine: {order: [llm]}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is False
        text = report.format()
        assert "order lists llm with no llm_model" in text
        assert "fix: set engine.llm_model" in text

    def test_save_strategy_drops_jev_api_key_shaped_keys(self, tmp_path, caplog):
        import logging

        data = {
            "candidates": [{"id": "a/1"}],
            "directives": "d",
            "JEV_API_KEY": "jev-secret-1",
            "engine": {
                "order": ["decisions_api"],
                "decisions_api_model": "~typesafe/jev-latest",
                "jev_api_key": "jev-secret-2",
            },
        }
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            path = save_strategy(
                data, "global", global_path=tmp_path / "cfg" / "g.yaml"
            )
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "JEV_API_KEY" not in saved
        assert "jev_api_key" not in saved.get("engine", {})
        assert saved["engine"]["order"] == ["decisions_api"]
        assert "jev-secret" not in path.read_text(encoding="utf-8")
        assert "secret-shaped" in caplog.text

    def test_security_preflight_invalid_urls_and_blank_keys(self, monkeypatch):
        monkeypatch.setattr(
            routing_validate_mod,
            "_preflight_get",
            lambda *_a, **_kw: (_ for _ in ()).throw(
                AssertionError("invalid URL must skip preflight")
            ),
        )
        assert (
            routing_validate_mod.local_engine_ready("gopher://daemon.local/", "nimble")
            is False
            and routing_validate_mod.local_engine_ready(
                "http://user:pass@127.0.0.1:11434", "nimble"
            )
            is False
        )
        monkeypatch.setenv("TYPESAFE_API_KEY", "   ")
        monkeypatch.setenv("JEV_API_KEY", "\t\n")
        assert (
            routing_validate_mod.native_engine_ready() is False
            and routing_validate_mod.decisions_api_engine_ready() is False
        )

    def test_security_model_id_controls_and_dotenv_guard(
        self, tmp_path, monkeypatch, caplog
    ):
        import logging
        import os
        import subprocess
        import sys

        monkeypatch.setenv("JEV_API_KEY", "\t\n")
        bad_yaml = _write(
            tmp_path / "bad_models.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            'engine: {order: [decisions_api, llm], decisions_api_model: "bad\\r\\nid", llm_model: "openai/gpt-4o-mini\\u001b[31m"}\n',
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            loaded = load_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=bad_yaml
            )
        assert (
            loaded is not None
            and loaded.engine.decisions_api_model is None
            and loaded.engine.llm_model is None
            and "contains whitespace or control characters" in caplog.text
        )
        notes = routing_strategy_mod.chain_skip_notes(loaded)
        assert "decisions_api engine skipped: JEV_API_KEY not set" in notes

        report = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=bad_yaml
        )
        text = report.format()
        assert (
            report.valid is False
            and "contains whitespace or control characters" in text
            and "fix:" in text
        )

        (tmp_path / ".env").write_text(
            "TYPESAFE_API_KEY=canary-ts-dotenv\nJEV_API_KEY=canary-jev-dotenv\n",
            encoding="utf-8",
        )
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("TYPESAFE_API_KEY", "JEV_API_KEY")
        }
        out = subprocess.check_output(
            [
                sys.executable,
                "-c",
                "import os, strands_code_cli, strands_code_cli.routing.transports, strands.decisions; "
                "print(os.environ.get('TYPESAFE_API_KEY'), os.environ.get('JEV_API_KEY'))",
            ],
            cwd=tmp_path,
            env=clean_env,
            text=True,
        ).strip()
        assert out == "None None"


class TestPhase17NyquistStrategyAndCoreBranches:
    def test_nyquist_blank_model_ids_and_route_status_empty_order(self, tmp_path):
        path = _write(
            tmp_path / "blanks.yaml",
            "candidates: [{id: a/1}]\n"
            "directives: d\n"
            'engine: {order: [decisions_api], decisions_api_model: "   ", llm_model: ""}\n',
        )
        loaded = load_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert loaded is not None
        assert loaded.engine.decisions_api_model is None
        assert loaded.engine.llm_model is None

        state = routing_strategy_mod.RoutingState()
        assert "Strategy: none configured" in routing_strategy_mod.route_status_text(
            state, None
        )
        off_strategy = routing_strategy_mod.RoutingStrategy(
            candidates=[RoutingCandidate(id="a/1")],
            engine=routing_strategy_mod.RoutingEngine(order=[]),
        )
        assert "Engine: off" in routing_strategy_mod.route_status_text(
            state, off_strategy
        )

    def test_nyquist_llm_effort_uncertain_stale_choice_and_effort_faults(
        self, monkeypatch
    ):
        haiku = "bedrock/anthropic.claude-haiku-4-5-20251001-v1:0"
        strategy = routing_strategy_mod.RoutingStrategy(
            candidates=[
                RoutingCandidate(id=haiku, levels=["low", "high"]),
                RoutingCandidate(id="b/2", levels=["low"]),
            ],
            directives="d",
            engine=routing_strategy_mod.RoutingEngine(
                order=["llm"], llm_model="openai/gpt-4o-mini"
            ),
        )

        def _fake_llm(*, llm_model, state, questions, timeout=10):
            if "pick_model" in questions:
                return routing_transports_mod.EngineResult(
                    answers={"pick_model": {"type": "llm_choice", "choice": haiku}},
                    model=llm_model,
                )
            return routing_transports_mod.EngineResult(
                answers=None, uncertain=True, error="uncertain", model=llm_model
            )

        monkeypatch.setattr(routing_mod, "decide_via_llm", _fake_llm)
        pick, engine, usage, detail = routing_mod.decide(
            strategy, current_model="b/2", side=False, ask="hi"
        )
        assert (
            pick
            == routing_strategy_mod.RoutingPick(
                model=haiku,
                effort="low",
                model_confidence=None,
                effort_confidence=None,
                tie_break=False,
            )
            and engine == "llm"
            and usage == (0, 0, None)
            and detail == ""
        )

        monkeypatch.setattr(
            routing_mod,
            "decide_via_llm",
            lambda **_kw: routing_transports_mod.EngineResult(
                answers=None, uncertain=True, error="uncertain"
            ),
        )
        held_pick, held_engine, held_usage, held_detail = routing_mod.decide(
            strategy, current_model="b/2", side=False, ask="hi"
        )
        assert (
            held_pick is None
            and held_engine == "llm"
            and held_usage == (0, 0, None)
            and held_detail == "llm uncertain"
        )

        assert (
            routing_mod._select_model_from_result(
                "llm",
                routing_transports_mod.EngineResult(
                    answers={
                        "pick_model": {"type": "llm_choice", "choice": "stale/model"}
                    }
                ),
                strategy,
            )
            is None
        )
        assert routing_mod._evaluate_effort_answer(
            "llm",
            routing_transports_mod.EngineResult(
                answers={"pick_effort": {"type": "llm_choice", "choice": "   "}}
            ),
        ) == (None, None, None)
        assert routing_mod._evaluate_effort_answer(
            "openrouter",
            routing_transports_mod.EngineResult(
                answers={
                    "pick_effort": {
                        "type": "choice",
                        "choice": "low",
                        "probabilities": {"low": 0.2},
                    }
                }
            ),
        ) == (None, None, None)

        res = routing_mod._decide_effort(
            strategy,
            strategy.candidates[0],
            {"ask": "hi", "directives": "d", "side": False},
            [
                (
                    "bad",
                    lambda *_a: (_ for _ in ()).throw(RuntimeError("boom")),
                ),
                (
                    "openrouter",
                    lambda *_a: routing_transports_mod.EngineResult(
                        answers={"pick_effort": {"type": "bogus"}}
                    ),
                ),
            ],
        )
        assert res == (
            None,
            None,
            (0, 0, None),
            "openrouter",
            "openrouter invalid table",
            False,
        )

        paused = routing_mod._decide_effort(
            strategy,
            strategy.candidates[0],
            {"ask": "hi", "directives": "d", "side": False},
            [
                (
                    "openrouter",
                    lambda *_a: routing_transports_mod.EngineResult(
                        answers=None, error="refused"
                    ),
                )
            ],
        )
        assert paused == (
            None,
            None,
            (0, 0, None),
            "openrouter",
            "paused: all engines unreachable (openrouter)",
            False,
        )

    def test_save_strategy_uses_mkstemp_0600_and_refuses_symlink_parent(self, tmp_path):
        import os
        import stat

        data = {"candidates": [{"id": "a/1"}], "directives": "d"}
        cfg = tmp_path / "cfg"
        cfg.mkdir()
        target = cfg / "routing.yaml"
        victim = cfg / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        (cfg / "routing.yaml.tmp").symlink_to(victim)

        saved = save_strategy(data, "global", global_path=target)
        assert saved == target
        assert stat.S_IMODE(os.stat(saved).st_mode) == 0o600
        assert victim.read_text(encoding="utf-8") == "keep"

        real_dir = tmp_path / "real_dir"
        real_dir.mkdir()
        linked_dir = tmp_path / "linked_dir"
        linked_dir.symlink_to(real_dir)
        with pytest.raises(ValueError, match="symlink"):
            load_strategy(
                global_path=linked_dir / "routing.yaml",
                repo_path=tmp_path / "absent.yaml",
            )
        with pytest.raises(ValueError, match="symlink"):
            save_strategy(data, "global", global_path=linked_dir / "routing.yaml")


class TestPhase27RouteValidateAndDedup:
    def test_validate_rejects_missing_and_empty_levels(self, tmp_path):
        for body in (
            "candidates: [{id: anthropic/claude-haiku-4-5}]\n",
            "candidates: [{id: anthropic/claude-haiku-4-5, levels: []}]\n",
        ):
            path = _write(
                tmp_path / "repo.yaml",
                f"{body}directives: d\nengine: {{order: [local], local_model: nimble}}\n",
            )
            report = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=path
            )
            text = report.format()
            assert report.valid is False
            assert "missing or empty levels" in text
            assert "fix: add levels" in text

    def test_validate_rejects_unknown_provider_and_empty_tails(self, tmp_path):
        unknown_path = _write(
            tmp_path / "unknown.yaml",
            "candidates: [{id: deepseek/deepseek-chat, levels: [off]}]\n"
            "directives: d\n"
            "engine: {order: [local], local_model: nimble}\n",
        )
        unknown_rep = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=unknown_path
        )
        unknown_text = unknown_rep.format()
        assert unknown_rep.valid is False
        assert "unknown provider 'deepseek'" in unknown_text
        assert (
            "fix: prefix with 'litellm/openrouter/deepseek/deepseek-chat'"
            in unknown_text
        )

        for bad_tail in (
            "anthropic/",
            "openai/",
            "litellm/openrouter/",
            "litellm/bedrock/",
            "litellm//foo",
        ):
            path = _write(
                tmp_path / "empty_tail.yaml",
                f"candidates: [{{id: {bad_tail}, levels: [off]}}]\n"
                "directives: d\n"
                "engine: {order: [local], local_model: nimble}\n",
            )
            report = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=path
            )
            text = report.format()
            assert report.valid is False
            assert "missing model name after provider prefix" in text
            assert "fix: specify a full model id" in text

    def test_validate_and_load_reject_unsafe_ansi_and_whitespace_ids(self, tmp_path):
        for unsafe_id in (
            '"deepseek/\\u001b[31mchat"',
            '"anthropic/claude\\u001b]52;c;x\\u0007"',
            '"litellm/openrouter/   "',
        ):
            path = _write(
                tmp_path / "unsafe.yaml",
                f"candidates: [{{id: {unsafe_id}, levels: [off]}}]\n"
                "directives: d\n"
                "engine: {order: [local], local_model: nimble}\n",
            )
            loaded = load_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
            assert loaded is not None
            assert loaded.candidates == []
            report = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=path
            )
            text = report.format()
            assert report.valid is False
            assert "whitespace or control characters" in text
            assert "\x1b" not in text and "\x07" not in text

    @pytest.mark.parametrize(
        "model_id",
        [
            "anthropic/claude-sonnet-4-6",
            "openai/gpt-5",
            "google/gemini-2.5-pro",
            "bedrock/us.amazon.nova-micro-v1:0",
            "bedrock-mantle/openai.gpt-oss-120b",
            "meta/muse-spark-1.3",
            "litellm/openrouter/deepseek/deepseek-chat",
            "ollama/llama3.2",
            "amazon.nova-micro-v1:0",
            "arn:aws:bedrock:us-west-2:123456789012:inference-profile/us.anthropic.claude-sonnet-4-6-v1",
        ],
    )
    def test_validate_accepts_all_known_provider_forms(self, tmp_path, model_id):
        path = _write(
            tmp_path / "repo.yaml",
            f"candidates: [{{id: {model_id}, levels: [off]}}]\n"
            "directives: d\n"
            "engine: {order: [local], local_model: nimble}\n",
        )
        report = validate_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert report.valid is True, report.format()

    def test_validate_rejects_duplicate_ids_and_duplicate_levels(self, tmp_path):
        dup_id = _write(
            tmp_path / "dup_id.yaml",
            "candidates:\n"
            "  - {id: anthropic/claude-haiku-4-5, levels: [low]}\n"
            "  - {id: anthropic/claude-haiku-4-5, levels: [high]}\n"
            "directives: d\n"
            "engine: {order: [local], local_model: nimble}\n",
        )
        rep_id = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=dup_id
        )
        assert rep_id.valid is False
        assert "duplicate candidate id" in rep_id.format()
        assert "fix:" in rep_id.format()

        for levels_yaml in ("[low, low]", "[on, true]"):
            dup_lvl = _write(
                tmp_path / "dup_lvl.yaml",
                f"candidates: [{{id: anthropic/claude-haiku-4-5, levels: {levels_yaml}}}]\n"
                "directives: d\n"
                "engine: {order: [local], local_model: nimble}\n",
            )
            rep_lvl = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=dup_lvl
            )
            assert rep_lvl.valid is False
            assert "duplicate levels" in rep_lvl.format()
            assert "fix:" in rep_lvl.format()

    def test_load_strategy_deduplicates_candidates_and_levels_in_order(
        self, tmp_path, caplog
    ):
        import logging

        path = _write(
            tmp_path / "dedup.yaml",
            "candidates:\n"
            "  - {id: anthropic/claude-haiku-4-5, tier: first, levels: [high, low, high, on, true]}\n"
            "  - {id: openai/gpt-4o, levels: [off]}\n"
            "  - {id: anthropic/claude-haiku-4-5, tier: second, levels: [medium]}\n"
            "directives: d\n",
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            loaded = load_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert loaded is not None
        assert [c.id for c in loaded.candidates] == [
            "anthropic/claude-haiku-4-5",
            "openai/gpt-4o",
        ]
        assert loaded.candidates[0].tier == "first"
        assert loaded.candidates[0].levels == ["high", "low", "on"]
        assert "Ignoring duplicate levels" in caplog.text
        assert "Ignoring duplicate routing candidate" in caplog.text

    def test_chain_skip_notes_omits_openrouter_without_decision_model(
        self, monkeypatch
    ):
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        strategy = routing_strategy_mod.RoutingStrategy(
            candidates=[
                RoutingCandidate(id="anthropic/claude-haiku-4-5", levels=["low"])
            ],
            directives="d",
            engine=routing_strategy_mod.RoutingEngine(
                order=["openrouter", "local"],
                decision_model=None,
                local_model="nimble",
            ),
        )
        assert routing_strategy_mod.chain_skip_notes(strategy) == []


class TestPhase29SwitchMarginSchemaAndValidation:
    @pytest.fixture(autouse=True)
    def _empty_cache(self, tmp_path, monkeypatch):
        cache = tmp_path / "cache"
        cache.mkdir(exist_ok=True)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(cache))

    def test_switch_margin_default_and_valid_parse(self, tmp_path):
        default_path = _write(tmp_path / "default.yaml", _valid_strategy_yaml())
        default_loaded = load_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=default_path
        )
        assert default_loaded is not None
        assert default_loaded.switch_margin == 0.0

        explicit_path = _write(
            tmp_path / "explicit.yaml",
            _valid_strategy_yaml(extra="switch_margin: 0.15\n"),
        )
        explicit_loaded = load_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=explicit_path
        )
        assert explicit_loaded is not None
        assert explicit_loaded.switch_margin == 0.15

    @pytest.mark.parametrize("raw_val", ["true", "wide", "-0.1", "1.5", ".nan"])
    def test_switch_margin_invalid_warns_and_defaults(self, tmp_path, caplog, raw_val):
        import logging

        path = _write(
            tmp_path / "bad.yaml",
            _valid_strategy_yaml(extra=f"switch_margin: {raw_val}\n"),
        )
        with caplog.at_level(
            logging.WARNING, logger="strands_code_cli.routing.strategy"
        ):
            loaded = load_strategy(global_path=tmp_path / "absent.yaml", repo_path=path)
        assert loaded is not None
        assert loaded.switch_margin == 0.0
        assert "switch_margin" in caplog.text

    def test_validate_strategy_switch_margin_pass_and_fail(self, tmp_path):
        _seed_decision_ids(tmp_path, ["cheap/decider"])
        good_path = _write(
            tmp_path / "good.yaml",
            _valid_strategy_yaml(extra="switch_margin: 0.2\n"),
        )
        good_report = validate_strategy(
            global_path=tmp_path / "absent.yaml", repo_path=good_path
        )
        assert good_report.valid is True
        assert "switch_margin: 0.2" in good_report.format()

        for extra, expected in (
            ("switch_margin: 1.2\n", "switch_margin: INVALID — 1.2 is outside 0..1"),
            ("switch_margin: true\n", "switch_margin: INVALID — True is not a number"),
            ("switch_margin: bad\n", "switch_margin: INVALID — 'bad' is not a number"),
        ):
            bad_path = _write(tmp_path / "bad.yaml", _valid_strategy_yaml(extra=extra))
            bad_report = validate_strategy(
                global_path=tmp_path / "absent.yaml", repo_path=bad_path
            )
            assert bad_report.valid is False
            text = bad_report.format()
            assert expected in text
            assert "fix: set switch_margin to a number between 0 and 1" in text
