"""Decision-API transports, answer validation, gate, and chain tests (MODEL-03).

No live decision calls: the httpx MockTransport seam serves canned Decision-API
payloads and the gate tests use stubbed almanac prices.
"""

from __future__ import annotations

import errno
import json
from typing import Any

import httpx
import pytest

from strands_code_cli.routing.core import (
    _ENGINE_REGISTRY,
    _chain_for,
    _typesafe_attempt,
    _validate_effort_answer,
    decide,
    decide_via_decisions_api,
    decide_via_llm,
    decide_via_ollama,
    decide_via_openrouter,
    decide_via_typesafe,
    gate_model,
    validate_choice_answer,
    validate_routed_effort,
)
from strands_code_cli.routing.questions import (
    build_decision_state,
    build_effort_question,
    build_model_question,
    format_routed_line,
)
from strands_code_cli.routing.strategy import (
    RoutingCandidate,
    RoutingEngine,
    RoutingPick,
    RoutingState,
    RoutingStrategy,
    chain_skip_notes,
    decision_model_for,
    load_strategy,
)
from strands_code_cli.routing.transports import (
    DECISION_BODY_MAX_BYTES,
    OLLAMA_DEFAULT_HOST,
    OPENROUTER_DECISIONS_URL,
    TRUNCATION_MARKER,
    TYPESAFE_DECISIONS_URL,
    TYPESAFE_INPUT_USD_PER_MTOK,
    EngineResult,
    fit_decision_payload,
)
from strands_code_cli.routing.validate import (
    local_engine_ready,
    native_engine_ready,
)

HAIKU = "bedrock/anthropic.claude-haiku-4-5-20251001-v1:0"
NOVA_MICRO = "bedrock/amazon.nova-micro-v1:0"
SONNET = "bedrock/anthropic.claude-sonnet-4-6"


def _candidates() -> list[RoutingCandidate]:
    return [
        RoutingCandidate(
            id=HAIKU,
            tier="small",
            note="cheap",
            levels=["low", "high"],
            criteria="Cheap small model for trivial asks",
        ),
        RoutingCandidate(
            id=NOVA_MICRO,
            tier="tiny",
            levels=["low"],
            criteria="Tiny model for one-line lookups",
        ),
        RoutingCandidate(id=SONNET, tier="mid"),
    ]


def _strategy(**kwargs) -> RoutingStrategy:
    return RoutingStrategy(
        candidates=kwargs.pop("candidates", _candidates()[:2]),
        directives=kwargs.pop("directives", "trivial asks go cheap"),
        engine=kwargs.pop("engine", RoutingEngine(decision_model="cheap/decider")),
        **kwargs,
    )


def _answer(choice: str, probs: dict[str, float], confidence: float = 0.8) -> dict:
    return {
        "type": "choice",
        "choice": choice,
        "probabilities": dict(probs),
        "confidence": confidence,
    }


def _decision_payload(
    answer: dict,
    *,
    key: str = "pick_model",
    input_tokens: int = 384,
    output_tokens: int = 41,
    cost: float | None = 0.000016128,
    model: str = "typesafe/jev-1.13-20260917",
) -> dict:
    usage: dict = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    if cost is not None:
        usage["cost"] = cost
    return {"model": model, "answers": {key: answer}, "usage": usage}


def _effort_payload(
    choice: str = "low",
    probs: dict[str, float] | None = None,
    **usage,
) -> dict:
    """Canned call-2 payload answering the picked levels only."""
    table = probs if probs is not None else {"low": 0.7, "high": 0.3}
    return _decision_payload(_answer(choice, table), key="pick_effort", **usage)


def _unified_payload(
    choice: str = HAIKU,
    probs: dict[str, float] | None = None,
    *,
    effort: str = "low",
    effort_probs: dict[str, float] | None = None,
    input_tokens: int = 384,
    output_tokens: int = 41,
    cost: float | None = 0.000016128,
    model: str = "typesafe/jev-1.13-20260917",
) -> dict:
    """Canned 1-RTT payload answering both pick_model and pick_effort."""
    model_table = probs if probs is not None else {HAIKU: 0.85, NOVA_MICRO: 0.15}
    e_table = effort_probs if effort_probs is not None else {"low": 0.7, "high": 0.3}
    usage: dict = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    if cost is not None:
        usage["cost"] = cost
    return {
        "model": model,
        "answers": {
            "pick_model": _answer(choice, model_table),
            "pick_effort": _answer(effort, e_table),
        },
        "usage": usage,
    }


def _wants_effort(request: httpx.Request) -> bool:
    """True when the stubbed POST asks the pick_effort question."""
    body = json.loads(request.content.decode("utf-8"))
    return "pick_effort" in body.get("questions", {})


def _wants_effort_only(request: httpx.Request) -> bool:
    """True when the stubbed POST asks only pick_effort (Call 2 or single-candidate)."""
    body = json.loads(request.content.decode("utf-8"))
    return set(body.get("questions", {})) == {"pick_effort"}


def _sample_questions() -> dict[str, Any]:
    return {
        "pick_model": build_model_question(
            candidates=_candidates()[:2], directives="trivial asks go cheap"
        )
    }


def _json_response(payload: Any, status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code, json=payload)


def _http_error(code: int) -> httpx.Response:
    return httpx.Response(code, json={"error": "boom"})


def _refused_error(request: httpx.Request) -> httpx.ConnectError:
    exc = httpx.ConnectError("Connection refused", request=request)
    exc.__cause__ = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
    return exc


def _with_preflight(fake, *, version: str = "0.40.3", tags=("nimble",)):
    """Serve daemon preflight GETs, delegating decision POSTs to fake."""

    def _wrapped(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "GET" and url.endswith("/api/version"):
            return _json_response({"version": version})
        if request.method == "GET" and url.endswith("/api/tags"):
            return _json_response({"models": [{"name": name} for name in tags]})
        return fake(request)

    return _wrapped


def _mock_httpx(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    import strands_code_cli.routing.transports as transports

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        transports,
        "make_async_client",
        lambda timeout, headers=None: httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(timeout),
            headers=headers or {},
        ),
    )
    monkeypatch.setattr(
        transports,
        "make_sync_client",
        lambda timeout: httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(timeout),
        ),
    )


class TestDecisionBuilders:
    def test_state_carries_ask_directives_and_side(self):
        state = build_decision_state(
            ask="fix the typo", directives="trivial asks go cheap", side=False
        )
        assert state == {
            "ask": "fix the typo",
            "directives": "trivial asks go cheap",
            "side": False,
        }

    def test_state_marks_side_asks(self):
        state = build_decision_state(ask="quick question", directives="", side=True)
        assert state["side"] is True
        assert state["ask"] == "quick question"

    def test_state_truncates_long_ask_and_directives(self):
        # T-08-23: unbounded repo text must not reach the paid call.
        state = build_decision_state(ask="x" * 5000, directives="d" * 5000, side=False)
        assert state["ask"] == "x" * 2000
        assert state["directives"] == "d" * 2000

    def test_state_never_carries_history_or_tool_text(self):
        state = build_decision_state(ask="plain ask", directives="d", side=False)
        assert set(state) == {"ask", "directives", "side"}
        blob = json.dumps(state)
        assert "toolUse" not in blob
        assert "toolResult" not in blob
        assert "reasoningContent" not in blob

    def test_question_maps_candidate_ids_to_criteria(self):
        question = build_model_question(
            candidates=_candidates(),
            directives="trivial asks go cheap",
        )
        assert question["type"] == "choice"
        assert question["criteria"] == {
            HAIKU: "Cheap small model for trivial asks",
            NOVA_MICRO: "Tiny model for one-line lookups",
            SONNET: "mid",  # no criteria: tier fallback
        }

    def test_question_appends_directives_to_instructions(self):
        question = build_model_question(
            candidates=_candidates()[:1], directives="trivial asks go cheap"
        )
        assert question["instructions"].startswith("Which candidate model")
        assert question["instructions"].endswith("trivial asks go cheap")
        bare = build_model_question(candidates=_candidates()[:1], directives="")
        assert bare["instructions"] == (
            "Which candidate model should serve the ask in `ask`? "
            "Judge the ask, not its length. "
        )

    def test_question_truncates_long_directives(self):
        question = build_model_question(
            candidates=_candidates()[:1], directives="d" * 5000
        )
        assert "d" * 2000 in question["instructions"]
        assert "d" * 5000 not in question["instructions"]

    def test_question_falls_back_for_missing_criteria(self):
        noted = RoutingCandidate(id="a/noted", note="note prose")
        bare = RoutingCandidate(id="a/bare")
        question = build_model_question(candidates=[noted, bare], directives="")
        assert question["criteria"] == {"a/noted": "note prose", "a/bare": "a/bare"}

    def test_question_never_touches_prices_or_stats(self, monkeypatch):
        # D-02: quantities stay code-side; building the question must
        # not consult the almanac at all.
        import strands_code_cli.routing.core as routing_mod

        def _boom(model_id):
            raise AssertionError("question building must not price candidates")

        monkeypatch.setattr(routing_mod, "price_for", _boom)
        question = build_model_question(
            candidates=_candidates(), directives="trivial asks go cheap"
        )
        assert set(question["criteria"]) == {HAIKU, NOVA_MICRO, SONNET}

    def test_effort_question_scopes_criteria_to_picked_levels(self):
        candidate = RoutingCandidate(id=HAIKU, levels=["low", "high"])
        question = build_effort_question(
            candidate=candidate, directives="trivial asks go cheap"
        )
        assert question["type"] == "choice"
        assert set(question["criteria"]) == {"low", "high"}
        assert HAIKU not in question["criteria"]  # levels only, never models

    def test_effort_question_uses_known_level_prose(self):
        from strands_code_cli.routing.questions import _EFFORT_CRITERIA

        candidate = RoutingCandidate(id=HAIKU, levels=["low", "high"])
        question = build_effort_question(candidate=candidate, directives="")
        assert question["criteria"]["low"] == _EFFORT_CRITERIA["low"]
        assert question["criteria"]["low"] != "low"  # fixed prose, not the name

    def test_effort_question_falls_back_to_bare_level_name(self):
        candidate = RoutingCandidate(id=HAIKU, levels=["low", "turbo"])
        question = build_effort_question(candidate=candidate, directives="")
        assert question["criteria"]["turbo"] == "turbo"  # unknown: bare name

    def test_effort_question_shapes_instructions_with_directives(self):
        candidate = RoutingCandidate(id=HAIKU, levels=["low", "high"])
        question = build_effort_question(
            candidate=candidate, directives="trivial asks go cheap"
        )
        assert "trivial asks go cheap" in question["instructions"]
        assert HAIKU in question["instructions"]  # names the picked model
        assert "`ask`" in question["instructions"]


class TestValidateChoiceAnswer:
    def test_valid_table_returns_the_answer(self):
        answer = _answer(HAIKU, {HAIKU: 0.85, NOVA_MICRO: 0.15})
        assert validate_choice_answer(answer, _candidates()) is answer

    def test_wrong_type_holds(self):
        base = {HAIKU: 0.85, NOVA_MICRO: 0.15}
        for bad in (
            _answer(HAIKU, base) | {"type": "score"},
            _answer(HAIKU, base) | {"type": "bool"},
            {"choice": HAIKU, "probabilities": base},  # missing type
        ):
            assert validate_choice_answer(bad, _candidates()) is None

    def test_missing_or_empty_probabilities_holds(self):
        for bad in (
            {"type": "choice", "choice": HAIKU},  # missing key
            _answer(HAIKU, {}),  # empty table
            _answer(HAIKU, {HAIKU: 0.85, NOVA_MICRO: 0.15})
            | {"probabilities": [0.85, 0.15]},  # not a mapping
        ):
            assert validate_choice_answer(bad, _candidates()) is None

    def test_out_of_range_or_non_numeric_values_hold(self):
        for probs in (
            {HAIKU: 1.5, NOVA_MICRO: -0.5},  # out of range, sums to 1
            {HAIKU: 0.85, NOVA_MICRO: "0.15"},  # non-numeric
            {HAIKU: 0.85, NOVA_MICRO: True},  # bool is not a probability
        ):
            assert validate_choice_answer(_answer(HAIKU, probs), _candidates()) is None

    def test_bad_probability_sum_holds(self):
        assert (
            validate_choice_answer(
                _answer(HAIKU, {HAIKU: 0.5, NOVA_MICRO: 0.5, SONNET: 0.5}),
                _candidates(),
            )
            is None
        )
        assert (
            validate_choice_answer(
                _answer(HAIKU, {HAIKU: 0.34, NOVA_MICRO: 0.33, SONNET: 0.32}),
                _candidates(),
            )
            is None
        )

    def test_near_sum_within_tolerance_passes(self):
        third = 1 / 3  # float thirds sum to 1 within 1e-6
        answer = _answer(HAIKU, {HAIKU: third, NOVA_MICRO: third, SONNET: third})
        assert validate_choice_answer(answer, _candidates()) is answer

    def test_four_decimal_grid_rounding_within_tolerance_passes(self):
        rounded = _answer(HAIKU, {HAIKU: 0.3333, NOVA_MICRO: 0.3333, SONNET: 0.3333})
        assert validate_choice_answer(rounded, _candidates()) is rounded
        bad = _answer(HAIKU, {HAIKU: 0.34, NOVA_MICRO: 0.33, SONNET: 0.32})
        assert validate_choice_answer(bad, _candidates()) is None

    def test_choice_outside_table_holds(self):
        table = {HAIKU: 0.5, NOVA_MICRO: 0.5}
        assert validate_choice_answer(_answer(SONNET, table), _candidates()) is None
        answer = _answer(HAIKU, table)
        del answer["choice"]
        assert validate_choice_answer(answer, _candidates()) is None

    def test_stale_choice_holds_with_no_fuzzy_match(self):
        near_miss = HAIKU + "x"  # one char off: must NOT fuzzy-match
        table = {HAIKU: 0.5, near_miss: 0.5}
        assert validate_choice_answer(_answer(near_miss, table), _candidates()) is None
        ghost = {HAIKU: 0.5, "ghost/model": 0.5}
        assert (
            validate_choice_answer(_answer("ghost/model", ghost), _candidates()) is None
        )

    def test_non_dict_answer_holds(self):
        for bad in (None, "", "choice", ["choice"], 42):
            assert validate_choice_answer(bad, _candidates()) is None

    def test_missing_confidence_still_validates(self):
        # The vendor confidence field is optional: logged, never gated.
        answer = _answer(HAIKU, {HAIKU: 0.85, NOVA_MICRO: 0.15})
        del answer["confidence"]
        assert validate_choice_answer(answer, _candidates()) is answer


class TestUnhashableChoiceHolds:
    def test_unhashable_choice_holds_model_answer(self):
        table = {HAIKU: 0.85, NOVA_MICRO: 0.15}
        for bad in ([HAIKU], {"id": HAIKU}, (HAIKU,)):
            assert validate_choice_answer(_answer(bad, table), _candidates()) is None

    def test_unhashable_choice_holds_effort_answer(self):
        table = {"low": 0.7, "high": 0.3}
        assert _validate_effort_answer(_answer(["low"], table)) is None

    def test_string_choice_still_validates(self):
        model = _answer(HAIKU, {HAIKU: 0.85, NOVA_MICRO: 0.15})
        assert validate_choice_answer(model, _candidates()) is model
        effort = _answer("low", {"low": 0.7, "high": 0.3})
        assert _validate_effort_answer(effort) == {"low": 0.7, "high": 0.3}


class TestGateModel:
    def _priced(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        prices = {HAIKU: (3.0, 15.0), NOVA_MICRO: (0.035, 0.14)}
        monkeypatch.setattr(routing_mod, "price_for", lambda mid: prices.get(mid))

    def test_clear_winner_routes_top_with_empty_detail(self):
        model, tie_break, detail = gate_model(
            _answer(HAIKU, {HAIKU: 0.85, NOVA_MICRO: 0.15}), _strategy()
        )
        assert (model, tie_break, detail) == (HAIKU, False, "")

    def test_below_threshold_holds_naming_both_percents(self):
        model, tie_break, detail = gate_model(
            _answer(HAIKU, {HAIKU: 0.41, NOVA_MICRO: 0.30, SONNET: 0.29}),
            _strategy(candidates=_candidates()),
        )
        assert model is None
        assert tie_break is False
        assert detail == "confidence 41% < 62%"

    def test_threshold_boundary_routes(self):
        model, _, _ = gate_model(
            _answer(HAIKU, {HAIKU: 0.62, NOVA_MICRO: 0.38}), _strategy()
        )
        assert model == HAIKU  # exactly at the threshold still routes

    def test_near_tie_substitutes_cheaper_with_note(self, monkeypatch):
        self._priced(monkeypatch)
        model, tie_break, detail = gate_model(
            _answer(HAIKU, {HAIKU: 0.52, NOVA_MICRO: 0.48}),
            _strategy(confidence_threshold=0.4, tie_margin=0.05),
        )
        assert model == NOVA_MICRO
        assert tie_break is True
        assert detail == f"tie 52% vs 48% → {NOVA_MICRO} (cheaper)"

    def test_exact_tie_routes_cheaper(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        # Exact ties break alphabetically (NOVA_MICRO sorts first), so
        # price it dearer to force the substitution the other way.
        prices = {HAIKU: (0.035, 0.14), NOVA_MICRO: (3.0, 15.0)}
        monkeypatch.setattr(routing_mod, "price_for", lambda mid: prices.get(mid))
        model, tie_break, detail = gate_model(
            _answer(HAIKU, {HAIKU: 0.5, NOVA_MICRO: 0.5}),
            _strategy(confidence_threshold=0.4),
        )
        assert model == HAIKU
        assert tie_break is True
        assert detail == f"tie 50% vs 50% → {HAIKU} (cheaper)"

    def test_outside_margin_keeps_top_without_lookup(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        def _boom(model_id):
            raise AssertionError("clear winners must not price candidates")

        monkeypatch.setattr(routing_mod, "price_for", _boom)
        model, tie_break, detail = gate_model(
            _answer(HAIKU, {HAIKU: 0.85, NOVA_MICRO: 0.15}), _strategy()
        )
        assert (model, tie_break, detail) == (HAIKU, False, "")

    def test_equal_prices_keep_top_without_marker(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setattr(routing_mod, "price_for", lambda mid: (1.0, 1.0))
        model, tie_break, detail = gate_model(
            _answer(HAIKU, {HAIKU: 0.52, NOVA_MICRO: 0.48}),
            _strategy(confidence_threshold=0.4),
        )
        assert (model, tie_break, detail) == (HAIKU, False, "")

    def test_missing_or_raising_prices_keep_top(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setattr(routing_mod, "price_for", lambda mid: None)
        table = _answer(HAIKU, {HAIKU: 0.52, NOVA_MICRO: 0.48})
        low = _strategy(confidence_threshold=0.4)
        assert gate_model(table, low) == (HAIKU, False, "")

        def _boom(model_id):
            raise RuntimeError("almanac down")

        monkeypatch.setattr(routing_mod, "price_for", _boom)
        assert gate_model(table, low) == (HAIKU, False, "")

    def test_single_entry_table_routes_top(self):
        model, tie_break, detail = gate_model(_answer(HAIKU, {HAIKU: 1.0}), _strategy())
        assert (model, tie_break, detail) == (HAIKU, False, "")

    def test_vendor_confidence_never_gates(self):
        # Pitfall 1: the gate reads the table, never .confidence.
        strategy = _strategy()
        confident_hold = _answer(HAIKU, {HAIKU: 0.5, NOVA_MICRO: 0.5}, confidence=0.99)
        assert gate_model(confident_hold, strategy)[0] is None
        timid_route = _answer(HAIKU, {HAIKU: 0.9, NOVA_MICRO: 0.1}, confidence=0.01)
        assert gate_model(timid_route, strategy) == (HAIKU, False, "")

    def test_gate_reads_argmax_not_choice_field(self):
        answer = _answer(NOVA_MICRO, {HAIKU: 0.9, NOVA_MICRO: 0.1})
        assert validate_choice_answer(answer, _candidates()) is answer
        assert gate_model(answer, _strategy()) == (HAIKU, False, "")


def _route_payload(choice=HAIKU, probs=None, **usage) -> dict:
    table = probs if probs is not None else {HAIKU: 0.85, NOVA_MICRO: 0.15}
    return _decision_payload(_answer(choice, table), **usage)


NATIVE_PIN = "jev-1.13.0"


def _native_payload(choice=HAIKU, probs=None, **usage) -> dict:
    """Canned native 200: costless usage plus the served snapshot."""
    usage.setdefault("cost", None)  # native usage never reports spend
    usage.setdefault("model", NATIVE_PIN)
    table = probs if probs is not None else {HAIKU: 0.85, NOVA_MICRO: 0.15}
    return _decision_payload(_answer(choice, table), **usage)


def _native_effort_payload(choice="low", probs=None, **usage) -> dict:
    """Canned native call-2 payload over the picked levels only."""
    usage.setdefault("cost", None)
    usage.setdefault("model", NATIVE_PIN)
    return _effort_payload(choice, probs, **usage)


def _native_unified_payload(
    choice: str = HAIKU,
    probs: dict[str, float] | None = None,
    *,
    effort: str = "low",
    effort_probs: dict[str, float] | None = None,
    **usage,
) -> dict:
    """Canned 1-RTT native payload answering both pick_model and pick_effort."""
    usage.setdefault("cost", None)
    usage.setdefault("model", NATIVE_PIN)
    return _unified_payload(
        choice=choice, probs=probs, effort=effort, effort_probs=effort_probs, **usage
    )


class TestBodyBound:
    def _payload(self, ask: str, criteria: str = "short") -> dict:
        return {
            "model": "m",
            "state": {"ask": ask, "directives": "d", "side": False},
            "questions": {
                "pick_model": {
                    "type": "choice",
                    "instructions": "pick one",
                    "criteria": {"a/1": criteria},
                }
            },
        }

    def test_fit_passes_small_payload_through_untouched(self):
        payload = self._payload("hi")
        fitted, truncated = fit_decision_payload(payload)
        assert truncated is False
        assert fitted is payload  # no copy when nothing shrinks

    def test_fit_shrinks_only_the_ask(self):
        payload = self._payload("x" * 200_000)
        fitted, truncated = fit_decision_payload(payload)
        assert truncated is True
        assert len(json.dumps(fitted).encode("utf-8")) <= DECISION_BODY_MAX_BYTES
        assert fitted["state"]["ask"] != ""  # absorbed, not emptied
        assert len(fitted["state"]["ask"]) < 200_000
        assert fitted["state"]["directives"] == "d"  # only the ask moves
        assert fitted["questions"]["pick_model"]["criteria"] == {"a/1": "short"}
        assert payload["state"]["ask"] == "x" * 200_000  # input never mutates

    def test_fit_with_empty_ask_reports_no_shrink(self):
        payload = self._payload("", criteria="c" * 70_000)
        fitted, truncated = fit_decision_payload(payload)
        assert truncated is False  # nothing left to tighten
        assert fitted is payload

    def test_fit_handles_multibyte_ask(self):
        payload = self._payload("é" * 40_000)  # 80 KiB on the wire
        fitted, truncated = fit_decision_payload(payload)
        assert truncated is True
        assert len(json.dumps(fitted).encode("utf-8")) <= DECISION_BODY_MAX_BYTES

    def test_fit_ignores_missing_state(self):
        payload = {"model": "m", "blob": "x" * 70_000}
        fitted, truncated = fit_decision_payload(payload)
        assert truncated is False
        assert fitted is payload


class TestEngineChain:
    @pytest.fixture(autouse=True)
    def _key(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def test_openrouter_success_routes_with_usage_triple(self, monkeypatch):
        calls: list = []

        def _fake(request):
            calls.append(request)
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        pick, engine, usage, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 1  # single 1-RTT call
        assert pick == RoutingPick(
            model=HAIKU,
            effort="low",  # decided level, top of the effort table
            model_confidence=0.85,
            effort_confidence=0.7,
            tie_break=False,
        )
        assert engine == "openrouter"
        assert usage == (384, 41, 0.000016128)
        assert detail == ""

    def test_openrouter_posts_decision_contract(self, monkeypatch):
        seen: list = []

        def _fake(request):
            seen.append(
                {
                    "url": str(request.url),
                    "body": json.loads(request.content.decode("utf-8")),
                    "auth": request.headers.get("authorization"),
                    "timeout": request.extensions["timeout"]["read"],
                }
            )
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert len(seen) == 1  # single 1-RTT decision call
        call = seen[0]
        assert (
            call["url"]
            == OPENROUTER_DECISIONS_URL
            == "https://openrouter.ai/api/alpha/decisions"
            and call["body"]["model"] == "cheap/decider"
            and call["auth"] == "Bearer " + "test-key"
            and call["timeout"] == 10
        )
        assert call["body"]["state"] == {
            "ask": "hi",
            "directives": "trivial asks go cheap",
            "side": False,
        }
        assert (
            "response_format" not in call["body"]
            and "messages" not in call["body"]
            and "max_tokens" not in call["body"]
        )
        body = call["body"]
        assert (
            set(body["questions"]) == {"pick_model", "pick_effort"}
            and body["questions"]["pick_model"]["type"] == "choice"
            and body["questions"]["pick_effort"]["type"] == "choice"
        )
        assert set(body["questions"]["pick_model"]["criteria"]) == {HAIKU, NOVA_MICRO}
        assert list(body["questions"]["pick_effort"]["criteria"]) == ["low", "high"]

    def test_openrouter_reports_snapshot_and_cost(self, monkeypatch):
        _mock_httpx(
            monkeypatch, lambda request: _json_response(_route_payload(cost=0.00002))
        )
        result = decide_via_openrouter(
            decision_model="m", state={"ask": "hi"}, questions=_sample_questions()
        )
        assert result.answers is not None
        assert result.answers["pick_model"]["choice"] == HAIKU
        assert (result.input_tokens, result.output_tokens) == (384, 41)
        assert result.cost == 0.00002
        assert result.model == "typesafe/jev-1.13-20260917"

    def test_missing_key_yields_hold_without_network(self, monkeypatch):
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

        def _boom(request):
            raise AssertionError("must not call the network without a key")

        _mock_httpx(monkeypatch, _boom)
        pick, engine, usage, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert usage == (0, 0, None)
        assert detail == "openrouter failed"

    def test_missing_decision_model_skips_openrouter(self, monkeypatch):
        def _boom(request):
            raise AssertionError("no decision model: no call")

        _mock_httpx(monkeypatch, _boom)
        strategy = _strategy(engine=RoutingEngine())
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert usage == (0, 0, None)
        assert detail == "openrouter failed"

    @pytest.mark.parametrize("code", [429, 500, 502, 503, 524, 529])
    def test_retryable_status_retries_once_then_routes(self, monkeypatch, code):
        calls: list = []
        script: list = [_http_error(code)]

        def _fake(request):
            calls.append(request)
            step = script.pop(0) if script else None
            if step is not None:
                return step
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, _ = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 2  # one retry, then routes in 1 RTT
        assert pick is not None and pick.model == HAIKU
        assert engine == "openrouter"

    def test_retry_exhaustion_holds(self, monkeypatch):
        calls: list = []

        def _fake(request):
            calls.append(request)
            return _http_error(503)

        _mock_httpx(monkeypatch, _fake)
        pick, engine, usage, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 2
        assert pick is None
        assert engine == "openrouter"
        assert usage == (0, 0, None)
        assert detail == "openrouter 503"  # last engine plus code

    @pytest.mark.parametrize("code", [400, 401, 402, 403, 404, 413])
    def test_4xx_never_retries(self, monkeypatch, code):
        calls: list = []

        def _fake(request):
            calls.append(request)
            return _http_error(code)

        _mock_httpx(monkeypatch, _fake)
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 1  # the request itself is wrong: hold
        assert pick is None

    def test_timeout_retries_once_then_routes(self, monkeypatch):
        calls: list = []
        script: list = ["timeout"]

        def _fake(request):
            calls.append(request)
            step = script.pop(0) if script else None
            if step == "timeout":
                raise httpx.ReadTimeout("slow engine", request=request)
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 2  # one retry, then routes in 1 RTT
        assert pick is not None and pick.model == HAIKU

    def test_timeout_exhaustion_holds(self, monkeypatch):
        calls: list = []

        def _slow(request):
            calls.append(request)
            raise httpx.ReadTimeout("slow engine", request=request)

        _mock_httpx(monkeypatch, _slow)
        assert (
            decide_via_openrouter(
                decision_model="m", state={}, questions=_sample_questions()
            ).answers
            is None
        )
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 4  # one retry per call site, then hold
        assert pick is None

    def test_url_error_holds_without_retry(self, monkeypatch):
        calls: list = []

        def _boom(request):
            calls.append(request)
            raise httpx.ConnectError("offline", request=request)

        _mock_httpx(monkeypatch, _boom)
        assert (
            decide_via_openrouter(
                decision_model="m", state={}, questions=_sample_questions()
            ).answers
            is None
        )
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 2  # refused connections never retry
        assert pick is None

    def test_wrapped_timeout_error_retries_once(self, monkeypatch):
        calls: list = []
        script: list = ["timeout"]

        def _fake(request):
            calls.append(request)
            step = script.pop(0) if script else None
            if step == "timeout":
                raise httpx.ConnectTimeout("timed out", request=request)
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 2  # one retry, then routes in 1 RTT
        assert pick is not None

    def test_schema_failures_hold_without_retry(self, monkeypatch):
        for payload, expected in (
            ({"model": "m", "usage": {}}, "openrouter invalid body"),
            ({"model": "m", "answers": [], "usage": {}}, "openrouter invalid body"),
            (
                {"model": "m", "answers": {"other": {}}, "usage": {}},
                "openrouter invalid table",
            ),
            (["not", "a", "mapping"], "openrouter invalid body"),
        ):
            calls: list = []

            def _fake(request, body=payload):
                calls.append(request)
                return _json_response(body)

            _mock_httpx(monkeypatch, _fake)
            pick, engine, _, detail = decide(
                _strategy(), current_model=SONNET, side=False, ask="hi"
            )
            assert pick is None
            assert engine == "openrouter"
            assert detail == expected  # the validation detail, never a guess
            assert len(calls) == 1  # schema misses never re-ask

    def test_malformed_table_falls_through_to_next_engine(self, monkeypatch):
        def _fake(request):
            if "openrouter" in str(request.url):
                bad = _answer(HAIKU, {HAIKU: 0.5, NOVA_MICRO: 0.5, SONNET: 0.5})
                return _json_response(_decision_payload(bad))
            return _json_response(_unified_payload(cost=None))

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = _strategy(
            engine=RoutingEngine(decision_model="cheap/decider", local_model="nimble")
        )
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None and pick.model == HAIKU
        assert engine == "local"  # schema-invalid openrouter yields to local

    def test_stale_choice_holds(self, monkeypatch):
        def _fake(request):
            ghost = {HAIKU: 0.5, "ghost/model": 0.5}
            return _json_response(_decision_payload(_answer("ghost/model", ghost)))

        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert detail == "openrouter invalid table"

    def test_threshold_hold_short_circuits_chain(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            urls.append(str(request.url))
            return _json_response(
                _unified_payload(
                    choice=HAIKU,
                    probs={HAIKU: 0.41, NOVA_MICRO: 0.30, SONNET: 0.29},
                )
            )

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = _strategy(
            candidates=_candidates(),
            engine=RoutingEngine(decision_model="cheap/decider", local_model="nimble"),
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None  # ambiguous ask: hold, retry next ask
        assert engine == "openrouter"
        assert usage == (384, 41, pytest.approx(0.000016128))
        assert detail == "confidence 41% < 62%"
        assert urls == [OPENROUTER_DECISIONS_URL]  # local never tried

    def test_first_advertised_level_rejection_holds(self, monkeypatch):
        def _fake(request):
            return _json_response(
                _unified_payload(choice=NOVA_MICRO, probs={HAIKU: 0.1, NOVA_MICRO: 0.9})
            )

        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert detail == f"effort 'low' unsupported by {NOVA_MICRO}"

    def test_picked_candidate_without_levels_holds(self, monkeypatch):
        _mock_httpx(monkeypatch, lambda request: _json_response(_route_payload()))
        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU),
                RoutingCandidate(id=NOVA_MICRO),
            ]
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert detail == f"picked candidate {HAIKU} advertises no levels"

    def test_same_model_pick_enforces_effort_validation(self, monkeypatch):
        def _fake(request):
            return _json_response(
                _unified_payload(choice=NOVA_MICRO, probs={HAIKU: 0.1, NOVA_MICRO: 0.9})
            )

        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, detail = decide(
            _strategy(), current_model=NOVA_MICRO, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert "unsupported" in detail

    def test_registry_orders_openrouter_first(self):
        assert _ENGINE_REGISTRY and _ENGINE_REGISTRY[0][0] == "openrouter"

    def test_decide_defaults_to_main_side(self, monkeypatch):
        def _fake(request):
            body = json.loads(request.content.decode("utf-8"))
            assert body["state"]["side"] is False
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, ask="hi")
        assert pick is not None

    @pytest.mark.parametrize("code", [400, 401, 402, 403, 404, 413])
    def test_4xx_holds_with_engine_and_code_detail(self, monkeypatch, code):
        calls: list = []

        def _fake(request):
            calls.append(request)
            return _http_error(code)

        _mock_httpx(monkeypatch, _fake)
        pick, engine, usage, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 1  # the request itself is wrong: hold
        assert pick is None
        assert engine == "openrouter"
        assert usage == (0, 0, None)
        assert detail == f"openrouter {code}"

    @pytest.mark.parametrize("code", [400, 401, 402, 403, 404, 413])
    def test_local_4xx_holds_with_engine_and_code_detail(self, monkeypatch, code):
        posts: list = []

        def _fake(request):
            posts.append(request)
            return _http_error(code)

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = _strategy(
            engine=RoutingEngine(order=["local"], local_model="nimble")
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert len(posts) == 1  # one decision POST, then hold
        assert pick is None
        assert engine == "local"
        assert detail == f"local {code}"

    def test_500_then_success_posts_twice_and_routes(self, monkeypatch):
        calls: list = []
        script: list = [_http_error(500)]

        def _fake(request):
            calls.append(request)
            step = script.pop(0) if script else None
            if step is not None:
                return step
            return _json_response(
                _route_payload(choice=HAIKU, probs={HAIKU: 0.9, NOVA_MICRO: 0.1})
            )

        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, tier="small", levels=["low"]),
                RoutingCandidate(id=NOVA_MICRO, tier="tiny", levels=["low"]),
            ]
        )
        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, detail = decide(
            strategy, current_model=NOVA_MICRO, side=False, ask="hi"
        )
        assert len(calls) == 2  # initial plus the one retry, then route
        assert pick is not None and pick.model == HAIKU
        assert pick.effort == "low" and pick.effort_confidence is None
        assert engine == "openrouter"
        assert detail == ""

    def test_retryable_exhaustion_falls_to_next_link(self, monkeypatch):
        posts: list = []

        def _fake(request):
            url = str(request.url)
            posts.append(url)
            if "openrouter" in url:
                return _http_error(500)
            return _json_response(_unified_payload(cost=None))

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = _strategy(
            engine=RoutingEngine(decision_model="cheap/decider", local_model="nimble")
        )
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None and pick.model == HAIKU
        assert engine == "local"  # exhausted openrouter yields to local in 1 RTT
        assert posts.count(OPENROUTER_DECISIONS_URL) == 2
        assert posts.count(f"{OLLAMA_DEFAULT_HOST}/v1/systemone") == 1

    def test_schema_invalid_table_holds_with_validation_detail(self, monkeypatch):
        calls: list = []

        def _fake(request):
            calls.append(request)
            bad = _answer(HAIKU, {HAIKU: 0.5, NOVA_MICRO: 0.5, SONNET: 0.5})
            return _json_response(_decision_payload(bad))

        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 1  # a bad table never re-asks
        assert pick is None
        assert engine == "openrouter"
        assert detail == "openrouter invalid table"

    def test_non_json_body_holds_with_validation_detail(self, monkeypatch):
        calls: list = []

        def _fake(request):
            calls.append(request)
            return httpx.Response(200, content=b"not json{{")

        _mock_httpx(monkeypatch, _fake)
        pick, engine, _, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 1  # garbage bytes never re-ask
        assert pick is None
        assert engine == "openrouter"
        assert detail == "openrouter invalid body"

    def test_all_links_refused_pauses_with_both_links_named(self, monkeypatch):
        posts: list = []

        def _fake(request):
            posts.append(request)
            raise _refused_error(request)

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = _strategy(
            engine=RoutingEngine(decision_model="cheap/decider", local_model="nimble")
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"  # last refused link
        assert usage == (0, 0, None)
        assert detail == "paused: all engines unreachable (openrouter, local)"
        assert len(posts) == 2  # one attempt per link, zero retries

    def test_single_link_refused_pauses(self, monkeypatch):
        calls: list = []

        def _fake(request):
            calls.append(request)
            raise _refused_error(request)

        _mock_httpx(monkeypatch, _fake)
        pick, engine, usage, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert usage == (0, 0, None)
        assert detail == "paused: all engines unreachable (openrouter)"
        assert len(calls) == 1

    def test_mixed_failure_holds_without_pause(self, monkeypatch):
        def _fake(request):
            if "openrouter" in str(request.url):
                return _http_error(500)
            raise httpx.ConnectError("daemon down", request=request)

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = _strategy(
            engine=RoutingEngine(decision_model="cheap/decider", local_model="nimble")
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None  # the 500 rules out a pause verdict
        assert engine == "local"
        assert detail == "local unreachable"
        assert not detail.startswith("paused:")

    def test_oversized_ask_posts_truncated_body(self, monkeypatch):
        bodies: list = []

        def _fake(request):
            bodies.append(request.content)
            return _json_response(_route_payload())

        _mock_httpx(monkeypatch, _fake)
        state = {"ask": "x" * 200_000, "directives": "", "side": False}
        result = decide_via_openrouter(
            decision_model="m", state=state, questions=_sample_questions()
        )
        assert result.answers is not None
        assert result.truncated is True
        assert len(bodies) == 1
        assert len(bodies[0]) <= DECISION_BODY_MAX_BYTES  # never sent to 413
        sent = json.loads(bodies[0].decode("utf-8"))
        assert sent["state"]["ask"] != ""  # tightened, not dropped

    def test_normal_body_reports_no_truncation(self, monkeypatch):
        _mock_httpx(monkeypatch, lambda request: _json_response(_route_payload()))
        result = decide_via_openrouter(
            decision_model="m",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_sample_questions(),
        )
        assert result.answers is not None
        assert result.truncated is False

    def test_oversized_criteria_routes_with_marker(self, monkeypatch):
        import strands_code_cli.routing.transports as transports

        posts: list = []

        def _fake(request):
            posts.append(json.loads(request.content.decode("utf-8")))
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[
                RoutingCandidate(
                    id=HAIKU,
                    levels=["low", "high"],
                    criteria="c" * 70_000,
                ),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ]
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None and pick.model == HAIKU
        assert engine == "openrouter"
        assert len(posts[0]["questions"]["pick_model"]["criteria"][HAIKU]) == 500
        assert detail == ""

        baseline_bytes = len(json.dumps(posts[0]).encode("utf-8"))
        monkeypatch.setattr(transports, "DECISION_BODY_MAX_BYTES", baseline_bytes + 100)
        posts.clear()
        pick2, engine2, _, detail2 = decide(
            strategy, current_model=SONNET, side=False, ask="x" * 1500
        )
        assert pick2 is not None and pick2.model == HAIKU
        assert engine2 == "openrouter"
        assert detail2 == TRUNCATION_MARKER  # flagged once, never doubled
        assert len(posts[0]["state"]["ask"]) < 1500

    def test_normal_ask_routes_without_marker(self, monkeypatch):
        _mock_httpx(monkeypatch, lambda request: _json_response(_unified_payload()))
        pick, _, _, detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None
        assert detail == ""
        assert TRUNCATION_MARKER not in detail


class TestLocalEngine:
    @pytest.fixture(autouse=True)
    def _keys(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        monkeypatch.delenv("OLLAMA_API_KEY", raising=False)

    def _dual(self, **engine_kwargs) -> RoutingStrategy:
        engine = RoutingEngine(decision_model="cheap/decider", local_model="nimble")
        for key, value in engine_kwargs.items():
            setattr(engine, key, value)
        return _strategy(engine=engine)

    def _local_payload(self, **usage) -> dict:
        usage.setdefault("cost", None)  # local shape carries no cost
        return _route_payload(**usage)

    def test_openrouter_success_short_circuits_with_no_local_call(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            urls.append(str(request.url))
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        pick, engine, _, _ = decide(
            self._dual(), current_model=SONNET, side=False, ask="hi"
        )
        assert urls == [OPENROUTER_DECISIONS_URL]  # 1-RTT, no local
        assert pick == RoutingPick(
            model=HAIKU,
            effort="low",
            model_confidence=0.85,
            effort_confidence=0.7,
            tie_break=False,
        )
        assert engine == "openrouter"

    def test_openrouter_failure_falls_back_to_local_pick(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            url = str(request.url)
            urls.append(url)
            if "openrouter" in url:
                raise httpx.ConnectError("api down", request=request)
            return _json_response(
                _unified_payload(cost=None, input_tokens=384, output_tokens=41)
            )

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        pick, engine, usage, _ = decide(
            self._dual(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(urls) == 2
        assert urls[0] == OPENROUTER_DECISIONS_URL
        assert urls[1] == f"{OLLAMA_DEFAULT_HOST}/v1/systemone"
        assert pick is not None and pick.model == HAIKU
        assert pick.effort_confidence == 0.7
        assert engine == "local"
        assert usage == (384, 41, None)  # local spend records as None

    def test_offline_dual_strategy_pauses_routing(self, monkeypatch):
        posts: list = []

        def _boom(request):
            if request.content:
                posts.append(request)
            raise httpx.ConnectError("offline", request=request)

        _mock_httpx(monkeypatch, _boom)
        pick, engine, usage, detail = decide(
            self._dual(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"  # last attempted link
        assert usage == (0, 0, None)
        assert detail == "paused: all engines unreachable (openrouter)"
        assert len(posts) == 1  # refused links never retry

    def test_order_local_skips_the_api(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            url = str(request.url)
            urls.append(url)
            assert "openrouter" not in url
            return _json_response(_unified_payload(cost=None))

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = self._dual(order=["local"])
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert len(urls) == 1  # 1-RTT stays local
        assert pick is not None and engine == "local"

    def test_order_local_failure_holds_without_api_call(self, monkeypatch):
        def _boom(request):
            raise httpx.ConnectError("daemon down", request=request)

        _mock_httpx(monkeypatch, _boom)
        strategy = self._dual(order=["local"])
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"

    def test_empty_order_load_yields_none_with_zero_calls(
        self, tmp_path, monkeypatch, capsys
    ):
        global_path = tmp_path / "routing.yaml"
        global_path.write_text(
            "candidates:\n"
            f"  - id: {HAIKU}\n"
            "engine: {order: [], decision_model: cheap/decider}\n",
            encoding="utf-8",
        )

        def _boom(request):
            raise AssertionError("routing off: no engine call")

        _mock_httpx(monkeypatch, _boom)
        assert (
            load_strategy(global_path=global_path, repo_path=tmp_path / "missing.yaml")
            is None
        )
        assert capsys.readouterr().out == ""  # specifically no hold note

    def test_repo_empty_order_shadows_global_on(self, tmp_path):
        repo_path = tmp_path / "repo.yaml"
        repo_path.write_text(
            f"candidates:\n  - id: {HAIKU}\nengine: {{order: []}}\n",
            encoding="utf-8",
        )
        global_path = tmp_path / "global.yaml"
        global_path.write_text(
            "candidates:\n"
            f"  - id: {HAIKU}\n"
            "engine: {order: [openrouter], decision_model: cheap/decider}\n",
            encoding="utf-8",
        )
        assert load_strategy(global_path=global_path, repo_path=repo_path) is None

    def test_missing_local_model_skips_local_layer(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            urls.append(str(request.url))
            raise httpx.ConnectError("api down", request=request)

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(engine=RoutingEngine(decision_model="cheap/decider"))
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"  # local skipped, not failed
        assert urls == [OPENROUTER_DECISIONS_URL]

    def test_no_engine_configured_makes_zero_calls(self, monkeypatch):
        def _boom(request):
            raise AssertionError("no usable engine: no network attempt")

        _mock_httpx(monkeypatch, _boom)
        strategy = _strategy(engine=RoutingEngine())
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert (pick, engine, usage, detail) == (
            None,
            "openrouter",
            (0, 0, None),
            "openrouter failed",
        )

    def test_non_http_base_url_warns_and_uses_default_host(
        self, tmp_path, monkeypatch, caplog
    ):
        path = tmp_path / "routing.yaml"
        path.write_text(
            "candidates:\n"
            f"  - id: {HAIKU}\n"
            "engine: {order: [local], local_model: nimble, "
            "local_base_url: 'ftp://files.local/ollama'}\n",
            encoding="utf-8",
        )
        with caplog.at_level("WARNING", logger="strands_code_cli.routing.strategy"):
            strategy = load_strategy(
                global_path=path, repo_path=tmp_path / "missing.yaml"
            )
        assert strategy is not None
        assert strategy.engine.local_base_url == OLLAMA_DEFAULT_HOST
        assert "http/https only" in caplog.text

    def test_default_host_serves_local_calls(self, monkeypatch):
        seen: dict = {}

        def _fake(request):
            seen["url"] = str(request.url)
            seen["timeout"] = request.extensions["timeout"]["read"]
            return _json_response(_unified_payload(cost=None))

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        strategy = self._dual(order=["local"])
        pick, _, _, _ = decide(strategy, current_model=SONNET, side=False, ask="hi")
        assert pick is not None
        assert seen["url"] == f"{OLLAMA_DEFAULT_HOST}/v1/systemone"
        assert seen["timeout"] == 30

    def test_ollama_posts_systemone_contract(self, monkeypatch):
        seen: dict = {}

        def _fake(request):
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content.decode("utf-8"))
            seen["auth"] = request.headers.get("authorization")
            return _json_response(self._local_payload())

        _mock_httpx(monkeypatch, _fake)
        result = decide_via_ollama(
            local_model="nimble", state={"ask": "hi"}, questions=_sample_questions()
        )
        assert result.answers is not None
        assert result.answers["pick_model"]["choice"] == HAIKU
        assert seen["url"] == f"{OLLAMA_DEFAULT_HOST}/v1/systemone"
        body = seen["body"]
        assert body["model"] == "nimble"
        assert body["keep_alive"] == "5m"
        assert set(body) == {"model", "state", "questions", "keep_alive"}
        assert seen["auth"] is None  # localhost never carries key material

    def test_ollama_usage_comes_from_token_counts(self, monkeypatch):
        def _fake(request):
            return _json_response(
                _unified_payload(input_tokens=90, output_tokens=12, cost=None)
            )

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        result = decide_via_ollama(
            local_model="nimble", state={}, questions=_sample_questions()
        )
        assert (result.input_tokens, result.output_tokens) == (90, 12)
        assert result.cost is None
        _, _, usage, _ = decide(
            self._dual(order=["local"]), current_model=SONNET, side=False, ask="hi"
        )
        assert usage == (90, 12, None)  # single 1-RTT local call, still costless

    def test_proxied_host_carries_bearer_key_over_https_only(self, monkeypatch):
        monkeypatch.setenv("OLLAMA_API_KEY", "proxy-secret")
        seen: list[dict] = []

        def _fake(request):
            seen.append(
                {
                    "url": str(request.url),
                    "auth": request.headers.get("authorization"),
                }
            )
            return _json_response(self._local_payload())

        _mock_httpx(monkeypatch, _fake)
        result_https = decide_via_ollama(
            local_model="nimble",
            local_base_url="https://gpu-box.example:11434",
            state={},
            questions=_sample_questions(),
        )
        assert result_https.answers is not None
        assert seen[0]["url"] == "https://gpu-box.example:11434/v1/systemone"
        assert seen[0]["auth"] == "Bearer " + "proxy-secret"

        result_http = decide_via_ollama(
            local_model="nimble",
            local_base_url="http://gpu-box.example:11434",
            state={},
            questions=_sample_questions(),
        )
        assert result_http.answers is not None
        assert seen[1]["auth"] is None

    def test_invalid_base_url_at_call_time_fails_soft(self, monkeypatch):
        def _boom(request):
            raise AssertionError("invalid base URL: no call")

        _mock_httpx(monkeypatch, _boom)
        strategy = self._dual(order=["local"], local_base_url="gopher://daemon.local/")
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"

    def test_local_stale_choice_holds(self, monkeypatch):
        near_miss = HAIKU + "x"  # one char off: must NOT fuzzy-match

        def _fake(request):
            table = {HAIKU: 0.2, near_miss: 0.8}
            return _json_response(_decision_payload(_answer(near_miss, table)))

        _mock_httpx(monkeypatch, _with_preflight(_fake))
        pick, engine, _, _ = decide(
            self._dual(order=["local"]), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"

    def test_registry_orders_local_second(self):
        assert [name for name, _ in _ENGINE_REGISTRY] == [
            "openrouter",
            "local",
            "native",
            "decisions_api",
            "llm",
        ]

    def test_engine_result_defaults_to_zero_usage(self):
        assert EngineResult(answers=None) == EngineResult(
            answers=None, input_tokens=0, output_tokens=0, cost=None, model=None
        )

    def test_ready_daemon_attempts_local_link(self, monkeypatch):
        gets: list[str] = []
        posts: list[str] = []

        def _fake(request):
            posts.append(str(request.url))
            return _json_response(_unified_payload(cost=None))

        def _recording(request):
            if str(request.url).endswith(("/api/version", "/api/tags")):
                gets.append(str(request.url))
            return _with_preflight(_fake)(request)

        _mock_httpx(monkeypatch, _recording)
        pick, engine, _, detail = decide(
            self._dual(order=["local"]), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None and pick.model == HAIKU
        assert engine == "local"
        assert detail == ""
        assert len(gets) == 2  # version plus tags, once per ask
        assert posts == [f"{OLLAMA_DEFAULT_HOST}/v1/systemone"]

    def test_old_daemon_skips_local_link_with_zero_posts(self, monkeypatch):
        gets: list[str] = []

        def _boom(request):
            raise AssertionError("unready daemon: no decision POST")

        def _recording(request):
            gets.append(str(request.url))
            return _with_preflight(_boom, version="0.34.0")(request)

        _mock_httpx(monkeypatch, _recording)
        pick, engine, usage, detail = decide(
            self._dual(order=["local"]), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"
        assert usage == (0, 0, None)
        assert detail == "local unready (daemon version or tag not ready)"
        assert gets == [f"{OLLAMA_DEFAULT_HOST}/api/version"]  # tags never asked

    def test_missing_tag_skips_local_link_with_zero_posts(self, monkeypatch):
        def _boom(request):
            raise AssertionError("tag missing: no decision POST")

        _mock_httpx(monkeypatch, _with_preflight(_boom, tags=("other-model:1b",)))
        pick, engine, usage, detail = decide(
            self._dual(order=["local"]), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"
        assert usage == (0, 0, None)
        assert detail == "local unready (daemon version or tag not ready)"

    def test_clef_tag_needs_point_release(self, monkeypatch):
        def _boom(request):
            raise AssertionError("preflight only: no decision POST")

        _mock_httpx(
            monkeypatch,
            _with_preflight(_boom, version="0.35.0", tags=("clef", "nimble")),
        )
        base = OLLAMA_DEFAULT_HOST
        assert local_engine_ready(base, "clef") is False  # 0.35.0 < 0.35.1
        assert local_engine_ready(base, "nimble") is True  # floor is 0.35
        _mock_httpx(
            monkeypatch,
            _with_preflight(_boom, version="0.35.1", tags=("clef", "clef-flash")),
        )
        assert local_engine_ready(base, "clef") is True
        assert local_engine_ready(base, "clef-flash") is True

    @pytest.mark.parametrize(
        "version,ready",
        [
            ("0.35", True),  # exactly the floor
            ("0.35.0", True),
            ("0.40.3", True),
            ("1.2.3", True),
            ("0.34.9", False),  # just below the floor
            ("0.34", False),
            ("", False),
            ("abc", False),  # unparseable fails closed
            ("0.x.1", False),
        ],
    )
    def test_version_floor_boundaries(self, monkeypatch, version, ready):
        def _boom(request):
            raise AssertionError("preflight only: no decision POST")

        _mock_httpx(monkeypatch, _with_preflight(_boom, version=version))
        assert local_engine_ready(OLLAMA_DEFAULT_HOST, "nimble") is ready

    @pytest.mark.parametrize(
        "payload",
        [
            {"version": "0.40.3", "models": "nimble"},  # models not a list
            {"version": "0.40.3", "models": [{"digest": "abc"}]},  # no names
            {"version": "0.40.3", "models": [{"name": 42}]},  # name not a str
        ],
    )
    def test_malformed_tags_shape_is_unready(self, monkeypatch, payload):
        def _fake(request):
            if str(request.url).endswith("/api/version"):
                return _json_response({"version": "0.40.3"})
            if str(request.url).endswith("/api/tags"):
                return _json_response(payload)
            raise AssertionError("preflight only: no decision POST")

        _mock_httpx(monkeypatch, _fake)
        assert local_engine_ready(OLLAMA_DEFAULT_HOST, "nimble") is False

    def test_missing_version_key_is_unready(self, monkeypatch):
        _mock_httpx(monkeypatch, lambda request: _json_response({"models": []}))
        assert local_engine_ready(OLLAMA_DEFAULT_HOST, "nimble") is False

    def test_latest_suffixed_daemon_name_matches(self, monkeypatch):
        def _boom(request):
            raise AssertionError("preflight only: no decision POST")

        _mock_httpx(monkeypatch, _with_preflight(_boom, tags=("nimble:latest",)))
        base = OLLAMA_DEFAULT_HOST
        assert local_engine_ready(base, "nimble") is True
        assert local_engine_ready(base, "nimble:latest") is True  # exact too
        assert local_engine_ready(base, "nimble:9b") is False  # no fuzzy tag

    def test_refused_preflight_returns_false_and_never_raises(self, monkeypatch):
        calls: list = []

        def _refused(request):
            calls.append(request)
            raise _refused_error(request)

        _mock_httpx(monkeypatch, _refused)
        assert local_engine_ready(OLLAMA_DEFAULT_HOST, "nimble") is False
        pick, engine, _, detail = decide(
            self._dual(order=["local"]), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None  # the hook holds; nothing raised to it
        assert engine == "local"
        assert detail == "local unready (daemon version or tag not ready)"
        assert all(
            str(call.url).endswith("/api/version") for call in calls
        )  # zero POSTs

    def test_empty_base_or_tag_is_unready_without_network(self, monkeypatch):
        def _boom(request):
            raise AssertionError("empty input: no preflight attempt")

        _mock_httpx(monkeypatch, _boom)
        assert local_engine_ready("", "nimble") is False
        assert local_engine_ready(OLLAMA_DEFAULT_HOST, "") is False

    def test_none_base_probes_the_default_daemon(self, monkeypatch):
        import strands_code_cli.routing.validate as routing_validate_mod

        gets: list = []

        def _fake_get(url, headers):
            gets.append(url)
            if url.endswith("/api/version"):
                return {"version": "0.40.3"}
            return {"models": [{"name": "nimble"}]}

        monkeypatch.setattr(routing_validate_mod, "_preflight_get", _fake_get)
        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        assert local_engine_ready(None, "nimble") is True
        assert gets[0] == f"{OLLAMA_DEFAULT_HOST}/api/version"

    def test_native_engine_ready_is_key_presence_only(self, monkeypatch):
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        assert native_engine_ready() is True
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        assert native_engine_ready() is False

    def test_ollama_transport_truncates_to_cap(self, monkeypatch):
        bodies: list = []

        def _fake(request):
            bodies.append(request.content)
            return _json_response(self._local_payload())

        _mock_httpx(monkeypatch, _fake)
        state = {"ask": "x" * 200_000, "directives": "", "side": False}
        result = decide_via_ollama(
            local_model="nimble", state=state, questions=_sample_questions()
        )
        assert result.answers is not None
        assert result.truncated is True
        assert len(bodies) == 1
        assert len(bodies[0]) <= DECISION_BODY_MAX_BYTES  # local cap honored


def _assert_native_calls(seen: list[dict[str, Any]]) -> None:
    assert len(seen) == 1
    call = seen[0]
    assert (
        call["url"] == TYPESAFE_DECISIONS_URL == "https://api.typesafe.ai/v1/systemone"
    )
    assert call["body"]["model"] == NATIVE_PIN and isinstance(
        call["body"]["state"], str
    )
    assert json.loads(call["body"]["state"]) == {
        "ask": "hi",
        "directives": "trivial asks go cheap",
        "side": False,
    }
    assert call["auth"] == "Bearer " + "test-native-key" and call["timeout"] == 10
    assert (
        "Cheap small model for trivial asks"
        in call["body"]["questions"]["pick_model"]["instructions"]
    )
    assert call["body"]["questions"]["pick_model"]["criteria"] == {
        HAIKU: None,
        NOVA_MICRO: None,
    }
    assert set(call["body"]["questions"]) == {"pick_model", "pick_effort"}


class TestNativeEngine:
    @pytest.fixture(autouse=True)
    def _keys(self, monkeypatch):
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def test_native_success_routes_with_computed_spend(self, monkeypatch):
        seen: list = []

        def _fake(request):
            seen.append(
                {
                    "url": str(request.url),
                    "body": json.loads(request.content.decode("utf-8")),
                    "auth": request.headers.get("authorization"),
                    "timeout": request.extensions["timeout"]["read"],
                }
            )
            return _json_response(_native_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            engine=RoutingEngine(order=["native"], native_model=NATIVE_PIN)
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        _assert_native_calls(seen)
        assert pick == RoutingPick(
            model=HAIKU,
            effort="low",
            model_confidence=0.85,
            effort_confidence=0.7,
            tie_break=False,
        )
        assert engine == "native"
        assert usage[0] == 384 and usage[1] == 41
        assert usage[2] is not None
        assert usage[2] == pytest.approx(384 * TYPESAFE_INPUT_USD_PER_MTOK / 1_000_000)
        assert detail == ""
        line = format_routed_line(
            model=pick.model,
            effort=pick.effort,
            model_confidence=pick.model_confidence,
            effort_confidence=pick.effort_confidence,
            tie_break=pick.tie_break,
            prev_model=SONNET,
            ask="hi",
        )
        assert "Routed" in line and HAIKU in line
        assert "(low)" in line and "85%" in line and "70%" in line
        assert "~$" in line and "/ask vs" in line

    def test_native_transport_reports_snapshot_and_computed_cost(self, monkeypatch):
        _mock_httpx(monkeypatch, lambda request: _json_response(_native_payload()))
        result = decide_via_typesafe(
            native_model=NATIVE_PIN,
            state={"ask": "hi"},
            questions=_sample_questions(),
        )
        assert result.answers is not None
        assert result.answers["pick_model"]["choice"] == HAIKU
        assert (result.input_tokens, result.output_tokens) == (384, 41)
        assert result.cost == 384 * TYPESAFE_INPUT_USD_PER_MTOK / 1_000_000
        assert result.model == "jev-1.13.0"

    @pytest.mark.parametrize(
        "order,expected",
        [
            (["openrouter", "local"], ["openrouter", "local"]),
            (["local"], ["local"]),
            (["decisions_api"], ["decisions_api"]),
            (["llm"], ["llm"]),
            ([], []),
        ],
    )
    def test_order_drives_chain_verbatim(self, monkeypatch, order, expected):
        import strands_code_cli.routing.validate as routing_validate_mod

        monkeypatch.setattr(
            routing_validate_mod, "local_engine_ready", lambda *args: True
        )
        strategy = _strategy(
            engine=RoutingEngine(
                order=list(order),
                decision_model="cheap/decider",
                local_model="nimble",
                llm_model="openai/gpt-4o-mini",
            )
        )
        assert [name for name, _ in _chain_for(strategy)] == expected

    def test_native_first_attempts_native_before_openrouter(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            url = str(request.url)
            urls.append(url)
            if url == TYPESAFE_DECISIONS_URL:
                return _http_error(400)
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            engine=RoutingEngine(
                order=["native", "openrouter"],
                decision_model="cheap/decider",
                native_model=NATIVE_PIN,
            )
        )
        assert [name for name, _ in _chain_for(strategy)] == [
            "native",
            "openrouter",
        ]
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert urls[0] == TYPESAFE_DECISIONS_URL
        assert OPENROUTER_DECISIONS_URL in urls[1:]
        assert pick is not None and pick.model == HAIKU
        assert engine == "openrouter"

    def test_openrouter_first_never_touches_native(self, monkeypatch):
        urls: list[str] = []

        def _fake(request):
            urls.append(str(request.url))
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            engine=RoutingEngine(
                order=["openrouter", "native"],
                decision_model="cheap/decider",
                native_model=NATIVE_PIN,
            )
        )
        assert [name for name, _ in _chain_for(strategy)] == [
            "openrouter",
            "native",
        ]
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert urls and all(url != TYPESAFE_DECISIONS_URL for url in urls)
        assert pick is not None and pick.model == HAIKU
        assert engine == "openrouter"

    def test_empty_order_disables_cleanly_without_off_failed(self):
        strategy = _strategy(engine=RoutingEngine(order=[]))
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert (pick, engine, usage, detail) == (
            None,
            "off",
            (0, 0, None),
            "routing disabled by config",
        )
        lone = _strategy(
            candidates=_candidates()[:1],
            engine=RoutingEngine(order=[]),
        )
        assert decide(lone, current_model=SONNET, side=False, ask="hi") == (
            None,
            "off",
            (0, 0, None),
            "routing disabled by config",
        )

    def test_openrouter_skip_note_when_key_missing(self, monkeypatch):
        from strands_code_cli.routing.strategy import chain_skip_notes

        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        strategy = _strategy(
            engine=RoutingEngine(order=["openrouter", "local"], decision_model="c/d")
        )
        assert (
            "openrouter engine skipped: OPENROUTER_API_KEY not set"
            in chain_skip_notes(strategy)
        )

    def test_uncertain_and_effort_hold_preserve_paid_usage(self, monkeypatch):
        from types import SimpleNamespace

        from strands.decisions import Uncertain

        import strands_code_cli.routing.core as routing_mod
        from strands_code_cli.routing.transports import decision_result_to_engine_result

        dec_res = SimpleNamespace(
            answers={"pick_model": Uncertain(reason="ambiguous")},
            usage={"inputTokens": 120, "outputTokens": 8},
            metadata=SimpleNamespace(
                model_id="openai/gpt-4o-mini", probabilities=None, confidence=None
            ),
        )
        eng_res = decision_result_to_engine_result(
            dec_res, raw_questions={"pick_model": {}}, cost=0.0012, truncated=False
        )
        assert (eng_res.input_tokens, eng_res.output_tokens, eng_res.cost) == (
            120,
            8,
            0.0012,
        )
        monkeypatch.setattr(
            routing_mod, "decide_via_decisions_api", lambda **_kw: eng_res
        )
        monkeypatch.setenv("JEV_API_KEY", "test-jev")
        strat = _strategy(engine=RoutingEngine(order=["decisions_api"]))
        pick, engine, usage, detail = decide(
            strat, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None and engine == "decisions_api" and "uncertain" in detail
        assert usage == (120, 8, pytest.approx(0.0012))

        calls = {"n": 0}

        def _call2_fail_fake(request):
            calls["n"] += 1
            if calls["n"] == 1:
                return _json_response(
                    _unified_payload(input_tokens=200, output_tokens=10, cost=0.0020)
                )
            return _http_error(400)

        _mock_httpx(monkeypatch, _call2_fail_fake)
        or_strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high", "turbo"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            engine=RoutingEngine(order=["openrouter"], decision_model="cheap/decider"),
        )
        pick2, engine2, usage2, _ = decide(
            or_strat, current_model=SONNET, side=False, ask="hi"
        )
        assert pick2 is None and engine2 == "openrouter"
        assert usage2 == (200, 10, pytest.approx(0.0020))


class TestNativeFaults:
    @pytest.fixture(autouse=True)
    def _keys(self, monkeypatch):
        monkeypatch.setenv("TYPESAFE_API_KEY", "test-native-key")
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def _native_only(self) -> RoutingStrategy:
        return _strategy(
            engine=RoutingEngine(order=["native"], native_model=NATIVE_PIN)
        )

    @pytest.mark.parametrize("code", [400, 401, 403, 422])
    def test_native_4xx_holds_with_zero_retry(self, monkeypatch, code):
        posts: list = []

        def _fake(request):
            posts.append(request)
            return _http_error(code)

        _mock_httpx(monkeypatch, _fake)
        pick, engine, usage, detail = decide(
            self._native_only(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(posts) == 1
        assert pick is None
        assert engine == "native"
        assert usage == (0, 0, None)
        assert detail == f"native {code}"

    @pytest.mark.parametrize("code", [429, 529, 500, 502, 503, 524])
    def test_native_retryable_retries_once(self, monkeypatch, code):
        posts: list = []

        def _fake(request):
            posts.append(request)
            return _http_error(code)

        _mock_httpx(monkeypatch, _fake)
        result = decide_via_typesafe(
            native_model=NATIVE_PIN,
            state={"ask": "hi"},
            questions=_sample_questions(),
        )
        assert len(posts) == 2
        assert result.answers is None

    def test_native_timeout_retries_once(self, monkeypatch):
        posts: list = []

        def _fake(request):
            posts.append(request)
            raise httpx.ReadTimeout("timed out", request=request)

        _mock_httpx(monkeypatch, _fake)
        result = decide_via_typesafe(
            native_model=NATIVE_PIN,
            state={"ask": "hi"},
            questions=_sample_questions(),
        )
        assert len(posts) == 2
        assert result.answers is None

    @pytest.mark.parametrize("fault", ["429", "timeout"])
    def test_native_retry_exhaustion_falls_to_next_link(self, monkeypatch, fault):
        posts: list = []

        def _fake(request):
            if str(request.url) == TYPESAFE_DECISIONS_URL:
                posts.append(request)
                if fault == "timeout":
                    raise httpx.ReadTimeout("timed out", request=request)
                return _http_error(429)
            return _json_response(_effort_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=_candidates()[:1],  # effort call only: one chain pass
            engine=RoutingEngine(
                order=["native", "openrouter"],
                decision_model="cheap/decider",
                native_model=NATIVE_PIN,
            ),
        )
        pick, engine, _, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert len(posts) == 2  # one retry, then the next link
        assert pick is not None and pick.model == HAIKU
        assert engine == "openrouter"

    def test_native_timeout_holds_then_next_call_succeeds(self, monkeypatch):
        def _timeout(request):
            raise httpx.ReadTimeout("timed out", request=request)

        _mock_httpx(monkeypatch, _timeout)
        pick, engine, usage, detail = decide(
            self._native_only(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "native"
        assert usage == (0, 0, None)
        assert detail == "native timeout"

        def _serve(request):
            return _json_response(_native_unified_payload())

        _mock_httpx(monkeypatch, _serve)
        pick, engine, _, detail = decide(
            self._native_only(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None and pick.model == HAIKU
        assert engine == "native"
        assert detail == ""

    def test_keyless_native_skips_with_one_note(self, monkeypatch):
        def _boom(request):
            raise AssertionError("keyless native must never attempt")

        _mock_httpx(monkeypatch, _boom)
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
        strategy = self._native_only()
        state = build_decision_state(ask="hi", directives="d", side=False)
        assert _typesafe_attempt(strategy, state, _sample_questions()) is None
        assert chain_skip_notes(strategy) == [
            "native engine skipped: TYPESAFE_API_KEY not set"
        ]
        unlisted = _strategy(
            engine=RoutingEngine(
                decision_model="cheap/decider", native_model=NATIVE_PIN
            )
        )
        assert chain_skip_notes(unlisted) == []  # legacy order: no native
        unconfigured = _strategy(engine=RoutingEngine(order=["native"]))
        assert _typesafe_attempt(unconfigured, state, _sample_questions()) is None
        assert chain_skip_notes(unconfigured) == []  # no model: silent

    def test_keyed_native_routes_with_no_skip_note(self, monkeypatch):
        def _serve(request):
            return _json_response(_native_unified_payload())

        _mock_httpx(monkeypatch, _serve)
        assert chain_skip_notes(self._native_only()) == []
        pick, engine, _, _ = decide(
            self._native_only(), current_model=SONNET, side=False, ask="hi"
        )
        assert pick is not None and pick.model == HAIKU
        assert engine == "native"

    def test_native_verdict_cost_is_exact_input_rate_math(self, monkeypatch):
        _mock_httpx(
            monkeypatch,
            lambda request: _json_response(
                _native_payload(input_tokens=1_000_000, output_tokens=7)
            ),
        )
        result = decide_via_typesafe(
            native_model=NATIVE_PIN,
            state={"ask": "hi"},
            questions=_sample_questions(),
        )
        assert result.cost is not None
        assert result.cost == pytest.approx(0.042)

    def test_decision_model_for_names_native_model(self):
        strategy = self._native_only()
        assert decision_model_for(strategy, "native") == NATIVE_PIN


class TestDecisionsAPIAndLLMEngines:
    def test_decisions_api_gates_and_emits_skip_note_when_keyless(self, monkeypatch):
        from strands_code_cli.routing.strategy import route_status_text
        from strands_code_cli.routing.transports import DECISIONS_API_DEFAULT_MODEL
        from strands_code_cli.routing.validate import decisions_api_engine_ready

        monkeypatch.delenv("JEV_API_KEY", raising=False)
        assert decisions_api_engine_ready() is False
        strategy = _strategy(engine=RoutingEngine(order=["decisions_api"]))
        assert chain_skip_notes(strategy) == [
            "decisions_api engine skipped: JEV_API_KEY not set"
        ]
        assert (
            decision_model_for(strategy, "decisions_api") == DECISIONS_API_DEFAULT_MODEL
        )
        status = route_status_text(RoutingState("on"), strategy)
        assert "decisions_api (~typesafe/jev-latest)" in status

        monkeypatch.setenv("JEV_API_KEY", "jev-secret")
        assert decisions_api_engine_ready() is True
        assert chain_skip_notes(strategy) == []

        def _low_conf(request):
            return _json_response(
                {
                    "code": 0,
                    "data": {
                        "result": {
                            "answers": {
                                "pick_model": {
                                    "type": "choice",
                                    "choice": HAIKU,
                                    "probabilities": {HAIKU: 0.55, NOVA_MICRO: 0.45},
                                    "confidence": 0.55,
                                },
                                "pick_effort": {
                                    "type": "choice",
                                    "choice": "low",
                                    "probabilities": {"low": 0.7, "high": 0.3},
                                    "confidence": 0.7,
                                },
                            },
                            "usage": {"input_tokens": 20, "output_tokens": 5},
                        }
                    },
                }
            )

        _mock_httpx(monkeypatch, _low_conf)
        pick, eng, _usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None and eng == "decisions_api"
        assert "confidence 55% < 62%" in detail

    def test_llm_engine_bypasses_gate_and_uncertain_holds_without_fallback(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod
        from strands_code_cli.routing.strategy import route_status_text

        strategy = _strategy(
            engine=RoutingEngine(
                order=["llm", "openrouter"],
                llm_model="openai/gpt-4o-mini",
                decision_model="c/d",
            )
        )
        assert decision_model_for(strategy, "llm") == "openai/gpt-4o-mini"
        status = route_status_text(RoutingState("on"), strategy)
        assert "llm (openai/gpt-4o-mini), openrouter (c/d)" in status

        monkeypatch.setattr(
            routing_mod,
            "decide_via_llm",
            lambda **_kw: EngineResult(
                answers={"pick_model": {"type": "llm_choice", "choice": HAIKU}}
                if "pick_model" in _kw["questions"]
                else {"pick_effort": {"type": "llm_choice", "choice": "low"}},
                input_tokens=40,
                output_tokens=10,
                cost=0.0005,
                model="openai/gpt-4o-mini",
            ),
        )
        pick, eng, usage, _ = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert (
            pick
            == RoutingPick(
                model=HAIKU,
                effort="low",
                model_confidence=None,
                effort_confidence=None,
                tie_break=False,
            )
            and eng == "llm"
            and usage == (80, 20, pytest.approx(0.001))
        )

        # Uncertain halts immediately without falling back to openrouter
        monkeypatch.setattr(
            routing_mod,
            "decide_via_llm",
            lambda **_kw: EngineResult(answers=None, uncertain=True, error="uncertain"),
        )
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(AssertionError("must not fall back")),
        )
        held_pick, held_eng, _, held_detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert (
            held_pick is None and held_eng == "llm" and held_detail == "llm uncertain"
        )

        # System One engines reject non-choice llm_choice payloads
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: EngineResult(
                answers={"pick_model": {"type": "llm_choice", "choice": HAIKU}}
            ),
        )
        bad_pick, bad_eng, _, bad_detail = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert (
            bad_pick is None
            and bad_eng == "openrouter"
            and "invalid table" in bad_detail
        )


class TestRoutedEffort:
    @pytest.fixture(autouse=True)
    def _key(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def test_apply_switch_forwards_effort_to_resolve(self, monkeypatch):
        from types import SimpleNamespace

        import strands_harness.models as harness_models

        from strands_code_cli.model.resolve import apply_switch

        calls: list = []

        def _fake_resolve(*args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace()

        monkeypatch.setattr(harness_models, "resolve_model", _fake_resolve)
        agent = SimpleNamespace()
        _model, resolved = apply_switch(agent, HAIKU, effort="high")
        assert resolved == HAIKU
        assert calls == [
            (
                (HAIKU, HAIKU),
                {"caching": True, "caching_explicit": False, "effort": "high"},
            )
        ]

    def test_apply_switch_without_effort_calls_two_args(self, monkeypatch):
        from types import SimpleNamespace

        import strands_harness.models as harness_models

        from strands_code_cli.model.resolve import apply_switch

        calls: list = []

        def _fake_resolve(*args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace()

        monkeypatch.setattr(harness_models, "resolve_model", _fake_resolve)
        apply_switch(SimpleNamespace(), HAIKU)
        assert calls == [((HAIKU, HAIKU), {"caching": True, "caching_explicit": False})]

    def test_validate_accepts_listed_level_on_reasoning_candidate(self):
        pick = RoutingPick(model=HAIKU, effort="high")
        assert validate_routed_effort(pick, _candidates()) is True

    def test_validate_rejects_unlisted_level(self):
        pick = RoutingPick(model=HAIKU, effort="max")
        assert validate_routed_effort(pick, _candidates()) is False

    def test_validate_rejects_listed_level_on_incapable_candidate(self):
        # nova-micro advertises "low" but supports no thinking: mismatch
        # holds current, never coerces the level.
        pick = RoutingPick(model=NOVA_MICRO, effort="low")
        assert validate_routed_effort(pick, _candidates()) is False

    def test_validate_accepts_auto_and_off_without_advertised_levels(self):
        # SONNET advertises no levels, so any string effort passes the
        # levels gate; auto/off need no thinking support either.
        for effort in ("auto", "off"):
            pick = RoutingPick(model=SONNET, effort=effort)
            assert validate_routed_effort(pick, _candidates()) is True

    def test_validate_rejects_unknown_model(self):
        pick = RoutingPick(model="ghost/1", effort="low")
        assert validate_routed_effort(pick, _candidates()) is False

    def test_validate_holds_unsupported_openai_mantle_and_gemma_efforts(self):
        candidates = [
            RoutingCandidate(id="openai/o3"),
            RoutingCandidate(id="openai/gpt-5.1"),
            RoutingCandidate(id="openai/gpt-5-pro"),
            RoutingCandidate(id="openai/gpt-5.2"),
            RoutingCandidate(id="openai/gpt-4o"),
            RoutingCandidate(id="bedrock-mantle/openai.gpt-oss-120b"),
            RoutingCandidate(id="bedrock-mantle/openai.gpt-6.2-sol"),
            RoutingCandidate(id="bedrock-mantle/google.gemma-4-31b-it"),
        ]
        rejected = [
            ("openai/o3", "minimal"),
            ("openai/o3", "xhigh"),
            ("openai/o3", "none"),
            ("openai/o3", "max"),
            ("openai/gpt-5.1", "minimal"),
            ("openai/gpt-5.1", "xhigh"),
            ("openai/gpt-5-pro", "low"),
            ("openai/gpt-5.2", "max"),
            ("openai/gpt-4o", "high"),
            ("bedrock-mantle/openai.gpt-oss-120b", "minimal"),
            ("bedrock-mantle/openai.gpt-oss-120b", "xhigh"),
            ("bedrock-mantle/openai.gpt-oss-120b", "none"),
            ("bedrock-mantle/openai.gpt-6.2-sol", "minimal"),
            ("bedrock-mantle/openai.gpt-6.2-sol", "max"),
            ("bedrock-mantle/google.gemma-4-31b-it", "medium"),
            ("bedrock-mantle/google.gemma-4-31b-it", "low"),
        ]
        for model_id, effort in rejected:
            pick = RoutingPick(model=model_id, effort=effort)
            assert validate_routed_effort(pick, candidates) is False, (model_id, effort)
            assert pick.effort == effort  # never mutates/coerces Pick.effort

        accepted = [
            ("openai/o3", "low"),
            ("openai/o3", "off"),
            ("openai/o3", "auto"),
            ("openai/gpt-5.1", "none"),
            ("openai/gpt-5-pro", "medium"),
            ("openai/gpt-5.2", "xhigh"),
            ("openai/gpt-4o", "off"),
            ("bedrock-mantle/openai.gpt-oss-120b", "high"),
            ("bedrock-mantle/openai.gpt-oss-120b", "off"),
            ("bedrock-mantle/openai.gpt-6.2-sol", "xhigh"),
            ("bedrock-mantle/google.gemma-4-31b-it", "high"),
            ("bedrock-mantle/google.gemma-4-31b-it", "none"),
            ("bedrock-mantle/google.gemma-4-31b-it", "off"),
            ("bedrock-mantle/google.gemma-4-31b-it", "auto"),
        ]
        for model_id, effort in accepted:
            pick = RoutingPick(model=model_id, effort=effort)
            assert validate_routed_effort(pick, candidates) is True, (model_id, effort)

    def test_validate_holds_unsupported_bedrock_google_and_anthropic_efforts(self):
        candidates = [
            RoutingCandidate(id="bedrock/amazon.nova-2-lite-v1:0"),
            RoutingCandidate(id="bedrock/openai.gpt-oss-120b"),
            RoutingCandidate(id="google/gemini-2.5-pro"),
            RoutingCandidate(id="google/gemini-3-flash-preview"),
            RoutingCandidate(id="anthropic/claude-sonnet-4-6"),
        ]
        rejected = [
            ("bedrock/amazon.nova-2-lite-v1:0", "xhigh"),
            ("bedrock/openai.gpt-oss-120b", "max"),
            ("google/gemini-2.5-pro", "minimal"),
            ("google/gemini-2.5-pro", "xhigh"),
            ("anthropic/claude-sonnet-4-6", "minimal"),
        ]
        for model_id, effort in rejected:
            pick = RoutingPick(model=model_id, effort=effort)
            assert validate_routed_effort(pick, candidates) is False, (model_id, effort)
            assert pick.effort == effort

        accepted = [
            ("bedrock/amazon.nova-2-lite-v1:0", "high"),
            ("bedrock/openai.gpt-oss-120b", "high"),
            ("google/gemini-2.5-pro", "high"),
            ("google/gemini-3-flash-preview", "minimal"),
            ("anthropic/claude-sonnet-4-6", "max"),
        ]
        for model_id, effort in accepted:
            pick = RoutingPick(model=model_id, effort=effort)
            assert validate_routed_effort(pick, candidates) is True, (model_id, effort)

    def test_apply_model_action_without_effort_resolves_as_before(self, monkeypatch):
        from types import SimpleNamespace

        import strands_harness.models as harness_models

        import strands_code_cli.loop.history as loop_mod

        real_resolve = harness_models.resolve_model
        calls: list = []

        def _spy_resolve(*args, **kwargs):
            calls.append((args, kwargs))
            return real_resolve(*args, **kwargs)

        monkeypatch.setattr(harness_models, "resolve_model", _spy_resolve)
        agent = SimpleNamespace(messages=[])
        resolved_id, _reply = loop_mod.apply_model_action(
            agent, HAIKU, turn_running=False, current_model=NOVA_MICRO
        )
        assert resolved_id is not None
        assert calls and all("effort" not in kwargs for _, kwargs in calls)

    def test_sequential_calls_run_model_then_effort(self, monkeypatch):
        bodies: list = []

        def _fake(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        pick, _, usage, _ = decide(
            _strategy(), current_model=SONNET, side=False, ask="hi"
        )
        assert len(bodies) == 1  # single 1-RTT POST when all levels are canonical
        first = bodies[0]
        assert set(first["questions"]) == {"pick_model", "pick_effort"}
        assert list(first["questions"]["pick_effort"]["criteria"]) == ["low", "high"]
        assert pick is not None
        assert pick.effort == "low"
        assert pick.effort_confidence == 0.7
        assert usage[0] == 384
        assert usage[1] == 41

    def test_custom_level_falls_back_to_call_2(self, monkeypatch):
        bodies: list = []

        def _fake(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            if _wants_effort_only(request):
                return _json_response(_effort_payload())
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        custom_strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high", "turbo"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ]
        )
        pick2, _, usage2, _ = decide(
            custom_strat, current_model=SONNET, side=False, ask="hi"
        )
        assert len(bodies) == 2
        assert set(bodies[0]["questions"]) == {"pick_model", "pick_effort"}
        assert set(bodies[1]["questions"]) == {"pick_effort"}
        assert bodies[1]["state"] == bodies[0]["state"]
        assert set(bodies[1]["questions"]["pick_effort"]["criteria"]) == {
            "low",
            "high",
            "turbo",
        }
        assert pick2 is not None
        assert pick2.effort == "low"
        assert usage2[0] == 384 + 384
        assert usage2[1] == 41 + 41

    def test_effort_scoped_to_picked_model_levels_only(self, monkeypatch):
        other = "other/model"
        bodies: list = []

        def _fake(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            return _json_response(
                _unified_payload(
                    choice=HAIKU,
                    probs={HAIKU: 0.9, other: 0.1},
                    effort="medium",
                    effort_probs={"low": 0.1, "medium": 0.5, "high": 0.3, "max": 0.1},
                )
            )

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
                RoutingCandidate(id=other, levels=["medium", "max"]),
            ]
        )
        pick, _, _, _ = decide(strategy, current_model=SONNET, side=False, ask="hi")
        assert len(bodies) == 1
        assert list(bodies[0]["questions"]["pick_effort"]["criteria"]) == [
            "low",
            "medium",
            "high",
            "max",
        ]
        assert pick is not None and pick.model == HAIKU
        # Renormalized onto HAIKU.levels (["low", "high"]): 0.3 / (0.1 + 0.3) = 0.75
        assert pick.effort == "high"
        assert pick.effort_confidence == pytest.approx(0.75)

    def test_weak_effort_read_still_routes(self, monkeypatch):
        # Only the model confidence gates (D-16): a 51% effort top-1
        # routes with the top level named on the line.
        def _fake(request: httpx.Request) -> httpx.Response:
            return _json_response(
                _unified_payload(effort="low", effort_probs={"low": 0.51, "high": 0.49})
            )

        _mock_httpx(monkeypatch, _fake)
        pick, _, _, _ = decide(_strategy(), current_model=SONNET, side=False, ask="hi")
        assert pick is not None
        assert (pick.effort, pick.effort_confidence) == ("low", 0.51)
        line = format_routed_line(
            model=pick.model,
            effort=pick.effort,
            model_confidence=pick.model_confidence,
            effort_confidence=pick.effort_confidence,
            tie_break=pick.tie_break,
            prev_model=SONNET,
            ask="hi",
        )
        assert "(low)" in line and "85%" in line and "51%" in line
        assert "~$" in line and "/ask vs" in line

    def test_effort_outside_levels_holds_via_validation(self, monkeypatch):
        # Zero overlap on picked candidate's levels triggers Call 2; when
        # Call 2 returns an unsupported top level, validate_routed_effort holds.
        def _fake(request: httpx.Request) -> httpx.Response:
            if _wants_effort_only(request):
                return _json_response(
                    _effort_payload("max", {"low": 0.15, "max": 0.85})
                )
            return _json_response(
                _unified_payload(
                    choice=HAIKU,
                    probs={HAIKU: 0.85, NOVA_MICRO: 0.15},
                    effort="max",
                    effort_probs={"low": 0.0, "high": 0.0, "max": 1.0},
                )
            )

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low", "max"]),
            ]
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert usage == (768, 82, pytest.approx(0.000032256))
        assert detail == f"effort 'max' unsupported by {HAIKU}"

    def test_single_level_pick_skips_effort_call(self, monkeypatch):
        calls: list = []

        def _fake(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return _json_response(_route_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ]
        )
        pick, _, usage, _ = decide(strategy, current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 1  # degenerate choice: no effort question
        assert pick is not None
        assert (pick.effort, pick.effort_confidence) == ("high", None)
        assert usage == (384, 41, 0.000016128)  # call-1 totals only

    def test_failed_effort_call_holds(self, monkeypatch):
        def _fake(request: httpx.Request) -> httpx.Response:
            if _wants_effort_only(request):
                return _json_response(_route_payload())  # no pick_effort key
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high", "turbo"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ]
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None  # no level to route: hold, never guess
        assert engine == "openrouter"
        assert usage == (384, 41, pytest.approx(0.000016128))
        assert detail == "openrouter invalid table"

    def test_cost_absent_effort_keeps_call_1_spend(self, monkeypatch):
        def _fake(request: httpx.Request) -> httpx.Response:
            if _wants_effort_only(request):
                return _json_response(_effort_payload(cost=None))
            return _json_response(_unified_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high", "turbo"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ]
        )
        pick, _, usage, _ = decide(strategy, current_model=SONNET, side=False, ask="hi")
        assert pick is not None
        assert usage == (768, 82, 0.000016128)  # None side adds $0, never None


class TestSingleCandidateFastPath:
    def test_single_candidate_asks_effort_only(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        bodies: list = []

        def _fake(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            return _json_response(_effort_payload())

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])],
            engine=RoutingEngine(decision_model="cheap/decider", local_model="nimble"),
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert len(bodies) == 1  # the effort question only, never a model call
        assert set(bodies[0]["questions"]) == {"pick_effort"}
        assert set(bodies[0]["questions"]["pick_effort"]["criteria"]) == {
            "low",
            "high",
        }
        assert pick == RoutingPick(
            model=HAIKU,
            effort="low",
            model_confidence=None,
            effort_confidence=0.7,
            tie_break=False,
        )
        assert engine == "openrouter"
        assert usage == (384, 41, 0.000016128)  # call-2-only, never zero
        assert usage != (0, 0, None)
        assert detail == ""

    def test_single_candidate_without_levels_holds_with_no_call(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

        def _boom(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no levels to pass: no engine call")

        _mock_httpx(monkeypatch, _boom)
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU)],
            engine=RoutingEngine(decision_model="cheap/decider"),
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None  # a one-option choice is invalid: hold
        assert engine == "none"
        assert usage == (0, 0, None)
        assert detail == "only candidate advertises no levels"

    def test_single_candidate_with_empty_levels_holds_with_no_call(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

        def _boom(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no levels to pass: no engine call")

        _mock_httpx(monkeypatch, _boom)
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=[])],
            engine=RoutingEngine(decision_model="cheap/decider"),
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "none"
        assert detail == "only candidate advertises no levels"

    def test_single_candidate_with_rejected_first_level_holds(self, monkeypatch):
        # Fully degenerate: the lone level rides through with no
        # decision call, then validation holds it.
        def _boom(request: httpx.Request) -> httpx.Response:
            raise AssertionError("degenerate path must not call any engine")

        _mock_httpx(monkeypatch, _boom)
        strategy = _strategy(
            candidates=[RoutingCandidate(id=NOVA_MICRO, levels=["low"])],
            engine=RoutingEngine(decision_model="cheap/decider"),
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "none"
        assert detail == f"effort 'low' unsupported by {NOVA_MICRO}"

    def test_lone_single_level_routes_with_no_call(self, monkeypatch):
        # Fully degenerate exception to the one-POST rule: a lone
        # single-level candidate has no choice at either stage, and a
        # one-option question violates the 2-26 floor — so the lone
        # level rides through with no decision call.
        def _boom(request: httpx.Request) -> httpx.Response:
            raise AssertionError("degenerate path must not call any engine")

        _mock_httpx(monkeypatch, _boom)
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["high"])],
            engine=RoutingEngine(decision_model="cheap/decider"),
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick == RoutingPick(
            model=HAIKU,
            effort="high",
            model_confidence=None,
            effort_confidence=None,
            tie_break=False,
        )
        assert engine == "none"
        assert usage == (0, 0, None)
        assert detail == ""

    def test_single_candidate_with_rejected_decided_level_holds(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        calls: list = []

        def _fake(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return _json_response(_effort_payload("max", {"low": 0.15, "max": 0.85}))

        _mock_httpx(monkeypatch, _fake)
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])],
            engine=RoutingEngine(decision_model="cheap/decider"),
        )
        pick, engine, _, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 1
        assert pick is None
        assert engine == "openrouter"
        assert detail == f"effort 'max' unsupported by {HAIKU}"

    def test_hook_prints_routed_line_with_effort_usage(self, monkeypatch, capsys):
        from types import SimpleNamespace

        import strands_code_cli.loop.routing_hook as loop_mod
        import strands_code_cli.routing.strategy as routing_strategy_mod

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

        _mock_httpx(monkeypatch, lambda request: _json_response(_effort_payload()))
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])],
        )
        monkeypatch.setattr(
            routing_strategy_mod, "load_strategy", lambda **kw: strategy
        )
        events: list = []
        model = loop_mod._route_pre_turn(
            SimpleNamespace(),
            current_model=HAIKU,  # same-model no-op: no switch, still a line
            ask_text="fix the typo",
            rich=None,
            index=None,
            session_id="s",
            stash_path=None,
            routing=RoutingState(initial="on"),
            routing_events=events,
        )
        assert model == HAIKU
        assert events == [
            {
                "ask": 1,
                "side": False,
                "model": HAIKU,
                "effort": "low",
                "model_confidence": None,
                "effort_confidence": 0.7,
                "tie_break": False,
                "engine": "openrouter",
                "decision_engine": "openrouter",
                "input_tokens": 384,
                "output_tokens": 41,
                "decision_cost": 0.000016128,
                "held": False,
                "decision_model": "cheap/decider",
            }
        ]
        shown = " ".join(capsys.readouterr().out.split())
        assert f"Routed → {HAIKU} (low): model n/a, effort 70%" in shown


class TestLiveEngines:
    def test_stub_server_systemone_decision_routes(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        seen: dict = {}
        canned = _unified_payload(
            input_tokens=90,
            output_tokens=12,
            cost=None,
            model="nimble",
        )

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.setdefault("gets", []).append(self.path)
                if self.path == "/api/version":
                    payload: dict = {"version": "0.40.3"}
                elif self.path == "/api/tags":
                    payload = {"models": [{"name": "stub-model"}]}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                seen["path"] = self.path
                seen.setdefault("bodies", []).append(
                    json.loads(self.rfile.read(length).decode("utf-8"))
                )
                body = json.dumps(canned).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            strategy = _strategy(
                candidates=_candidates()[:2],
                engine=RoutingEngine(
                    order=["local"],
                    local_model="stub-model",
                    local_base_url=f"http://127.0.0.1:{port}",
                ),
            )
            pick, engine, usage, _ = decide(
                strategy, current_model=SONNET, side=False, ask="hi"
            )
        finally:
            server.shutdown()
            thread.join(timeout=10)
            server.server_close()
        assert pick == RoutingPick(
            model=HAIKU,
            effort="low",
            model_confidence=0.85,
            effort_confidence=0.7,
            tie_break=False,
        )
        assert engine == "local" and usage == (90, 12, None)
        assert (
            seen["path"] == "/v1/systemone"
            and seen["gets"] == ["/api/version", "/api/tags"]
            and len(seen["bodies"]) == 1
        )
        body = seen["bodies"][0]
        assert (
            body["model"] == "stub-model"
            and body["keep_alive"] == "5m"
            and set(body["state"]) == {"ask", "directives", "side"}
        )
        assert body["questions"]["pick_model"]["type"] == "choice" and set(
            body["questions"]["pick_effort"]["criteria"]
        ) == {"low", "high"}

    @pytest.mark.integration
    def test_openrouter_live_decision_returns_typed_table(self):
        import os

        if not os.environ.get("OPENROUTER_API_KEY"):
            pytest.skip("OPENROUTER_API_KEY not set")
        # Pinned id re-verified against the live decisions catalog at
        # 08-05 calibration (2026-10-12: 19 entries, no drift).
        decision_model = "typesafe/jev-1.13"
        candidates = [
            RoutingCandidate(id="live/a"),
            RoutingCandidate(id="live/b"),
        ]
        state = build_decision_state(
            ask="live probe", directives="live probe", side=False
        )
        questions = {
            "pick_model": build_model_question(
                candidates=candidates, directives="live probe"
            )
        }
        result = decide_via_openrouter(
            decision_model=decision_model, state=state, questions=questions
        )
        # Present-but-rejecting endpoints fail here, never skip: a
        # set key with a failing call is contract drift, not absence.
        assert result.answers is not None, (
            f"live decision call failed ({result.error}) — check key, "
            "quota, and network"
        )
        answer = validate_choice_answer(result.answers.get("pick_model"), candidates)
        assert answer is not None, "live answer failed typed validation"
        probs = answer["probabilities"]
        assert abs(sum(probs.values()) - 1.0) < 1e-6
        assert result.model, "live response logged no serving snapshot"
        assert result.model.startswith(decision_model), result.model
        assert result.cost is not None and result.cost > 0, (
            "live decision reported no positive cost"
        )

    @pytest.mark.integration
    def test_typesafe_live_decision_returns_typed_table_with_computed_spend(
        self,
    ):
        import os

        if not os.environ.get("TYPESAFE_API_KEY"):
            pytest.skip("TYPESAFE_API_KEY not set")
        # Pinned full-semver id verified live at 09-RESEARCH time
        # (minor-only and prefixed forms 400).
        native_model = "jev-1.13.0"
        candidates = [
            RoutingCandidate(id="live/a"),
            RoutingCandidate(id="live/b"),
        ]
        state = build_decision_state(
            ask="live probe", directives="live probe", side=False
        )
        questions = {
            "pick_model": build_model_question(
                candidates=candidates, directives="live probe"
            )
        }
        result = decide_via_typesafe(
            native_model=native_model, state=state, questions=questions
        )
        # Present-but-rejecting endpoints fail here, never skip: a
        # set key with a failing call is contract drift, not absence.
        assert result.answers is not None, (
            f"live native decision call failed ({result.error}) — check key, "
            "quota, and network"
        )
        answer = validate_choice_answer(result.answers.get("pick_model"), candidates)
        assert answer is not None, "live answer failed typed validation"
        probs = answer["probabilities"]
        assert abs(sum(probs.values()) - 1.0) < 1e-6
        assert result.model, "live response logged no serving snapshot"
        assert result.model.startswith("jev-1.13"), result.model
        assert result.input_tokens > 0, "live response reported no input tokens"
        assert result.cost == (
            result.input_tokens * TYPESAFE_INPUT_USD_PER_MTOK / 1_000_000
        )
        assert result.cost == result.input_tokens * 0.042 / 1_000_000

    @pytest.mark.integration
    def test_typesafe_live_usage_triple_folds_computed_spend(self):
        import os

        if not os.environ.get("TYPESAFE_API_KEY"):
            pytest.skip("TYPESAFE_API_KEY not set")
        # Single candidate with levels (D-15): exactly one native
        # effort call, routed ungated, so usage is call-2-only and
        # the spend identity holds deterministically.
        strategy = _strategy(
            candidates=[RoutingCandidate(id="live/solo", levels=["auto", "off"])],
            engine=RoutingEngine(order=["native"], native_model="jev-1.13.0"),
        )
        pick, engine, usage, detail = decide(
            strategy, current_model="live/solo", side=False, ask="live probe"
        )
        assert pick is not None, (
            f"live native effort read failed ({detail}) — check key, quota, and network"
        )
        assert engine == "native"
        in_tok, _out_tok, cost = usage
        assert in_tok > 0, "live verdict folded no input tokens"
        assert cost == in_tok * TYPESAFE_INPUT_USD_PER_MTOK / 1_000_000
        assert cost == in_tok * 0.042 / 1_000_000

    @staticmethod
    def _resolve_ollama_test_model(names: list[str]) -> str:
        import os

        wanted = os.environ.get("OLLAMA_TEST_MODEL")
        if wanted:
            assert wanted in names, (
                f"OLLAMA_TEST_MODEL {wanted} not pulled (daemon has {sorted(names)})"
            )
            return wanted
        if any(name == "nimble" or name.startswith("nimble:") for name in names):
            return "nimble"
        if "tev1:0.8b" in names:
            return "tev1:0.8b"
        pytest.skip("no decision model pulled in the daemon")

    @pytest.mark.integration
    def test_ollama_live_daemon_decision_returns_typed_table(self):
        import os
        import urllib.request

        base = os.environ.get("OLLAMA_HOST") or OLLAMA_DEFAULT_HOST
        try:
            with urllib.request.urlopen(
                urllib.request.Request(
                    f"{base.rstrip('/')}/api/tags",
                    headers={"User-Agent": "strands-code"},
                ),
                timeout=10,
            ) as response:
                tags = json.loads(response.read().decode("utf-8"))
        except Exception:
            pytest.skip(f"Ollama daemon unreachable at {base}")
        names = [
            model.get("name")
            for model in tags.get("models", [])
            if isinstance(model, dict) and model.get("name")
        ]
        model = self._resolve_ollama_test_model(names)
        candidates = [RoutingCandidate(id="live/a"), RoutingCandidate(id="live/b")]
        state = build_decision_state(
            ask="live probe", directives="live probe", side=False
        )
        questions = {
            "pick_model": build_model_question(
                candidates=candidates,
                directives="live probe",
            )
        }
        result = decide_via_ollama(
            local_model=model, state=state, questions=questions, timeout=120
        )
        assert result.answers is not None, (
            f"live Ollama decision failed on {model} ({result.error})"
        )
        answer = validate_choice_answer(result.answers.get("pick_model"), candidates)
        assert answer is not None, "live answer failed typed validation"
        assert abs(sum(answer["probabilities"].values()) - 1.0) < 1e-6
        assert result.model and result.cost is None

    @pytest.mark.integration
    def test_decisions_api_live_decision_returns_typed_table(self):
        import os

        if not os.environ.get("JEV_API_KEY"):
            pytest.skip("JEV_API_KEY not set")
        candidates = [
            RoutingCandidate(id="live/a"),
            RoutingCandidate(id="live/b"),
        ]
        state = build_decision_state(
            ask="live probe", directives="live probe", side=False
        )
        questions = {
            "pick_model": build_model_question(
                candidates=candidates, directives="live probe"
            )
        }
        result = decide_via_decisions_api(
            model_id="~typesafe/jev-latest", state=state, questions=questions
        )
        assert result.answers is not None, (
            f"live decisionapi.net call failed ({result.error}) — check JEV_API_KEY, "
            "account balance, and network"
        )
        answer = validate_choice_answer(result.answers.get("pick_model"), candidates)
        assert answer is not None, "live answer failed typed validation"
        probs = answer["probabilities"]
        assert abs(sum(probs.values()) - 1.0) <= 1e-6 + len(probs) * 5e-5
        assert result.input_tokens > 0, "live response reported no input tokens"
        assert result.cost is None

    @pytest.mark.integration
    def test_llm_live_decision_routes_or_holds_uncertain(self):
        llm_model = _pick_live_llm_model()
        if llm_model is None:
            pytest.skip("no direct LLM credential set for live LLMDecisionModel probe")
        candidates = [
            RoutingCandidate(id="live/a", criteria="Short trivial asks"),
            RoutingCandidate(id="live/b", criteria="Complex architectural refactors"),
        ]
        state = build_decision_state(
            ask="live probe", directives="Short trivial asks use live/a", side=False
        )
        questions = {
            "pick_model": build_model_question(
                candidates=candidates, directives="Short trivial asks use live/a"
            )
        }
        result = decide_via_llm(llm_model=llm_model, state=state, questions=questions)
        assert result.error is None or result.uncertain, (
            f"live LLMDecisionModel call failed on {llm_model} ({result.error})"
        )
        if result.uncertain:
            assert result.answers is None
        else:
            assert result.answers is not None
            pick = result.answers.get("pick_model")
            assert isinstance(pick, dict) and pick.get("type") == "llm_choice"
            assert pick.get("choice") in {c.id for c in candidates}
        assert result.input_tokens >= 0


class TestPhase192NyquistRouting:
    def test_single_candidate_effort_hold_and_empty_chain_fallback(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        single = RoutingStrategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])],
            directives="x",
            engine=RoutingEngine(order=["openrouter"], decision_model="cheap/decider"),
        )
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **kw: EngineResult(
                answers=None, input_tokens=40, output_tokens=5, cost=0.0005
            ),
        )
        res = decide(single, current_model=NOVA_MICRO, side=False, ask="hi")
        assert res[:3] == (None, "openrouter", (40, 5, 0.0005))

        multi = RoutingStrategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            directives="x",
            engine=RoutingEngine(order=["openrouter"], decision_model="cheap/decider"),
        )
        monkeypatch.setattr(routing_mod, "_chain_for", lambda s: [])
        assert decide(multi, current_model=SONNET, side=False, ask="hi") == (
            None,
            "openrouter",
            (0, 0, None),
            "openrouter failed",
        )

    def test_effort_supported_by_target_defensive_fallbacks(self, monkeypatch):
        import sys

        import strands_harness.models as hm

        from strands_code_cli.routing.core import _effort_supported_by_target

        monkeypatch.setattr(hm, "_split_provider", None)
        assert (
            _effort_supported_by_target("anthropic/claude-sonnet-5-5", "high") is True
        )

        monkeypatch.setattr(hm, "_model_levels", None)
        assert (
            _effort_supported_by_target("anthropic/claude-sonnet-5-5", "high") is True
        )

        assert _effort_supported_by_target("meta/muse-spark-1.3", "high") is True

        monkeypatch.setitem(sys.modules, "strands_harness.models", None)
        assert (
            _effort_supported_by_target("anthropic/claude-sonnet-5-5", "high") is True
        )


class TestPhase27OpenRouterKeylessSkip:
    def test_keyless_openrouter_preserves_prior_native_503_detail(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-key")
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_mod,
            "decide_via_typesafe",
            lambda **_kw: EngineResult(answers=None, error="HTTP 503"),
        )
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("keyless openrouter must not call transport")
            ),
        )
        strategy = _strategy(
            engine=RoutingEngine(
                order=["native", "openrouter"],
                native_model="jev-1.13.0",
                decision_model="cheap/decider",
            )
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "native"
        assert usage == (0, 0, None)
        assert detail == "native 503"

    def test_keyless_openrouter_preserves_prior_local_unready_detail(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod
        import strands_code_cli.routing.validate as validate_mod

        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.setattr(validate_mod, "local_engine_ready", lambda b, t: False)
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("keyless openrouter must not call transport")
            ),
        )
        strategy = _strategy(
            engine=RoutingEngine(
                order=["local", "openrouter"],
                local_model="nimble",
                decision_model="cheap/decider",
            )
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "local"
        assert usage == (0, 0, None)
        assert detail == "local unready (daemon version or tag not ready)"

    def test_single_candidate_keyless_openrouter_preserves_prior_native_503_detail(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-key")
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_mod,
            "decide_via_typesafe",
            lambda **_kw: EngineResult(answers=None, error="HTTP 503"),
        )
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("keyless openrouter must not call transport")
            ),
        )
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])],
            engine=RoutingEngine(
                order=["native", "openrouter"],
                native_model="jev-1.13.0",
                decision_model="cheap/decider",
            ),
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "native"
        assert usage == (0, 0, None)
        assert detail == "native 503"

    def test_single_engine_openrouter_keyless_reports_openrouter_failed(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("keyless openrouter must not call transport")
            ),
        )
        strategy = _strategy(
            engine=RoutingEngine(
                order=["openrouter"],
                decision_model="cheap/decider",
            )
        )
        pick, engine, usage, detail = decide(
            strategy, current_model=SONNET, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert usage == (0, 0, None)
        assert detail == "openrouter failed"


class TestPhase27UnconditionalEffortValidation:
    def test_single_candidate_one_level_rejects_unsupported_effort_on_current_model(
        self,
    ):
        strategy = _strategy(
            candidates=[RoutingCandidate(id=NOVA_MICRO, levels=["low"])]
        )
        pick, engine, _, detail = decide(
            strategy, current_model=NOVA_MICRO, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "none"
        assert detail == f"effort 'low' unsupported by {NOVA_MICRO}"

    def test_single_candidate_multi_level_rejects_unsupported_effort_on_current_model(
        self, monkeypatch
    ):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        _mock_httpx(
            monkeypatch,
            lambda _req: _json_response(
                _effort_payload("max", {"low": 0.1, "max": 0.9})
            ),
        )
        strategy = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])]
        )
        pick, engine, _, detail = decide(
            strategy, current_model=HAIKU, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert detail == f"effort 'max' unsupported by {HAIKU}"

    def test_multi_candidate_rejects_unsupported_effort_on_current_model(
        self, monkeypatch
    ):
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        _mock_httpx(
            monkeypatch,
            lambda _req: _json_response(
                _unified_payload(choice=NOVA_MICRO, probs={HAIKU: 0.1, NOVA_MICRO: 0.9})
            ),
        )
        pick, engine, _, detail = decide(
            _strategy(), current_model=NOVA_MICRO, side=False, ask="hi"
        )
        assert pick is None
        assert engine == "openrouter"
        assert detail == f"effort 'low' unsupported by {NOVA_MICRO}"


class TestPhase28MetaEffortAndHardPreFilter:
    def test_meta_effort_validation_rejects_bogus_and_accepts_muse_levels(self):
        from strands_code_cli.routing.core import _effort_supported_by_target

        meta_id = "meta/muse-spark-1.3"
        assert _effort_supported_by_target(meta_id, "bogus") is False
        assert (
            validate_routed_effort(
                RoutingPick(model=meta_id, effort="bogus"),
                [RoutingCandidate(id=meta_id, levels=["low", "bogus"])],
            )
            is False
        )
        for lvl in ("minimal", "low", "medium", "high", "xhigh", "max"):
            assert _effort_supported_by_target(meta_id, lvl) is True
            assert (
                validate_routed_effort(
                    RoutingPick(model=meta_id, effort=lvl),
                    [RoutingCandidate(id=meta_id, levels=[lvl])],
                )
                is True
            )

    def test_user_effort_levels_override_governs_validation_and_defaults(
        self, monkeypatch
    ):
        import strands_code_cli.model.model_capabilities as caps
        from strands_code_cli.model.model_capabilities import CapabilityOverride
        from strands_code_cli.routing.core import default_levels_for_model

        monkeypatch.setattr(
            caps,
            "active_overrides",
            lambda: [
                CapabilityOverride(
                    name_contains="claude-sonnet-4-6",
                    effort_levels=("low", "high"),
                )
            ],
        )
        assert default_levels_for_model(SONNET) == ["low", "high"]
        cands = [RoutingCandidate(id=SONNET, levels=["low", "medium", "high"])]
        assert (
            validate_routed_effort(RoutingPick(model=SONNET, effort="medium"), cands)
            is False
        )
        assert (
            validate_routed_effort(RoutingPick(model=SONNET, effort="high"), cands)
            is True
        )

    def test_decide_prefilter_modality_one_or_zero_survivors(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod
        from strands_code_cli.routing.core import RoutingTurnSignals

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        text_only = "litellm/openrouter/meta-llama/llama-3.3-70b-instruct"
        muse = "meta/muse-spark-1.3"
        seen_questions: list[dict[str, Any]] = []

        def _fake_openrouter(*, questions, **_kw):
            seen_questions.append(dict(questions))
            return EngineResult(
                answers={
                    "pick_effort": _answer("high", {"low": 0.2, "high": 0.8}, 0.8),
                },
                input_tokens=10,
                output_tokens=2,
                cost=0.0001,
                model="cheap/decider",
            )

        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _fake_openrouter)
        one_left = _strategy(
            candidates=[
                RoutingCandidate(id=text_only, levels=["off"]),
                RoutingCandidate(id=muse, levels=["low", "high"]),
            ]
        )
        pick, engine, _, _ = decide(
            one_left,
            current_model=text_only,
            side=False,
            ask="describe image",
            signals=RoutingTurnSignals(needs_images=True),
        )
        assert pick is not None and pick.model == muse and pick.effort == "high"
        assert engine == "openrouter"
        assert len(seen_questions) == 1 and list(seen_questions[0]) == ["pick_effort"]

        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("0-survivor hold must not call any engine")
            ),
        )
        hold_doc, eng_doc, usage_doc, det_doc = decide(
            one_left,
            current_model=text_only,
            side=False,
            ask="read pdf",
            signals=RoutingTurnSignals(needs_documents=True),
        )
        assert hold_doc is None and eng_doc == "filter" and usage_doc == (0, 0, None)
        assert det_doc == "no candidate supports document attachments"

        hold_img, eng_img, _, det_img = decide(
            _strategy(candidates=[RoutingCandidate(id=text_only, levels=["off"])]),
            current_model=text_only,
            side=False,
            ask="see png",
            signals=RoutingTurnSignals(needs_images=True),
        )
        assert hold_img is None and eng_img == "filter"
        assert det_img == "no candidate supports image attachments"

    def test_decide_prefilter_context_window_threshold_and_fail_open(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod
        from strands_code_cli.routing.core import RoutingTurnSignals

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        gpt4o = "openai/gpt-4o"
        unknown = "litellm/custom/unknown-window"
        windows = {gpt4o: 128_000, HAIKU: 200_000, unknown: None}
        monkeypatch.setattr(routing_mod, "window_for", lambda cid: windows.get(cid))

        seen_choices: list[list[str]] = []

        def _fake_openrouter(*, questions, **_kw):
            if "pick_model" in questions:
                seen_choices.append(list(questions["pick_model"]["criteria"]))
                return EngineResult(
                    answers={
                        "pick_model": _answer(HAIKU, {HAIKU: 0.9, gpt4o: 0.1}, 0.9)
                    },
                    input_tokens=5,
                    output_tokens=1,
                    cost=0.0001,
                    model="cheap/decider",
                )
            return EngineResult(
                answers={"pick_effort": _answer("low", {"low": 0.9, "high": 0.1}, 0.9)},
                input_tokens=5,
                output_tokens=1,
                cost=0.0001,
                model="cheap/decider",
            )

        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _fake_openrouter)
        two = _strategy(
            candidates=[
                RoutingCandidate(id=gpt4o, levels=["off"]),
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
            ]
        )
        # Just below 80% of 128k (102,400) keeps both candidates.
        decide(
            two,
            current_model=HAIKU,
            side=False,
            ask="hi",
            signals=RoutingTurnSignals(estimated_tokens=102_399),
        )
        assert seen_choices == [[gpt4o, HAIKU]]

        # At 80% of 128k (102,400) gpt-4o is excluded, leaving 1 survivor (no pick_model).
        seen_choices.clear()
        pick_one, _, _, _ = decide(
            two,
            current_model=gpt4o,
            side=False,
            ask="hi",
            signals=RoutingTurnSignals(estimated_tokens=102_400),
        )
        assert pick_one is not None and pick_one.model == HAIKU
        assert seen_choices == []

        # Unknown window fails open even for huge token counts.
        with_unknown = _strategy(
            candidates=[
                RoutingCandidate(id=gpt4o, levels=["off"]),
                RoutingCandidate(id=unknown, levels=["off"]),
            ]
        )
        pick_unk, _, _, _ = decide(
            with_unknown,
            current_model=gpt4o,
            side=False,
            ask="hi",
            signals=RoutingTurnSignals(estimated_tokens=500_000),
        )
        assert pick_unk is not None and pick_unk.model == unknown

        # Both excluded at 80% of 200k (160,000) -> zero-survivor hold with 0 engine calls.
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("0-survivor context hold must not call engine")
            ),
        )
        hold, eng, usage, detail = decide(
            two,
            current_model=HAIKU,
            side=False,
            ask="hi",
            signals=RoutingTurnSignals(estimated_tokens=160_000),
        )
        assert hold is None and eng == "filter" and usage == (0, 0, None)
        assert detail == "no candidate fits ~160k token context"

    def test_decide_partial_filtering_multi_reason_hold_and_off_precedence(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod
        from strands_code_cli.routing.core import RoutingTurnSignals

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        text_only = "litellm/openrouter/meta-llama/llama-3.3-70b-instruct"
        muse = "meta/muse-spark-1.3"
        seen_choices: list[list[str]] = []

        def _fake_openrouter(*, questions, **_kw):
            if "pick_model" in questions:
                seen_choices.append(list(questions["pick_model"]["criteria"]))
                return EngineResult(
                    answers={
                        "pick_model": _answer(HAIKU, {HAIKU: 0.7, muse: 0.3}, 0.7)
                    },
                    input_tokens=5,
                    output_tokens=1,
                    cost=0.0001,
                    model="cheap/decider",
                )
            return EngineResult(
                answers={"pick_effort": _answer("low", {"low": 0.9, "high": 0.1}, 0.9)},
                input_tokens=5,
                output_tokens=1,
                cost=0.0001,
                model="cheap/decider",
            )

        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _fake_openrouter)
        three = _strategy(
            candidates=[
                RoutingCandidate(id=text_only, levels=["off"]),
                RoutingCandidate(id=muse, levels=["low", "high"]),
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
            ]
        )
        pick, engine, _, _ = decide(
            three,
            current_model=text_only,
            side=False,
            ask="describe image",
            signals=RoutingTurnSignals(needs_images=True),
        )
        assert pick is not None and pick.model == HAIKU and engine == "openrouter"
        assert seen_choices == [[muse, HAIKU]]

        # Multi-reason zero-survivor hold combines all distinct exclusion reasons.
        monkeypatch.setattr(
            routing_mod, "window_for", lambda cid: 10_000 if cid == HAIKU else None
        )
        monkeypatch.setattr(
            routing_mod,
            "decide_via_openrouter",
            lambda **_kw: (_ for _ in ()).throw(
                AssertionError("0-survivor hold must not call engine")
            ),
        )
        hold, eng, _, det = decide(
            three,
            current_model=HAIKU,
            side=False,
            ask="see png and pdf",
            signals=RoutingTurnSignals(
                needs_images=True, needs_documents=True, estimated_tokens=10_000
            ),
        )
        assert hold is None and eng == "filter"
        assert det == (
            "no candidate supports image attachments; "
            "no candidate supports document attachments; "
            "no candidate fits ~10k token context"
        )

        # Tiny overflow floors at ~1k; disabled routing returns "off" before filtering.
        monkeypatch.setattr(routing_mod, "window_for", lambda _cid: 100)
        hold_tiny, eng_tiny, _, det_tiny = decide(
            _strategy(candidates=[RoutingCandidate(id=HAIKU, levels=["low"])]),
            current_model=HAIKU,
            side=False,
            ask="hi",
            signals=RoutingTurnSignals(estimated_tokens=100),
        )
        assert hold_tiny is None and eng_tiny == "filter"
        assert det_tiny == "no candidate fits ~1k token context"

        off_strategy = _strategy(
            candidates=[RoutingCandidate(id=text_only, levels=["off"])],
            engine=RoutingEngine(order=[]),
        )
        hold_off, eng_off, _, _ = decide(
            off_strategy,
            current_model=text_only,
            side=False,
            ask="see png",
            signals=RoutingTurnSignals(needs_images=True),
        )
        assert hold_off is None and eng_off == "off"

    def test_meta_none_and_non_chat_and_override_no_thinking(self, monkeypatch):
        import strands_code_cli.model.model_capabilities as caps
        from strands_code_cli.model.model_capabilities import CapabilityOverride
        from strands_code_cli.routing.core import _effort_supported_by_target

        assert _effort_supported_by_target("meta/muse-spark-1.3", "none") is False
        assert _effort_supported_by_target("meta/llama-3-8b", "high") is False
        assert _effort_supported_by_target("meta/llama-3-8b", "off") is True

        monkeypatch.setattr(
            caps,
            "active_overrides",
            lambda: [
                CapabilityOverride(
                    name_contains="claude-sonnet-4-6",
                    effort_levels=("low", "high"),
                )
            ],
        )
        assert _effort_supported_by_target(SONNET, "auto") is True
        assert _effort_supported_by_target(SONNET, "off") is True
        assert _effort_supported_by_target(SONNET, "medium") is False


def _pick_live_llm_model() -> str | None:
    import os

    if os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"):
        return "google/gemini-3.8-flash"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai/gpt-6.2-sol"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic/claude-haiku-4-5"
    if os.environ.get("MODEL_API_KEY") or os.environ.get("META_API_KEY"):
        return "meta/muse-spark-1.3-contributor"
    return None


class TestPhase29SaarEconomicsAndEscalationState:
    def test_is_warm_prefix_cache_ttl_and_token_boundaries(self):
        from strands_code_cli.routing.questions import (
            WARM_CACHE_MIN_TOKENS,
            WARM_CACHE_TTL_SECONDS,
            is_warm_prefix_cache,
        )

        assert WARM_CACHE_TTL_SECONDS == 300.0
        assert WARM_CACHE_MIN_TOKENS == 4096
        assert is_warm_prefix_cache(None, 10_000, now=1000.0) is False
        assert is_warm_prefix_cache(True, 10_000, now=1000.0) is False  # type: ignore[arg-type]
        assert is_warm_prefix_cache(990.0, 4095, now=1000.0) is False
        assert is_warm_prefix_cache(700.0, 4096, now=1000.0) is True
        assert is_warm_prefix_cache(699.999, 4096, now=1000.0) is False
        assert is_warm_prefix_cache(1000.1, 4096, now=1000.0) is False

    def test_route_cost_delta_cold_vs_warm_history(self, monkeypatch):
        import strands_code_cli.cost.cost_context as cost_context
        from strands_code_cli.routing.questions import route_cost_delta

        rates = {
            HAIKU: (1.0, 0.1, 1.25, 5.0),
            SONNET: (3.0, 0.3, 3.75, 15.0),
        }
        monkeypatch.setattr(
            cost_context,
            "price_for",
            lambda mid, _r=None: (rates[mid][0], rates[mid][3]),
        )
        monkeypatch.setattr(
            cost_context, "cache_prices_for", lambda mid, _r=None: rates.get(mid)
        )

        cold = route_cost_delta(
            SONNET, HAIKU, "fix typo", context_tokens=60_000, warm=False
        )
        small = route_cost_delta(
            SONNET, HAIKU, "fix typo", context_tokens=4095, warm=True
        )
        assert cold == small == "+0.0000"  # tiny single-ask rounds to +0.0000

        stay_warm = route_cost_delta(
            HAIKU, HAIKU, "fix typo", context_tokens=60_000, warm=True
        )
        assert stay_warm == "+0.0000"

        switch_warm = route_cost_delta(
            SONNET, HAIKU, "fix typo", context_tokens=60_000, warm=True
        )
        # 60k SONNET cache write ($0.2250) vs 60k HAIKU cache read ($0.0060) -> +$0.2190
        assert float(switch_warm) > 0.2

    def test_saar_gate_model_warm_cache_sticky_and_ultra_cheap_switch(
        self, monkeypatch
    ):
        import strands_code_cli.cost.cost_context as cost_context
        import strands_code_cli.routing.core as routing_mod

        rates = {
            HAIKU: (1.0, 0.1, 1.25, 5.0),
            SONNET: (3.0, 0.3, 3.75, 15.0),
            NOVA_MICRO: (0.035, 0.0035, 0.035, 0.14),
        }
        monkeypatch.setattr(
            cost_context,
            "price_for",
            lambda mid, _r=None: (
                (rates[mid][0], rates[mid][3]) if mid in rates else None
            ),
        )
        monkeypatch.setattr(routing_mod, "price_for", cost_context.price_for)
        monkeypatch.setattr(
            cost_context, "cache_prices_for", lambda mid, _r=None: rates.get(mid)
        )

        # Warm near-tie: HAIKU (top=52%) vs SONNET (48%, current_model=SONNET).
        # SONNET cache read ($0.30/1M) beats HAIKU cache write ($1.25/1M) at 60k tokens!
        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            confidence_threshold=0.4,
            tie_margin=0.05,
        )
        ans = _answer(HAIKU, {HAIKU: 0.52, SONNET: 0.48})
        warm_win, warm_tb, warm_det = gate_model(
            ans, strat, current_model=SONNET, context_tokens=60_000, warm=True
        )
        assert (warm_win, warm_tb) == (SONNET, True)
        assert warm_det == f"tie 52% vs 48% → {SONNET} (warm cache)"

        # Cold/small falls back to raw catalog pricing: HAIKU is cheaper than SONNET.
        cold_win, cold_tb, cold_det = gate_model(
            ans, strat, current_model=SONNET, context_tokens=4095, warm=True
        )
        assert (cold_win, cold_tb) == (HAIKU, False)
        assert cold_det == ""

        # Ultra-cheap challenger (NOVA_MICRO write $0.035/1M) still beats SONNET read ($0.30/1M).
        ultra_ans = _answer(SONNET, {SONNET: 0.52, NOVA_MICRO: 0.48})
        ultra_win, ultra_tb, ultra_det = gate_model(
            ultra_ans, strat, current_model=SONNET, context_tokens=60_000, warm=True
        )
        assert (ultra_win, ultra_tb) == (NOVA_MICRO, True)
        assert ultra_det == f"tie 52% vs 48% → {NOVA_MICRO} (cheaper)"

    def test_switch_margin_hysteresis_warm_vs_cold_and_missing_current(self):
        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
            ],
            confidence_threshold=0.5,
            tie_margin=0.04,
            switch_margin=0.15,
        )
        narrow = _answer(SONNET, {SONNET: 0.55, HAIKU: 0.45})
        held, held_tb, held_det = gate_model(
            narrow, strat, current_model=HAIKU, context_tokens=60_000, warm=True
        )
        assert (held, held_tb) == (HAIKU, False)
        assert "warm cache sticky" in held_det

        wide = _answer(SONNET, {SONNET: 0.65, HAIKU: 0.35})
        assert gate_model(
            wide, strat, current_model=HAIKU, context_tokens=60_000, warm=True
        ) == (SONNET, False, "")

        # Cold sessions bypass switch_margin; missing current_model bypasses switch_margin.
        assert gate_model(
            narrow, strat, current_model=HAIKU, context_tokens=60_000, warm=False
        ) == (SONNET, False, "")
        assert gate_model(
            narrow,
            strat,
            current_model="other/excluded",
            context_tokens=60_000,
            warm=True,
        ) == (SONNET, False, "")

    def test_exact_decimal_margin_boundaries_resist_float_drift(self, monkeypatch):
        import strands_code_cli.cost.cost_context as cost_context
        import strands_code_cli.routing.core as routing_mod

        rates = {
            HAIKU: (1.0, 0.1, 1.25, 5.0),
            SONNET: (3.0, 0.3, 3.75, 15.0),
            NOVA_MICRO: (0.035, 0.0035, 0.035, 0.14),
        }
        monkeypatch.setattr(
            cost_context,
            "price_for",
            lambda mid, _r=None: (
                (rates[mid][0], rates[mid][3]) if mid in rates else None
            ),
        )
        monkeypatch.setattr(routing_mod, "price_for", cost_context.price_for)
        monkeypatch.setattr(
            cost_context, "cache_prices_for", lambda mid, _r=None: rates.get(mid)
        )

        # 0.52 - 0.48 == 0.040000000000000036 in IEEE-754 float; still inside tie_margin=0.04.
        tie_strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
            ],
            confidence_threshold=0.5,
            tie_margin=0.04,
        )
        tie_winner, tie_tb, tie_det = gate_model(
            _answer(HAIKU, {HAIKU: 0.52, SONNET: 0.48}),
            tie_strat,
            current_model=SONNET,
            context_tokens=60_000,
            warm=True,
        )
        assert (tie_winner, tie_tb) == (SONNET, True)
        assert "warm cache" in tie_det

        # 0.62 - 0.32 == 0.30000000000000004 in IEEE-754 float; still inside switch_margin=0.30.
        sm_strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            confidence_threshold=0.5,
            tie_margin=0.04,
            switch_margin=0.30,
        )
        sm_winner, sm_tb, sm_det = gate_model(
            _answer(HAIKU, {HAIKU: 0.62, SONNET: 0.32, NOVA_MICRO: 0.06}),
            sm_strat,
            current_model=SONNET,
            context_tokens=60_000,
            warm=True,
        )
        assert (sm_winner, sm_tb) == (SONNET, False)
        assert "warm cache sticky" in sm_det

    def test_build_decision_state_turn1_omission_and_bounds(self):
        turn1 = build_decision_state(
            ask="hello", directives="d", side=False, prev_model=None
        )
        assert turn1 == {"ask": "hello", "directives": "d", "side": False}

        later = build_decision_state(
            ask="retry",
            directives="d",
            side=False,
            prev_model="m" * 250,
            prev_effort="e" * 80,
            prev_turn_failed=True,
            consecutive_failures=-3,
        )
        assert set(later) == {
            "ask",
            "directives",
            "side",
            "prev_model",
            "prev_effort",
            "prev_turn_failed",
            "consecutive_failures",
        }
        assert len(later["prev_model"]) == 200
        assert len(later["prev_effort"]) == 50
        assert later["prev_turn_failed"] is True
        assert later["consecutive_failures"] == 0

    def test_decide_forwards_escalation_and_warm_cache(self, monkeypatch):
        from strands_code_cli.routing.core import RoutingTurnSignals

        seen_states: list[dict[str, Any]] = []

        def _fake_openrouter(*, state, **_kw):
            seen_states.append(state)
            return EngineResult(
                answers={
                    "pick_model": _answer(SONNET, {SONNET: 0.55, HAIKU: 0.45}),
                    "pick_effort": _answer("low", {"low": 1.0}),
                }
            )

        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
        monkeypatch.setattr(
            "strands_code_cli.routing.core.decide_via_openrouter", _fake_openrouter
        )
        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
            ],
            confidence_threshold=0.5,
            switch_margin=0.15,
        )
        pick, _, _, detail = decide(
            strat,
            current_model=HAIKU,
            side=False,
            ask="retry step",
            signals=RoutingTurnSignals(
                context_tokens=60_000,
                warm_cache=True,
                prev_model=HAIKU,
                prev_effort="high",
                prev_turn_failed=True,
                consecutive_failures=2,
            ),
        )
        assert pick is not None
        assert pick.model == HAIKU
        assert "warm cache sticky" in detail
        assert seen_states[0]["prev_model"] == HAIKU
        assert seen_states[0]["prev_effort"] == "high"
        assert seen_states[0]["prev_turn_failed"] is True
        assert seen_states[0]["consecutive_failures"] == 2


class TestPhase29Unified1RttRouting:
    def test_ordered_union_effort_levels_and_single_level_omission(self):
        from strands_code_cli.routing.questions import (
            CANONICAL_EFFORT_ORDER,
            build_unified_effort_question,
            ordered_union_effort_levels,
        )

        # Every candidate <= 1 level -> omitted ([]).
        assert (
            ordered_union_effort_levels(
                [
                    RoutingCandidate(id=HAIKU, levels=["low"]),
                    RoutingCandidate(id=NOVA_MICRO, levels=[]),
                ]
            )
            == []
        )

        # Full canonical union plus auto <= 8 choices, canonical order preserved.
        union = ordered_union_effort_levels(
            [
                RoutingCandidate(id=HAIKU, levels=["high", "off", "auto"]),
                RoutingCandidate(
                    id=SONNET,
                    levels=["max", "minimal", "medium", "low", "xhigh", "custom"],
                ),
            ]
        )
        assert union == [*CANONICAL_EFFORT_ORDER, "auto"]
        assert len(union) <= 8
        q = build_unified_effort_question(levels=union, directives="be fast")
        assert q["type"] == "choice"
        assert list(q["criteria"]) == union
        assert "be fast" in q["instructions"]

    def test_project_effort_probabilities_helper(self):
        from strands_code_cli.routing.questions import project_effort_probabilities

        projected = project_effort_probabilities(
            {"low": 0.1, "medium": 0.6, "high": 0.3}, ["low", "high"]
        )
        assert projected is not None
        assert projected[0] == "high"
        assert projected[1] == pytest.approx(0.75)

        assert project_effort_probabilities({"medium": 1.0}, ["low", "high"]) is None
        assert (
            project_effort_probabilities({"low": 0.0, "high": 0.0}, ["low", "high"])
            is None
        )

    def test_snap_effort_choice_helper(self):
        from strands_code_cli.routing.questions import snap_effort_choice

        assert snap_effort_choice("high", ["low", "high"]) == "high"
        assert snap_effort_choice("medium", ["low", "high"]) == "low"
        assert snap_effort_choice("xhigh", ["low", "max"]) == "max"
        assert snap_effort_choice("auto", ["low", "high"]) is None
        assert snap_effort_choice("auto", ["auto", "low"]) == "auto"

    def test_1rtt_calibrated_projection_across_all_four_engines(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setenv("OPENROUTER_API_KEY", "k")
        monkeypatch.setenv("TYPESAFE_API_KEY", "k")
        monkeypatch.setenv("JEV_API_KEY", "k")
        monkeypatch.setattr(
            "strands_code_cli.routing.validate.local_engine_ready", lambda *_: True
        )

        other = "meta/muse-spark-1.3"
        cands = [
            RoutingCandidate(id=HAIKU, levels=["low", "high"]),
            RoutingCandidate(id=other, levels=["minimal", "medium", "max"]),
        ]
        unified_res = EngineResult(
            answers={
                "pick_model": _answer(HAIKU, {HAIKU: 0.9, other: 0.1}),
                "pick_effort": _answer(
                    "medium",
                    {
                        "minimal": 0.05,
                        "low": 0.1,
                        "medium": 0.5,
                        "high": 0.3,
                        "max": 0.05,
                    },
                ),
            },
            input_tokens=50,
            output_tokens=10,
            cost=0.001,
        )
        configs = [
            (
                "openrouter",
                "decide_via_openrouter",
                RoutingEngine(order=["openrouter"], decision_model="c/d"),
            ),
            (
                "local",
                "decide_via_ollama",
                RoutingEngine(order=["local"], local_model="nimble"),
            ),
            (
                "native",
                "decide_via_typesafe",
                RoutingEngine(order=["native"], native_model=NATIVE_PIN),
            ),
            (
                "decisions_api",
                "decide_via_decisions_api",
                RoutingEngine(order=["decisions_api"]),
            ),
        ]
        for eng_name, fn_name, eng in configs:
            seen_qs: list[dict[str, Any]] = []

            def _stub(**kw):
                seen_qs.append(kw["questions"])
                return unified_res

            monkeypatch.setattr(routing_mod, fn_name, _stub)
            pick, used_eng, usage, _ = decide(
                _strategy(candidates=cands, engine=eng),
                current_model=SONNET,
                side=False,
                ask="refactor module",
            )
            assert len(seen_qs) == 1
            assert set(seen_qs[0]) == {"pick_model", "pick_effort"}
            assert list(seen_qs[0]["pick_effort"]["criteria"]) == [
                "minimal",
                "low",
                "medium",
                "high",
                "max",
            ]
            assert used_eng == eng_name
            assert pick is not None and pick.model == HAIKU and pick.effort == "high"
            assert pick.effort_confidence == pytest.approx(0.75)
            assert usage == (50, 10, 0.001)

    def test_1rtt_llm_snapping_and_unranked_auto_fallback(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        other = "meta/muse-spark-1.3"
        cands = [
            RoutingCandidate(id=HAIKU, levels=["low", "high"]),
            RoutingCandidate(id=other, levels=["auto", "medium", "max"]),
        ]
        calls: list[dict[str, Any]] = []

        def _llm_snap(*, questions, **_kw):
            calls.append(questions)
            return EngineResult(
                answers={
                    "pick_model": {"type": "llm_choice", "choice": HAIKU},
                    "pick_effort": {"type": "llm_choice", "choice": "medium"},
                },
                input_tokens=20,
                output_tokens=5,
                cost=0.0002,
            )

        monkeypatch.setattr(routing_mod, "decide_via_llm", _llm_snap)
        strat = _strategy(
            candidates=cands,
            engine=RoutingEngine(order=["llm"], llm_model="openai/gpt-4o-mini"),
        )
        pick, eng, _, _ = decide(strat, current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 1 and eng == "llm"
        assert pick is not None and pick.model == HAIKU and pick.effort == "low"
        assert pick.effort_confidence is None

        # Unranked "auto" outside HAIKU.levels triggers scoped Call 2.
        calls.clear()

        def _llm_auto_then_call2(*, questions, **_kw):
            calls.append(questions)
            if "pick_model" in questions:
                return EngineResult(
                    answers={
                        "pick_model": {"type": "llm_choice", "choice": HAIKU},
                        "pick_effort": {"type": "llm_choice", "choice": "auto"},
                    }
                )
            return EngineResult(
                answers={"pick_effort": {"type": "llm_choice", "choice": "high"}}
            )

        monkeypatch.setattr(routing_mod, "decide_via_llm", _llm_auto_then_call2)
        pick2, _, _, _ = decide(strat, current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 2
        assert list(calls[1]["pick_effort"]["criteria"]) == ["low", "high"]
        assert pick2 is not None and pick2.effort == "high"

    def test_1rtt_llm_uncertain_effort_calls_2_and_applies_safe_default(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod

        strat_medium = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "medium", "high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            engine=RoutingEngine(order=["llm"], llm_model="openai/gpt-4o-mini"),
        )
        calls: list[dict[str, Any]] = []

        def _double_uncertain(*, questions, **_kw):
            calls.append(questions)
            if "pick_model" in questions:
                return EngineResult(
                    answers={
                        "pick_model": {"type": "llm_choice", "choice": HAIKU},
                        "pick_effort": {"type": "uncertain", "reason": "unsure"},
                    },
                    input_tokens=30,
                    output_tokens=6,
                    cost=0.0003,
                )
            return EngineResult(
                answers=None,
                uncertain=True,
                error="still unsure",
                input_tokens=15,
                output_tokens=3,
                cost=0.0001,
            )

        monkeypatch.setattr(routing_mod, "decide_via_llm", _double_uncertain)
        pick, eng, usage, detail = decide(
            strat_medium, current_model=SONNET, side=False, ask="hi"
        )
        assert len(calls) == 2 and eng == "llm" and detail == ""
        assert pick == RoutingPick(
            model=HAIKU,
            effort="medium",
            model_confidence=None,
            effort_confidence=None,
            tie_break=False,
        )
        assert usage == (45, 9, pytest.approx(0.0004))

        # Without "medium", safe default picks middle/first valid level ("low" in ["low", "high"]).
        strat_no_med = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            engine=RoutingEngine(order=["llm"], llm_model="openai/gpt-4o-mini"),
        )
        pick_no_med, _, _, _ = decide(
            strat_no_med, current_model=SONNET, side=False, ask="hi"
        )
        assert pick_no_med is not None and pick_no_med.effort == "low"

        # pick_model=Uncertain still holds with "llm uncertain".
        monkeypatch.setattr(
            routing_mod,
            "decide_via_llm",
            lambda **_kw: EngineResult(answers=None, uncertain=True, error="uncertain"),
        )
        held, held_eng, _, held_detail = decide(
            strat_medium, current_model=SONNET, side=False, ask="hi"
        )
        assert held is None and held_eng == "llm" and held_detail == "llm uncertain"

    def test_1rtt_all_single_level_candidates_omit_pick_effort(self, monkeypatch):
        import strands_code_cli.routing.core as routing_mod

        seen: list[dict[str, Any]] = []

        def _fake(**kw):
            seen.append(kw["questions"])
            return EngineResult(
                answers={"pick_model": _answer(HAIKU, {HAIKU: 0.9, NOVA_MICRO: 0.1})}
            )

        monkeypatch.setenv("OPENROUTER_API_KEY", "k")
        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _fake)
        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ]
        )
        pick, _, _, _ = decide(strat, current_model=SONNET, side=False, ask="hi")
        assert len(seen) == 1
        assert list(seen[0]) == ["pick_model"]
        assert (
            pick is not None
            and pick.effort == "high"
            and pick.effort_confidence is None
        )


class TestPhase29NyquistEdgeCoverage:
    def test_is_warm_prefix_cache_exact_zero_and_non_finite_rejected(self):
        from strands_code_cli.routing.questions import is_warm_prefix_cache

        assert is_warm_prefix_cache(1000.0, 4096, now=1000.0) is True
        assert is_warm_prefix_cache(float("nan"), 10_000, now=1000.0) is False
        assert is_warm_prefix_cache(float("inf"), 10_000, now=1000.0) is False
        assert is_warm_prefix_cache(float("-inf"), 10_000, now=1000.0) is False

    def test_route_cost_delta_warm_unpriced_returns_na(self, monkeypatch):
        import strands_code_cli.cost.cost_context as cost_context
        from strands_code_cli.routing.questions import route_cost_delta

        monkeypatch.setattr(cost_context, "price_for", lambda *_a, **_kw: None)
        monkeypatch.setattr(cost_context, "cache_prices_for", lambda *_a, **_kw: None)
        assert (
            route_cost_delta(
                "unpriced/a", "unpriced/b", "fix", context_tokens=60_000, warm=True
            )
            == "n/a"
        )

    def test_saar_3rd_place_tie_and_switch_margin_holds_when_current_is_top(
        self, monkeypatch
    ):
        import strands_code_cli.cost.cost_context as cost_context
        import strands_code_cli.routing.core as routing_mod

        opus = "anthropic/claude-opus-4-6"
        rates = {
            HAIKU: (1.0, 0.1, 1.25, 5.0),
            SONNET: (3.0, 0.3, 3.75, 15.0),
            opus: (15.0, 1.5, 18.75, 75.0),
            NOVA_MICRO: (0.035, 0.0035, 0.035, 0.14),
        }
        monkeypatch.setattr(
            cost_context,
            "price_for",
            lambda mid, _r=None: (rates[mid][0], rates[mid][3]),
        )
        monkeypatch.setattr(routing_mod, "price_for", cost_context.price_for)
        monkeypatch.setattr(
            cost_context, "cache_prices_for", lambda mid, _r=None: rates.get(mid)
        )

        # 3rd-place warm current_model within tie_margin wins via warm cache read.
        strat_3way = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=opus, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
            ],
            confidence_threshold=0.3,
            tie_margin=0.05,
        )
        ans_3way = _answer(HAIKU, {HAIKU: 0.36, opus: 0.33, SONNET: 0.31})
        win3, tb3, det3 = gate_model(
            ans_3way, strat_3way, current_model=SONNET, context_tokens=60_000, warm=True
        )
        assert (win3, tb3) == (SONNET, True)
        assert det3 == f"tie 36% vs 31% → {SONNET} (warm cache)"

        # When switch_margin > 0.0 and top == current_model, never tie-break to cheaper 2nd.
        strat_top = _strategy(
            candidates=[
                RoutingCandidate(id=SONNET, levels=["low"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            confidence_threshold=0.5,
            tie_margin=0.05,
            switch_margin=0.15,
        )
        ans_top = _answer(SONNET, {SONNET: 0.52, NOVA_MICRO: 0.48})
        assert gate_model(
            ans_top, strat_top, current_model=SONNET, context_tokens=60_000, warm=True
        ) == (SONNET, False, "")

    def test_gate_model_confidence_threshold_precedes_switch_margin(self):
        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low"]),
                RoutingCandidate(id=SONNET, levels=["low"]),
            ],
            confidence_threshold=0.62,
            switch_margin=0.15,
        )
        ans = _answer(SONNET, {SONNET: 0.50, HAIKU: 0.45})
        assert gate_model(
            ans, strat, current_model=HAIKU, context_tokens=60_000, warm=True
        ) == (None, False, "confidence 50% < 62%")

    def test_build_decision_state_empty_prev_effort_and_single_candidate_signals(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod
        from strands_code_cli.routing.core import RoutingTurnSignals

        state_empty = build_decision_state(
            ask="retry",
            directives="d",
            side=False,
            prev_model=HAIKU,
            prev_effort="",
            prev_turn_failed=True,
            consecutive_failures=1,
        )
        assert state_empty["prev_effort"] is None

        seen_states: list[dict[str, Any]] = []

        def _fake_openrouter(*, state, **_kw):
            seen_states.append(state)
            return EngineResult(answers={"pick_effort": _answer("high", {"high": 1.0})})

        monkeypatch.setenv("OPENROUTER_API_KEY", "k")
        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _fake_openrouter)
        single = _strategy(
            candidates=[RoutingCandidate(id=HAIKU, levels=["low", "high"])]
        )
        pick, _, _, _ = decide(
            single,
            current_model=HAIKU,
            side=False,
            ask="retry",
            signals=RoutingTurnSignals(
                prev_model=HAIKU,
                prev_effort="low",
                prev_turn_failed=True,
                consecutive_failures=2,
            ),
        )
        assert pick is not None and pick.effort == "high"
        assert seen_states[0]["prev_model"] == HAIKU
        assert seen_states[0]["consecutive_failures"] == 2

    def test_snap_unranked_only_and_custom_only_union_omits_pick_effort(self):
        from strands_code_cli.routing.questions import (
            ordered_union_effort_levels,
            snap_effort_choice,
        )

        assert snap_effort_choice("medium", ["auto"]) is None
        assert (
            ordered_union_effort_levels(
                [RoutingCandidate(id=HAIKU, levels=["turbo", "eco"])]
            )
            == []
        )

    def test_1rtt_llm_uncertain_call2_valid_and_unsupported_safe_default_holds(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod

        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["low"]),
            ],
            engine=RoutingEngine(order=["llm"], llm_model="openai/gpt-4o-mini"),
        )
        calls: list[dict[str, Any]] = []

        def _unc_then_valid(*, questions, **_kw):
            calls.append(questions)
            if "pick_model" in questions:
                return EngineResult(
                    answers={
                        "pick_model": {"type": "llm_choice", "choice": HAIKU},
                        "pick_effort": {"type": "uncertain", "reason": "unsure"},
                    }
                )
            return EngineResult(
                answers={"pick_effort": {"type": "llm_choice", "choice": "high"}}
            )

        monkeypatch.setattr(routing_mod, "decide_via_llm", _unc_then_valid)
        pick, eng, _, detail = decide(strat, current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 2 and eng == "llm" and detail == ""
        assert pick is not None and pick.effort == "high"

        # When all levels on the picked non-reasoning candidate fail validate_routed_effort,
        # _safe_default_effort returns None and decide() holds cleanly.
        strat_bad = _strategy(
            candidates=[
                RoutingCandidate(id=NOVA_MICRO, levels=["low", "high"]),
                RoutingCandidate(id=HAIKU, levels=["low"]),
            ],
            engine=RoutingEngine(order=["llm"], llm_model="openai/gpt-4o-mini"),
        )

        def _double_unc_bad(*, questions, **_kw):
            if "pick_model" in questions:
                return EngineResult(
                    answers={
                        "pick_model": {"type": "llm_choice", "choice": NOVA_MICRO},
                        "pick_effort": {"type": "uncertain", "reason": "unsure"},
                    }
                )
            return EngineResult(answers=None, uncertain=True, error="still unsure")

        monkeypatch.setattr(routing_mod, "decide_via_llm", _double_unc_bad)
        held, held_eng, _, held_detail = decide(
            strat_bad, current_model=SONNET, side=False, ask="hi"
        )
        assert held is None and held_eng == "llm" and held_detail == "llm uncertain"

    def test_1rtt_calibrated_uncertain_effort_calls_2_and_holds_and_single_level_pick(
        self, monkeypatch
    ):
        import strands_code_cli.routing.core as routing_mod

        monkeypatch.setenv("OPENROUTER_API_KEY", "k")
        calls: list[dict[str, Any]] = []

        def _or_unc(*, questions, **_kw):
            calls.append(questions)
            if "pick_model" in questions:
                return EngineResult(
                    answers={
                        "pick_model": _answer(HAIKU, {HAIKU: 0.9, NOVA_MICRO: 0.1}),
                        "pick_effort": {"type": "uncertain", "reason": "unsure"},
                    }
                )
            return EngineResult(answers=None, uncertain=True, error="still unsure")

        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _or_unc)
        strat = _strategy(
            candidates=[
                RoutingCandidate(id=HAIKU, levels=["low", "high"]),
                RoutingCandidate(id=NOVA_MICRO, levels=["off"]),
            ]
        )
        held, eng, _, detail = decide(strat, current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 2
        assert held is None and eng == "openrouter" and detail == "openrouter uncertain"

        # Multi-candidate sends pick_effort (>1 survivor levels), but picking a 1-level
        # candidate returns in 1 RTT without Call 2.
        calls.clear()

        def _pick_single(*, questions, **_kw):
            calls.append(questions)
            return EngineResult(
                answers={
                    "pick_model": _answer(NOVA_MICRO, {NOVA_MICRO: 0.9, HAIKU: 0.1}),
                    "pick_effort": _answer("high", {"low": 0.2, "high": 0.8}),
                }
            )

        monkeypatch.setattr(routing_mod, "decide_via_openrouter", _pick_single)
        pick, _, _, _ = decide(strat, current_model=SONNET, side=False, ask="hi")
        assert len(calls) == 1
        assert set(calls[0]) == {"pick_model", "pick_effort"}
        assert pick is not None and pick.model == NOVA_MICRO and pick.effort == "off"
        assert pick.effort_confidence is None
