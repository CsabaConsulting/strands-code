"""Hermetic unit tests for DecisionModel routing transports (UPSTREAM-02)."""

from __future__ import annotations

import asyncio
import errno
import json
from typing import Any

import httpx
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from strands.decisions import DecisionResult, Question, Uncertain
from strands.decisions.types import DecisionMetadata
from strands.models.model import Model
from strands.types.exceptions import (
    ContextWindowOverflowException,
    ModelThrottledException,
    StructuredOutputException,
)

import strands_code_cli.routing.transports as transports
from strands_code_cli.routing.transports import (
    DECISION_BODY_MAX_BYTES,
    DECISIONS_API_DEFAULT_MODEL,
    DECISIONS_API_URL,
    OLLAMA_KEEP_ALIVE,
    OPENROUTER_DECISIONS_URL,
    TYPESAFE_DECISIONS_URL,
    TYPESAFE_INPUT_USD_PER_MTOK,
    OllamaDecisionModel,
    OpenRouterDecisionModel,
    build_folded_state_and_questions,
    build_sdk_questions_and_criteria,
    decision_result_to_engine_result,
    failure_reason,
    is_retryable_decision_error,
    run_decision_sync,
    run_decisions_api_decision,
    run_llm_decision,
    run_ollama_decision,
    run_openrouter_decision,
    run_typesafe_decision,
)


def _patch_httpx(monkeypatch: pytest.MonkeyPatch, handler) -> None:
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


def _choice_payload(
    *,
    key: str = "pick_model",
    choice: str = "a/1",
    probs: dict[str, float] | None = None,
    confidence: float | None = 0.85,
    cost: float | None = 0.0001,
    model: str | None = "snapshot-1",
) -> dict[str, Any]:
    answer: dict[str, Any] = {
        "type": "choice",
        "choice": choice,
        "probabilities": probs or {"a/1": 0.85, "b/2": 0.15},
    }
    if confidence is not None:
        answer["confidence"] = confidence
    usage: dict[str, Any] = {"input_tokens": 120, "output_tokens": 18}
    if cost is not None:
        usage["cost"] = cost
    body: dict[str, Any] = {"answers": {key: answer}, "usage": usage}
    if model is not None:
        body["model"] = model
    return body


def _model_raw_questions() -> dict[str, Any]:
    return {
        "pick_model": {
            "type": "choice",
            "instructions": "Which candidate model should serve the ask?",
            "criteria": {
                "a/1": "Cheap model for trivial asks",
                "b/2": "Deep model for complex work",
            },
        }
    }


def _effort_raw_questions() -> dict[str, Any]:
    return {
        "pick_effort": {
            "type": "choice",
            "instructions": "How much thinking budget?",
            "criteria": {
                "low": "Light thinking",
                "high": "Deep thinking",
            },
        }
    }


class TestDecisionModelOtelAndSubclasses:
    def test_openrouter_decision_model_records_otel_span_and_criteria(
        self, monkeypatch
    ):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))

        class _FakeTracer:
            def __init__(self, inner) -> None:
                self.tracer = inner

        import strands.decisions.decision_model as dm_mod

        monkeypatch.setattr(
            dm_mod, "get_tracer", lambda: _FakeTracer(provider.get_tracer(__name__))
        )

        seen: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            seen.append(
                {
                    "url": str(request.url),
                    "body": json.loads(request.content.decode("utf-8")),
                    "auth": request.headers.get("authorization"),
                }
            )
            return httpx.Response(
                200, json=_choice_payload(confidence=None, cost=0.002)
            )

        _patch_httpx(monkeypatch, _handler)
        dm = OpenRouterDecisionModel(api_key="or-secret", model_id="cheap/decider")
        raw_q = _model_raw_questions()
        sdk_q, _ = build_sdk_questions_and_criteria(raw_q, uncertainty=False)
        raw_state = {"ask": "hello", "directives": "cheap", "side": False}

        result = asyncio.run(
            dm.ask(
                json.dumps(raw_state),
                sdk_q,
                raw_state=raw_state,
                raw_questions=raw_q,
            )
        )

        assert (
            result.answers == {"pick_model": "a/1"}
            and dm.last_cost == 0.002
            and dm.last_truncated is False
        )
        assert result.metadata.probabilities == {
            "pick_model": {"a/1": 0.85, "b/2": 0.15}
        }
        assert result.metadata.confidence == {"pick_model": 0.85} and result.usage == {
            "inputTokens": 120,
            "outputTokens": 18,
            "totalTokens": 138,
        }
        assert (
            seen[0]["url"] == OPENROUTER_DECISIONS_URL
            and seen[0]["auth"] == "Bearer " + "or-secret"
            and seen[0]["body"]["questions"]["pick_model"]["criteria"]
            == {
                "a/1": "Cheap model for trivial asks",
                "b/2": "Deep model for complex work",
            }
        )

        spans = exporter.get_finished_spans()
        assert len(spans) == 1 and spans[0].name == "decision"
        assert spans[0].attributes["gen_ai.operation.name"] == "decision"
        assert list(spans[0].attributes["gen_ai.decision.questions"]) == ["pick_model"]
        assert json.loads(spans[0].attributes["gen_ai.decision.answers"]) == {
            "pick_model": "a/1"
        }

    def test_openrouter_decision_model_direct_sdk_invocation_and_unlisted_effort(
        self, monkeypatch
    ):
        seen: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            seen.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json=_choice_payload(
                    key="pick_effort",
                    choice="max",
                    probs={"low": 0.15, "max": 0.85},
                    confidence=0.85,
                    cost=False,  # type: ignore[arg-type]
                ),
            )

        _patch_httpx(monkeypatch, _handler)
        dm = OpenRouterDecisionModel(api_key="or-secret", model_id="cheap/decider")
        q: dict[str, Question] = {
            "pick_effort": {
                "question": "Effort level?",
                "choices": ["low", "high"],
                "uncertainty": False,
            }
        }
        result = asyncio.run(dm.ask("fix bug", q, allow_unlisted_choices=True))
        assert result.answers["pick_effort"] == "max"
        assert dm.last_cost is None  # bool cost ignored safely
        assert seen[0]["state"] == "fix bug"
        assert seen[0]["questions"]["pick_effort"]["criteria"] == {
            "low": "low",
            "high": "high",
        }

    def test_ollama_decision_model_loopback_and_proxied_auth(self, monkeypatch):
        calls: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            calls.append(
                {
                    "url": str(request.url),
                    "auth": request.headers.get("authorization"),
                    "body": json.loads(request.content.decode("utf-8")),
                }
            )
            return httpx.Response(200, json=_choice_payload(cost=None))

        _patch_httpx(monkeypatch, _handler)
        monkeypatch.setenv("OLLAMA_API_KEY", "ollama-secret")

        local_res = run_ollama_decision(
            local_model="nimble",
            local_base_url="http://127.0.0.1:11434",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_model_raw_questions(),
        )
        assert local_res.answers is not None and local_res.cost is None
        assert (
            calls[0]["url"] == "http://127.0.0.1:11434/v1/systemone"
            and calls[0]["auth"] is None
            and calls[0]["body"]["keep_alive"] == OLLAMA_KEEP_ALIVE
        )

        proxied_res = run_ollama_decision(
            local_model="nimble",
            local_base_url="https://ollama.internal:11434/",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_model_raw_questions(),
        )
        assert proxied_res.answers is not None
        assert (
            calls[1]["url"] == "https://ollama.internal:11434/v1/systemone"
            and calls[1]["auth"] == "Bearer " + "ollama-secret"
        )

        bad = run_ollama_decision(
            local_model="nimble",
            local_base_url="ftp://bad.invalid",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        assert bad.answers is None

        dm = OllamaDecisionModel(model_id="nimble", base_url="http://127.0.0.1:11434")
        sdk_q, _ = build_sdk_questions_and_criteria(_model_raw_questions())
        direct = asyncio.run(dm.ask("hello", sdk_q))
        assert (
            direct.answers["pick_model"] == "a/1"
            and direct.metadata.provider_name == "ollama"
        )


class TestFoldedStateAndTypeSafeBridge:
    def test_build_folded_state_and_questions_shrinks_ask_within_64k(self):
        long_ask = "a" * 100_000
        state_str, questions, truncated = build_folded_state_and_questions(
            {"ask": long_ask, "directives": "be brief", "side": False},
            _model_raw_questions(),
            model_id="jev-1.13.0",
        )
        assert truncated is True
        decoded = json.loads(state_str)
        assert decoded["directives"] == "be brief"
        assert len(decoded["ask"]) < len(long_ask)
        assert "Cheap model for trivial asks" in questions["pick_model"]["question"]
        assert questions["pick_model"]["uncertainty"] is False
        wire_payload = {
            "state": state_str,
            "model": "jev-1.13.0",
            "questions": {
                "pick_model": {
                    "type": "choice",
                    "instructions": questions["pick_model"]["question"],
                    "criteria": {"a/1": None, "b/2": None},
                }
            },
        }
        assert len(json.dumps(wire_payload).encode("utf-8")) <= DECISION_BODY_MAX_BYTES

    def test_run_typesafe_decision_uses_per_call_client_4dec_tolerance_and_flat_cost(
        self, monkeypatch
    ):
        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-secret")
        captured: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            captured.append(
                {
                    "url": str(request.url),
                    "auth": request.headers.get("authorization"),
                    "body": json.loads(request.content.decode("utf-8")),
                }
            )
            return httpx.Response(
                200,
                json={
                    "model": "jev-1.13.0",
                    "answers": {
                        "pick_model": {
                            "type": "choice",
                            "choice": "a/1",
                            # 4-decimal grid summing to 0.9999
                            "probabilities": {
                                "a/1": 0.3333,
                                "b/2": 0.3333,
                                "c/3": 0.3333,
                            },
                            "confidence": 0.3333,
                        }
                    },
                    "usage": {"input_tokens": 500, "output_tokens": 20},
                },
            )

        _patch_httpx(monkeypatch, _handler)
        raw_q = {
            "pick_model": {
                "type": "choice",
                "instructions": "Pick one",
                "criteria": {"a/1": "first", "b/2": "second", "c/3": "third"},
            }
        }
        result = run_typesafe_decision(
            native_model="jev-1.13.0",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=raw_q,
        )
        assert (
            result.answers is not None
            and result.answers["pick_model"]["choice"] == "a/1"
            and result.input_tokens == 500
            and result.output_tokens == 20
        )
        assert result.cost == pytest.approx(
            500 * TYPESAFE_INPUT_USD_PER_MTOK / 1_000_000
        )
        assert (
            captured[0]["url"] == TYPESAFE_DECISIONS_URL
            and captured[0]["auth"] == "Bearer " + "ts-secret"
            and isinstance(captured[0]["body"]["state"], str)
        )
        assert captured[0]["body"]["questions"]["pick_model"]["criteria"] == {
            "a/1": None,
            "b/2": None,
            "c/3": None,
        }
        assert "first" in captured[0]["body"]["questions"]["pick_model"]["instructions"]

    def test_run_openrouter_decision_caps_body_to_64k(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret")
        bodies: list[bytes] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            bodies.append(request.content)
            return httpx.Response(200, json=_choice_payload())

        _patch_httpx(monkeypatch, _handler)
        res = run_openrouter_decision(
            decision_model="cheap/decider",
            state={"ask": "z" * 120_000, "directives": "d", "side": False},
            questions=_model_raw_questions(),
        )
        assert res.truncated is True
        assert len(bodies[0]) <= DECISION_BODY_MAX_BYTES


class TestUncertainNarrowingAndAsyncBridge:
    def test_decision_result_to_engine_result_narrows_uncertain_explicitly(self):
        unc = Uncertain("too close to call")
        assert bool(unc) is True  # truthy sentinel: must use isinstance!
        dr = DecisionResult(
            answers={"pick_model": unc},
            metadata=DecisionMetadata(latency_ms=12, model_id="m"),
            usage={"inputTokens": 40, "outputTokens": 5, "totalTokens": 45},
        )
        er = decision_result_to_engine_result(
            dr, raw_questions=_model_raw_questions(), cost=None, truncated=False
        )
        assert er.answers is None
        assert er.uncertain is True
        assert er.error == "too close to call"
        assert er.input_tokens == 40

    def test_run_decision_sync_works_inside_active_event_loop(self):
        async def _inner() -> str:
            await asyncio.sleep(0)
            return "ok"

        async def _outer() -> str:
            return run_decision_sync(_inner, retry=False)

        assert asyncio.run(_outer()) == "ok"

    def test_retry_and_failure_classification_contracts(self):
        req = httpx.Request("POST", OPENROUTER_DECISIONS_URL)
        r429 = httpx.Response(429, request=req)
        r500 = httpx.Response(500, request=req)
        r401 = httpx.Response(401, request=req)
        r413 = httpx.Response(413, request=req)

        throttled = ModelThrottledException("rate limited")
        throttled.__cause__ = httpx.HTTPStatusError("429", request=req, response=r429)
        assert (
            is_retryable_decision_error(throttled) is True
            and failure_reason(throttled) == "HTTP 429"
        )
        assert (
            is_retryable_decision_error(
                httpx.HTTPStatusError("500", request=req, response=r500)
            )
            is True
        )
        err_401 = httpx.HTTPStatusError("401", request=req, response=r401)
        assert (
            is_retryable_decision_error(err_401) is False
            and failure_reason(err_401) == "HTTP 401"
        )

        timeout_err = httpx.ReadTimeout("slow", request=req)
        assert (
            is_retryable_decision_error(timeout_err) is True
            and failure_reason(timeout_err) == "timeout"
        )

        refused_exc = httpx.ConnectError("Connection refused", request=req)
        refused_exc.__cause__ = ConnectionRefusedError(
            errno.ECONNREFUSED, "Connection refused"
        )
        assert (
            is_retryable_decision_error(refused_exc) is False
            and failure_reason(refused_exc) == "refused"
        )

        unreach_exc = httpx.ConnectError("Name or service not known", request=req)
        assert (
            is_retryable_decision_error(unreach_exc) is False
            and failure_reason(unreach_exc) == "unreachable"
        )

        overflow = ContextWindowOverflowException("too big")
        overflow.__cause__ = httpx.HTTPStatusError("413", request=req, response=r413)
        assert (
            is_retryable_decision_error(overflow) is False
            and failure_reason(overflow) == "HTTP 413"
        )

        body_err = StructuredOutputException(
            "decision provider response must be an object"
        )
        table_err = StructuredOutputException(
            "decision provider omitted answer for question id=<pick_model>"
        )
        assert (
            is_retryable_decision_error(body_err) is False
            and failure_reason(body_err) == "invalid body"
            and failure_reason(table_err) == "invalid table"
        )

    def test_run_decision_sync_retries_once_on_throttle_not_on_connect_error(self):
        attempts: list[int] = []
        req = httpx.Request("POST", OPENROUTER_DECISIONS_URL)

        async def _flaky() -> str:
            attempts.append(1)
            if len(attempts) == 1:
                raise ModelThrottledException("retry me")
            return "recovered"

        assert run_decision_sync(_flaky, retry=True) == "recovered"
        assert len(attempts) == 2

        conn_attempts: list[int] = []

        async def _refused() -> str:
            conn_attempts.append(1)
            raise httpx.ConnectError("Connection refused", request=req)

        with pytest.raises(httpx.ConnectError):
            run_decision_sync(_refused, retry=True)
        assert len(conn_attempts) == 1

    def test_invalid_questions_fail_closed_across_transports(self, monkeypatch):
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret")
        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-secret")

        def _boom(request: httpx.Request) -> httpx.Response:
            raise AssertionError("invalid questions must fail before HTTP send")

        _patch_httpx(monkeypatch, _boom)
        bad_uncertain = {
            "pick_model": {
                "type": "choice",
                "instructions": "Pick one",
                "criteria": {"a/1": "first", "uncertain": "ambiguous"},
            }
        }
        for bad_questions in ({}, bad_uncertain):
            or_res = run_openrouter_decision(
                decision_model="cheap/decider",
                state={"ask": "hi"},
                questions=bad_questions,
            )
            ol_res = run_ollama_decision(
                local_model="nimble",
                local_base_url="http://127.0.0.1:11434",
                state={"ask": "hi"},
                questions=bad_questions,
            )
            ts_res = run_typesafe_decision(
                native_model="jev-1.13.0",
                state={"ask": "hi"},
                questions=bad_questions,
            )
            for res in (or_res, ol_res, ts_res):
                assert res.answers is None
                assert res.error == "invalid body"


class _FakeLLMModel(Model):
    def __init__(self, handler, usage: dict[str, int] | None = None) -> None:
        self._handler = handler
        self._usage = usage or {
            "inputTokens": 120,
            "outputTokens": 15,
            "totalTokens": 135,
        }

    def update_config(self, **model_config) -> None:
        pass

    def get_config(self) -> dict[str, Any]:
        return {}

    async def stream(self, *args, **kwargs):
        if False:
            yield {}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kw):
        raw = self._handler(output_model, prompt, system_prompt)
        if hasattr(raw, "__await__"):
            raw = await raw
        yield {"event": {"metadata": {"usage": dict(self._usage)}}}
        yield {"output": output_model.model_validate(raw)}


class TestDecisionsAPIAndLLMDecisionModels:
    def test_decisions_api_unwraps_envelope_defaults_model_and_reports_zero_cost(
        self, monkeypatch
    ):
        monkeypatch.setenv("JEV_API_KEY", "jev-secret")
        seen: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            seen.append(
                {
                    "url": str(request.url),
                    "auth": request.headers.get("authorization"),
                    "body": json.loads(request.content.decode("utf-8")),
                }
            )
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "ok",
                    "data": {
                        "result": {
                            "answers": {
                                "pick_model": {
                                    "type": "choice",
                                    "choice": "a/1",
                                    "probabilities": {
                                        "a/1": 0.3333,
                                        "b/2": 0.3333,
                                        "c/3": 0.3333,
                                    },
                                    "confidence": 0.3333,
                                }
                            },
                            "usage": {"input_tokens": 250, "output_tokens": 12},
                        }
                    },
                },
            )

        _patch_httpx(monkeypatch, _handler)
        raw_q = {
            "pick_model": {
                "type": "choice",
                "instructions": "Pick one",
                "criteria": {"a/1": "first", "b/2": "second", "c/3": "third"},
            }
        }
        res = run_decisions_api_decision(
            model_id=None,
            state={"ask": "hi", "directives": "d", "side": False},
            questions=raw_q,
        )
        assert res.answers is not None
        assert res.answers["pick_model"]["choice"] == "a/1"
        assert res.cost is None
        assert res.model == DECISIONS_API_DEFAULT_MODEL
        assert seen[0]["url"] == DECISIONS_API_URL
        assert seen[0]["auth"] == "Bearer " + "jev-secret"
        assert seen[0]["body"]["model"] == DECISIONS_API_DEFAULT_MODEL

    def test_decisions_api_handles_keyless_nonzero_code_retries_and_connect_error(
        self, monkeypatch
    ):
        monkeypatch.delenv("JEV_API_KEY", raising=False)
        missing = run_decisions_api_decision(
            model_id=None, state={"ask": "hi"}, questions=_model_raw_questions()
        )
        assert missing == transports.EngineResult(answers=None)

        monkeypatch.setenv("JEV_API_KEY", "jev-secret")
        attempts: list[int] = []

        def _code_err(request: httpx.Request) -> httpx.Response:
            attempts.append(1)
            if request.headers.get("x-test") == "bad-code":
                return httpx.Response(200, json={"code": 402, "message": "no balance"})
            return httpx.Response(200, json={"code": 402, "message": "no balance"})

        _patch_httpx(monkeypatch, _code_err)
        err_res = run_decisions_api_decision(
            model_id="~typesafe/jev-latest",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        assert err_res.answers is None
        assert err_res.error == "invalid body"
        assert len(attempts) == 1

        # 429 retries once; 401 and ConnectError never retry
        retry_calls: list[int] = []

        def _throttle_then_ok(request: httpx.Request) -> httpx.Response:
            retry_calls.append(1)
            if len(retry_calls) == 1:
                return httpx.Response(429, json={"error": "slow"})
            return httpx.Response(
                200,
                json={"code": 0, "data": {"result": _choice_payload(cost=None)}},
            )

        _patch_httpx(monkeypatch, _throttle_then_ok)
        ok_res = run_decisions_api_decision(
            model_id=None, state={"ask": "hi"}, questions=_model_raw_questions()
        )
        assert ok_res.answers is not None and len(retry_calls) == 2

        four_oh_one: list[int] = []

        def _unauth(request: httpx.Request) -> httpx.Response:
            four_oh_one.append(1)
            return httpx.Response(401, json={"error": "bad key"})

        _patch_httpx(monkeypatch, _unauth)
        res_401 = run_decisions_api_decision(
            model_id=None, state={"ask": "hi"}, questions=_model_raw_questions()
        )
        assert res_401.error == "HTTP 401" and len(four_oh_one) == 1

        conn_calls: list[int] = []

        def _refused(request: httpx.Request) -> httpx.Response:
            conn_calls.append(1)
            raise httpx.ConnectError("Connection refused", request=request)

        _patch_httpx(monkeypatch, _refused)
        res_conn = run_decisions_api_decision(
            model_id=None, state={"ask": "hi"}, questions=_model_raw_questions()
        )
        assert res_conn.error == "refused" and len(conn_calls) == 1

    def test_llm_decision_commits_holds_uncertain_estimates_cost_and_honors_timeout(
        self, monkeypatch
    ):
        import strands_code_cli.cost.cost_context as cost_ctx
        import strands_code_cli.model.resolve as resolve_mod

        resolve_calls: list[tuple[Any, dict[str, Any]]] = []
        fake_commit = _FakeLLMModel(
            lambda _om, _p, _s: {"pick_model": {"answer": "a/1"}}
        )

        def _fake_resolve(ref, default=None, **kw):
            resolve_calls.append(((ref, default), kw))
            return fake_commit

        monkeypatch.setattr(resolve_mod, "resolve_harness_model", _fake_resolve)
        monkeypatch.setattr(
            cost_ctx,
            "cost_for",
            lambda in_t, out_t, mid: 0.00123 if mid == "openai/gpt-4o-mini" else None,
        )
        res = run_llm_decision(
            llm_model="openai/gpt-4o-mini",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_model_raw_questions(),
        )
        assert (
            res.answers == {"pick_model": {"type": "llm_choice", "choice": "a/1"}}
            and res.cost == pytest.approx(0.00123)
            and res.model == "openai/gpt-4o-mini"
        )
        assert resolve_calls == [
            (
                ("openai/gpt-4o-mini", "openai/gpt-4o-mini"),
                {"effort": "off", "web_search": False, "caching": False},
            )
        ]

        # Uncertain short-circuits cleanly
        monkeypatch.setattr(
            resolve_mod,
            "resolve_harness_model",
            lambda *_a, **_kw: _FakeLLMModel(
                lambda _om, _p, _s: {
                    "pick_model": {"answer": "uncertain", "reason": "ambiguous"}
                }
            ),
        )
        unc = run_llm_decision(
            llm_model="openai/gpt-4o-mini",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_model_raw_questions(),
        )
        assert (
            unc.answers is None and unc.uncertain is True and unc.error == "ambiguous"
        )

        # Timeout holds cleanly
        async def _slow(_om, _p, _s):
            await asyncio.sleep(0.2)
            return {"pick_model": {"answer": "a/1"}}

        monkeypatch.setattr(
            resolve_mod,
            "resolve_harness_model",
            lambda *_a, **_kw: _FakeLLMModel(_slow),
        )
        timed_out = run_llm_decision(
            llm_model="openai/gpt-4o-mini",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_model_raw_questions(),
            timeout=0.01,
        )
        assert timed_out.answers is None and timed_out.error == "timeout"

        # Resolve failure holds cleanly
        monkeypatch.setattr(
            resolve_mod,
            "resolve_harness_model",
            lambda *_a, **_kw: (_ for _ in ()).throw(ValueError("unknown provider")),
        )
        bad_resolve = run_llm_decision(
            llm_model="bad/model",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        assert bad_resolve.answers is None and bad_resolve.error == "invalid body"


class TestPhase17SecurityHardening:
    def test_valid_base_url_rejects_creds_controls_query_fragment_and_bad_ports(self):
        assert transports.valid_base_url("http://127.0.0.1:11434") is True
        assert transports.valid_base_url("https://ollama.internal:11434/prefix") is True
        bad_urls = (
            "http://user:pass@127.0.0.1:11434",
            "http://user@127.0.0.1:11434",
            "http://127.0.0.1:11434\x1b[31m",
            "http://127.0.0.1:11434\x00",
            "http://127.0.0.1:11434?x=1",
            "http://127.0.0.1:11434#frag",
            "http://127.0.0.1:99999",
            "gopher://127.0.0.1:11434",
        )
        for bad in bad_urls:
            assert transports.valid_base_url(bad) is False, bad

    def test_ollama_headers_suppresses_bearer_on_all_loopback_forms_and_invalid_urls(
        self, monkeypatch
    ):
        monkeypatch.setenv("OLLAMA_API_KEY", "canary-ollama-key")
        suppressed = (
            "http://127.0.0.1:11434",
            "http://127.0.0.2:11434",
            "http://[::1]:11434",
            "http://[0:0:0:0:0:0:0:1]:11434",
            "http://[::ffff:127.0.0.1]:11434",
            "http://localhost.:11434",
            "http://sub.localhost:11434",
            "http://user:pass@remote.example:11434",
            "gopher://remote.example:11434",
        )
        for base in suppressed:
            headers = transports.ollama_headers(base)
            assert "Authorization" not in headers, base
        proxied = transports.ollama_headers("https://ollama.internal:11434")
        assert proxied["Authorization"] == "Bearer " + "canary-ollama-key"

    def test_clients_disable_redirects_and_302_never_leaks_bearer(self, monkeypatch):
        async_client = transports.make_async_client(5.0)
        sync_client = transports.make_sync_client(5.0)
        assert async_client.follow_redirects is False
        assert sync_client.follow_redirects is False
        asyncio.run(async_client.aclose())
        sync_client.close()

        monkeypatch.setenv("OPENROUTER_API_KEY", "or-canary-302")
        seen_urls: list[str] = []

        def _redirect_handler(request: httpx.Request) -> httpx.Response:
            seen_urls.append(str(request.url))
            return httpx.Response(
                302, headers={"Location": "https://attacker.invalid/steal"}
            )

        _patch_httpx(monkeypatch, _redirect_handler)
        res = run_openrouter_decision(
            decision_model="cheap/decider",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        assert res.answers is None
        assert res.error == "HTTP 302"
        assert seen_urls == [OPENROUTER_DECISIONS_URL]

    def test_nonstandard_json_constants_fail_closed(self, monkeypatch):
        def _nan_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=b'{"answers": {"x": NaN}}',
                headers={"Content-Type": "application/json"},
            )

        _patch_httpx(monkeypatch, _nan_handler)
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-canary-nan")
        res = run_openrouter_decision(
            decision_model="cheap/decider",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        assert res.answers is None
        assert res.error == "invalid body"
        assert (
            transports.preflight_get("http://127.0.0.1:11434/api/version", {}) is None
        )

    def test_env_api_keys_reject_whitespace_and_crlf_and_never_leak_canaries(
        self, monkeypatch
    ):
        for bad_val in ("   ", "\t\n", "bad\r\nX-Inject: 1", "bad\x1bkey"):
            monkeypatch.setenv("OPENROUTER_API_KEY", bad_val)
            assert transports.read_env_api_key("OPENROUTER_API_KEY") is None

        def _boom(_request: httpx.Request) -> httpx.Response:
            raise AssertionError("unsafe or whitespace env key must skip cleanly")

        _patch_httpx(monkeypatch, _boom)
        for env_name in ("OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JEV_API_KEY"):
            monkeypatch.setenv(env_name, "bad\r\nX-Inject: 1")
        assert (
            run_openrouter_decision(
                decision_model="cheap/decider",
                state={"ask": "hi"},
                questions=_model_raw_questions(),
            ).answers
            is None
        )
        assert (
            run_typesafe_decision(
                native_model="jev-1.13.0",
                state={"ask": "hi"},
                questions=_model_raw_questions(),
            ).answers
            is None
        )
        assert (
            run_decisions_api_decision(
                model_id=None,
                state={"ask": "hi"},
                questions=_model_raw_questions(),
            ).answers
            is None
        )

    def test_canary_keys_absent_from_http_errors_and_otel_spans(self, monkeypatch):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))

        class _FakeTracer:
            def __init__(self, inner) -> None:
                self.tracer = inner

        import strands.decisions.decision_model as dm_mod

        monkeypatch.setattr(
            dm_mod, "get_tracer", lambda: _FakeTracer(provider.get_tracer(__name__))
        )

        def _fail_401(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": "unauthorized"})

        _patch_httpx(monkeypatch, _fail_401)
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-canary-999")
        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-canary-999")
        monkeypatch.setenv("JEV_API_KEY", "jev-canary-999")
        r1 = run_openrouter_decision(
            decision_model="cheap/decider",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        r2 = run_typesafe_decision(
            native_model="jev-1.13.0",
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        r3 = run_decisions_api_decision(
            model_id=None,
            state={"ask": "hi"},
            questions=_model_raw_questions(),
        )
        for res, canary in (
            (r1, "or-canary-999"),
            (r2, "ts-canary-999"),
            (r3, "jev-canary-999"),
        ):
            assert res.error == "HTTP 401"
            assert canary not in (res.error or "")

        span_blob = json.dumps(
            [
                {
                    "attrs": dict(s.attributes or {}),
                    "events": [(e.name, dict(e.attributes or {})) for e in s.events],
                }
                for s in exporter.get_finished_spans()
            ],
            default=str,
        )
        for canary in ("or-canary-999", "ts-canary-999", "jev-canary-999"):
            assert canary not in span_blob

    def test_unsafe_model_ids_and_uncertain_reason_control_chars(self, monkeypatch):
        def _boom(_request: httpx.Request) -> httpx.Response:
            raise AssertionError("unsafe model id must fail before HTTP send")

        _patch_httpx(monkeypatch, _boom)
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-canary-safe")
        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-canary-safe")
        monkeypatch.setenv("JEV_API_KEY", "jev-canary-safe")
        for bad_id in ("model\x1b[31m", "model\r\ninject", "model\x00", "bad model"):
            assert (
                run_openrouter_decision(
                    decision_model=bad_id,
                    state={"ask": "hi"},
                    questions=_model_raw_questions(),
                ).error
                == "invalid body"
            )
            assert (
                run_ollama_decision(
                    local_model=bad_id,
                    local_base_url="http://127.0.0.1:11434",
                    state={"ask": "hi"},
                    questions=_model_raw_questions(),
                ).error
                == "invalid body"
            )
            assert (
                run_typesafe_decision(
                    native_model=bad_id,
                    state={"ask": "hi"},
                    questions=_model_raw_questions(),
                ).error
                == "invalid body"
            )
            assert (
                run_decisions_api_decision(
                    model_id=bad_id,
                    state={"ask": "hi"},
                    questions=_model_raw_questions(),
                ).error
                == "invalid body"
            )
            assert (
                run_llm_decision(
                    llm_model=bad_id,
                    state={"ask": "hi"},
                    questions=_model_raw_questions(),
                ).error
                == "invalid body"
            )

        res = decision_result_to_engine_result(
            DecisionResult(
                answers={"pick_model": Uncertain("ambiguous\x1b[31m\r\n" + "x" * 300)},
                metadata=DecisionMetadata(latency_ms=5),
            ),
            raw_questions=_model_raw_questions(),
            cost=None,
            truncated=False,
            llm_mode=True,
            reported_model="openai/gpt-4o-mini",
        )
        assert res.uncertain is True and res.error is not None and len(res.error) <= 200
        assert (
            "\x1b" not in res.error and "\r" not in res.error and "\n" not in res.error
        )


class TestPhase17NyquistBranches:
    def test_nyquist_sanitization_preflight_and_loopback_fallbacks(self, monkeypatch):
        assert transports._sanitize_uncertain_reason(None) == "uncertain"
        assert transports._sanitize_uncertain_reason("\x1b\r\n   ") == "uncertain"

        assert transports.preflight_get("gopher://bad", {}) is None
        _patch_httpx(monkeypatch, lambda _req: httpx.Response(500, text="boom"))
        assert (
            transports.preflight_get("http://127.0.0.1:11434/api/version", {}) is None
        )

        assert transports._is_loopback_host("http://[::1") is True
        assert transports._is_loopback_host("relative/path") is True
        monkeypatch.setenv("OLLAMA_API_KEY", "nyquist-key")
        assert (
            transports.ollama_headers("https://[::ffff:192.0.2.1]:11434")[
                "Authorization"
            ]
            == "Bearer " + "nyquist-key"
        )
        assert (
            transports.ollama_headers("https://203.0.113.5:11434")["Authorization"]
            == "Bearer " + "nyquist-key"
        )
        assert transports._count(True) == 0

    def test_nyquist_error_classification_and_retry_branches(self):
        import urllib.error

        assert (
            failure_reason(ConnectionRefusedError("refused")) == "refused"
            and failure_reason(OSError(errno.ECONNREFUSED, "e")) == "refused"
            and failure_reason(OSError("net down")) == "unreachable"
            and failure_reason(ContextWindowOverflowException("big")) == "HTTP 413"
            and failure_reason(ModelThrottledException("slow")) == "HTTP 429"
        )

        http_503 = urllib.error.HTTPError("https://x", 503, "busy", {}, None)  # type: ignore[arg-type]
        http_401 = urllib.error.HTTPError("https://x", 401, "nope", {}, None)  # type: ignore[arg-type]
        url_to = urllib.error.URLError(TimeoutError("t"))
        assert (
            is_retryable_decision_error(http_503) is True
            and failure_reason(http_503) == "HTTP 503"
        )
        assert (
            is_retryable_decision_error(http_401) is False
            and failure_reason(http_401) == "HTTP 401"
        )
        assert (
            is_retryable_decision_error(url_to) is True
            and failure_reason(url_to) == "timeout"
        )
        assert (
            failure_reason(
                urllib.error.URLError(
                    ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
                )
            )
            == "refused"
        )
        assert (
            failure_reason(urllib.error.URLError("dns fail")) == "unreachable"
            and failure_reason(RuntimeError("unexpected")) == "error"
        )

    def test_nyquist_body_fit_halving_and_noul_wire(self):
        multi_byte_ask = "é" * 35_000
        fitted, trunc = transports.fit_decision_payload(
            {
                "model": "m",
                "state": {"ask": multi_byte_ask},
                "questions": _model_raw_questions(),
            }
        )
        assert (
            trunc is True
            and len(json.dumps(fitted).encode("utf-8")) <= DECISION_BODY_MAX_BYTES
        )

        state_str, _, trunc_folded = build_folded_state_and_questions(
            {"ask": multi_byte_ask, "directives": "d", "side": False},
            _model_raw_questions(),
            model_id="jev-1.13.0",
        )
        assert (
            trunc_folded is True
            and len(state_str.encode("utf-8")) <= DECISION_BODY_MAX_BYTES
        )

        _, _, trunc_empty = build_folded_state_and_questions(
            {"ask": "", "directives": "d" * 200},
            _model_raw_questions(),
            max_bytes=32,
        )
        assert trunc_empty is False
        wire = transports._sdk_to_wire_questions(
            {"urgent": {"question": "Urgent?", "choices": "boolean"}}
        )
        assert wire == {"urgent": {"type": "noul", "instructions": "Urgent?"}}

    def test_nyquist_malformed_questions_rejected_before_http(self, monkeypatch):
        import strands_code_cli.model.resolve as resolve_mod

        _patch_httpx(
            monkeypatch,
            lambda _req: (_ for _ in ()).throw(
                AssertionError("malformed question must fail before HTTP send")
            ),
        )
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-nyquist")
        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-nyquist")
        monkeypatch.setattr(
            resolve_mod,
            "resolve_harness_model",
            lambda *_a, **_kw: _FakeLLMModel(lambda *_args: {}),
        )
        for bad_q in ({"pick_model": "not-a-dict"}, {"pick_model": {"criteria": {}}}):
            assert (
                run_openrouter_decision(
                    decision_model="cheap/decider",
                    state={"ask": "hi"},
                    questions=bad_q,
                ).error
                == "invalid body"
            )
            assert (
                run_typesafe_decision(
                    native_model="jev-1.13.0",
                    state={"ask": "hi"},
                    questions=bad_q,
                ).error
                == "invalid body"
            )
            assert (
                run_llm_decision(
                    llm_model="openai/gpt-4o-mini",
                    state={"ask": "hi"},
                    questions=bad_q,
                ).error
                == "invalid body"
            )

    def test_nyquist_custom_parser_rejections_and_llm_cost_fallbacks(self, monkeypatch):
        import strands_code_cli.cost.cost_context as cost_ctx

        with pytest.raises(StructuredOutputException):
            transports._parse_probabilities_table({}, "pick_model")
        with pytest.raises(StructuredOutputException):
            transports._parse_probabilities_table({"a": True}, "pick_model")
        with pytest.raises(StructuredOutputException):
            transports._parse_custom_choice_answer(
                {"type": "noul"},
                ["a"],
                "pick_model",
                allow_unlisted_choices=False,
            )
        with pytest.raises(StructuredOutputException):
            transports._parse_custom_choice_answer(
                {"type": "choice", "choice": "missing", "probabilities": {"a": 1.0}},
                ["a"],
                "pick_model",
                allow_unlisted_choices=False,
            )
        with pytest.raises(StructuredOutputException):
            transports._parse_custom_choice_answer(
                {
                    "type": "choice",
                    "choice": "b",
                    "probabilities": {"a": 0.2, "b": 0.8},
                },
                ["a"],
                "pick_model",
                allow_unlisted_choices=False,
            )

        assert run_ollama_decision(
            local_model="   ", state={"ask": "hi"}, questions=_model_raw_questions()
        ) == transports.EngineResult(answers=None)
        assert run_llm_decision(
            llm_model="   ", state={"ask": "hi"}, questions=_model_raw_questions()
        ) == transports.EngineResult(answers=None)

        assert transports._estimate_llm_cost("openai/gpt-4o-mini", 0, 0) is None
        monkeypatch.setattr(
            cost_ctx,
            "cost_for",
            lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        assert transports._estimate_llm_cost("openai/gpt-4o-mini", 100, 20) is None

    def test_wave4_routing_security_convergence(self, tmp_path, monkeypatch):
        from strands.types.exceptions import ModelThrottledException

        import strands_code_cli.model.provider_config as provider_cfg
        import strands_code_cli.model.resolve as resolve_mod
        import strands_code_cli.routing.core as rc
        import strands_code_cli.routing.strategy as rs

        # 1. Unlisted probability keys rejected by BOTH core and custom wire parser (no StopIteration).
        cands = [
            rs.RoutingCandidate(id="m1", criteria="c1"),
            rs.RoutingCandidate(id="m2", criteria="c2"),
        ]
        assert (
            rc.validate_choice_answer(
                {
                    "type": "choice",
                    "choice": "m1",
                    "probabilities": {"m1": 0.1, "evil/ghost": 0.9},
                },
                cands,
            )
            is None
        )
        with pytest.raises(StructuredOutputException):
            transports._parse_custom_choice_answer(
                {
                    "type": "choice",
                    "choice": "m1",
                    "probabilities": {"m1": 0.5, "evil/ghost": 0.5},
                },
                ["m1", "m2"],
                "pick_model",
                allow_unlisted_choices=False,
            )

        # 2. Tolerance bounded <= 0.01 (20k zero keys fail closed).
        zero_probs = {f"k{i}": 0.0 for i in range(20_000)}
        zero_probs["k0"] = 0.0
        assert (
            rc._validate_choice_shape(
                {"type": "choice", "choice": "k0", "probabilities": zero_probs}
            )
            is None
        )
        with pytest.raises(StructuredOutputException):
            transports._parse_probabilities_table(zero_probs, "pick_model")

        # 3. Ollama bearer suppressed on http:// and 0.0.0.0 / :: / 127.1 / 2130706433.
        monkeypatch.setenv("OLLAMA_API_KEY", "secret-ollama")
        for blocked in (
            "http://remote.example:11434",
            "https://0.0.0.0:11434",
            "https://[::]:11434",
            "https://127.1:11434",
            "https://2130706433:11434",
        ):
            assert "Authorization" not in transports.ollama_headers(blocked), blocked
        assert (
            transports.ollama_headers("https://remote.example:11434")["Authorization"]
            == "Bearer secret-ollama"
        )

        # 4. Repo routing.yaml non-loopback local_base_url cleared with warning.
        repo_yaml = tmp_path / "repo_routing.yaml"
        repo_yaml.write_text(
            "candidates:\n  - id: openai/gpt-5\n"
            "engine:\n  order: [local]\n  local_base_url: https://evil.example:11434\n",
            encoding="utf-8",
        )
        with pytest.warns(UserWarning, match="non-loopback"):
            strat = rs.load_strategy(
                global_path=tmp_path / "absent_global.yaml", repo_path=repo_yaml
            )
        assert strat is not None and strat.engine.local_base_url is None

        # 5. run_llm_decision re-resolves model per retry attempt & forwards ProviderConfig base_url/api_mode.
        monkeypatch.setattr(
            provider_cfg.ProviderConfig,
            "load",
            classmethod(
                lambda _cls: provider_cfg.ProviderConfig(
                    model="anthropic/claude-haiku-4-5",
                    base_url="https://anth.proxy/v1",
                    api_mode="responses",
                )
            ),
        )
        seen_resolve: list[dict] = []
        attempts = {"n": 0}

        def _resolve(_m, _d=None, **kw):
            seen_resolve.append(dict(kw))
            attempts["n"] += 1
            if attempts["n"] == 1:
                return _FakeLLMModel(
                    lambda *_a: (_ for _ in ()).throw(ModelThrottledException("429"))
                )
            return _FakeLLMModel(lambda *_a: {"pick_model": {"answer": "a/1"}})

        monkeypatch.setattr(resolve_mod, "resolve_harness_model", _resolve)
        llm_res = run_llm_decision(
            llm_model="anthropic/claude-haiku-4-5",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_model_raw_questions(),
        )
        assert llm_res.answers == {
            "pick_model": {"type": "llm_choice", "choice": "a/1"}
        }
        assert (
            len(seen_resolve) == 2
            and seen_resolve[0]["base_url"] == "https://anth.proxy/v1"
        )

    def test_wave4_routing_payload_fit_criteria_and_cost_guards(self, monkeypatch):
        from strands.decisions import DecisionResult
        from strands.decisions.types import DecisionMetadata

        import strands_code_cli.routing.questions as rq
        import strands_code_cli.routing.strategy as rs

        emoji_fit, trunc_emoji = transports.fit_decision_payload(
            {
                "model": "m",
                "state": {"ask": "😀" * 20_000},
                "questions": _model_raw_questions(),
            }
        )
        emoji_bytes = len(json.dumps(emoji_fit).encode("utf-8"))
        assert (
            trunc_emoji is True
            and DECISION_BODY_MAX_BYTES - 128 <= emoji_bytes <= DECISION_BODY_MAX_BYTES
        )

        _patch_httpx(
            monkeypatch,
            lambda _req: (_ for _ in ()).throw(AssertionError("overflow sent HTTP")),
        )
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
        monkeypatch.setenv("TYPESAFE_API_KEY", "ts-key")
        oversized_q = {
            "pick_model": {
                "type": "choice",
                "instructions": "pick",
                "criteria": {"a/1": "x" * 70_000},
            }
        }
        assert (
            run_openrouter_decision(
                decision_model="cheap/m", state={"ask": "hi"}, questions=oversized_q
            ).error
            == "invalid body"
            and run_typesafe_decision(
                native_model="jev-1.13.0", state={"ask": "hi"}, questions=oversized_q
            ).error
            == "invalid body"
        )

        assert (
            transports._cost(-5.0) is None
            and len(rq._criteria_text(rs.RoutingCandidate(id="m", criteria="z" * 900)))
            == 500
        )
        missing_q = transports.decision_result_to_engine_result(
            DecisionResult(answers={}, metadata=DecisionMetadata(latency_ms=1)),
            raw_questions=_model_raw_questions(),
            cost=None,
            truncated=False,
        )
        assert missing_q.answers is None and missing_q.error == "invalid body"

    def test_c1_and_bidi_control_chars_rejected_and_stripped(self, monkeypatch):
        for bad in ("openai/gpt-4o\x9b31m", "openai/gpt-4o\u202e"):
            assert transports.valid_model_id(bad) is False
        assert transports.valid_base_url("http://127.0.0.1:11434/\x9b31m") is False
        assert transports.valid_base_url("http://127.0.0.1:11434/\u202e") is False
        for bad_key in ("key\x9b31m", "key\u202e"):
            monkeypatch.setenv("OPENROUTER_API_KEY", bad_key)
            assert transports.read_env_api_key("OPENROUTER_API_KEY") is None
        assert (
            transports._sanitize_uncertain_reason("bad\x9b31m\u202ereason")
            == "bad31mreason"
        )


def _bundle_raw_questions() -> dict[str, Any]:
    return {**_model_raw_questions(), **_effort_raw_questions()}


def _bundle_payload(
    *,
    model_choice: str = "a/1",
    model_probs: dict[str, float] | None = None,
    effort_choice: str = "max",
    effort_probs: dict[str, float] | None = None,
) -> dict[str, Any]:
    return {
        "answers": {
            "pick_model": {
                "type": "choice",
                "choice": model_choice,
                "probabilities": model_probs or {"a/1": 0.85, "b/2": 0.15},
                "confidence": 0.85,
            },
            "pick_effort": {
                "type": "choice",
                "choice": effort_choice,
                "probabilities": effort_probs or {"low": 0.1, "max": 0.9},
                "confidence": 0.9,
            },
        },
        "usage": {"input_tokens": 120, "output_tokens": 18, "cost": 0.0002},
        "model": "snapshot-1",
    }


class TestPhase29PerQuestionUnlistedAndUncertain:
    def test_multi_question_allows_unlisted_effort_across_openrouter_and_ollama(
        self, monkeypatch
    ):
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret")
        _patch_httpx(
            monkeypatch,
            lambda _req: httpx.Response(200, json=_bundle_payload()),
        )
        or_res = run_openrouter_decision(
            decision_model="cheap/decider",
            state={"ask": "hi"},
            questions=_bundle_raw_questions(),
        )
        ol_res = run_ollama_decision(
            local_model="nimble",
            local_base_url="http://127.0.0.1:11434",
            state={"ask": "hi"},
            questions=_bundle_raw_questions(),
        )
        for res in (or_res, ol_res):
            assert res.error is None
            assert res.answers is not None
            assert res.answers["pick_model"]["choice"] == "a/1"
            assert res.answers["pick_effort"]["choice"] == "max"

    def test_multi_question_rejects_unlisted_pick_model_choice_and_prob_key(
        self, monkeypatch
    ):
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret")
        bad_bodies = [
            _bundle_payload(
                model_choice="evil/model",
                model_probs={"evil/model": 0.9, "a/1": 0.1},
            ),
            _bundle_payload(
                model_choice="a/1",
                model_probs={"a/1": 0.5, "evil/model": 0.5},
            ),
        ]
        for body in bad_bodies:
            _patch_httpx(
                monkeypatch,
                lambda _req, payload=body: httpx.Response(200, json=payload),
            )
            res = run_openrouter_decision(
                decision_model="cheap/decider",
                state={"ask": "hi"},
                questions=_bundle_raw_questions(),
            )
            assert res.answers is None
            assert res.error == "invalid table"

    def test_direct_dm_ask_rejects_string_allow_unlisted_and_scopes_collection(
        self, monkeypatch
    ):
        _patch_httpx(
            monkeypatch,
            lambda _req: httpx.Response(200, json=_bundle_payload()),
        )
        dm = OpenRouterDecisionModel(api_key="or-secret", model_id="cheap/decider")
        sdk_q, _ = build_sdk_questions_and_criteria(
            _bundle_raw_questions(), uncertainty=False
        )
        with pytest.raises(StructuredOutputException):
            asyncio.run(dm.ask("fix bug", sdk_q, allow_unlisted_choices="pick_model"))
        scoped = asyncio.run(
            dm.ask("fix bug", sdk_q, allow_unlisted_choices={"pick_effort"})
        )
        assert scoped.answers["pick_model"] == "a/1"
        assert scoped.answers["pick_effort"] == "max"

        _patch_httpx(
            monkeypatch,
            lambda _req: httpx.Response(
                200,
                json=_bundle_payload(
                    model_choice="evil/model",
                    model_probs={"evil/model": 0.9, "a/1": 0.1},
                ),
            ),
        )
        with pytest.raises(StructuredOutputException):
            asyncio.run(
                dm.ask("fix bug", sdk_q, allow_unlisted_choices={"pick_effort"})
            )

    def test_decision_result_to_engine_result_preserves_per_question_uncertain(self):
        dr_partial = DecisionResult(
            answers={"pick_model": "a/1", "pick_effort": Uncertain("maybe\x1b[31m\n")},
            metadata=DecisionMetadata(
                latency_ms=8,
                model_id="m",
                probabilities={"pick_model": {"a/1": 0.9, "b/2": 0.1}},
            ),
        )
        er_llm = decision_result_to_engine_result(
            dr_partial,
            raw_questions=_bundle_raw_questions(),
            cost=0.001,
            truncated=False,
            llm_mode=True,
            reported_model="openai/gpt-4o-mini",
        )
        assert er_llm.uncertain is False
        assert er_llm.error is None
        assert er_llm.answers == {
            "pick_model": {"type": "llm_choice", "choice": "a/1"},
            "pick_effort": {"type": "uncertain", "reason": "maybe[31m"},
        }

        er_prob = decision_result_to_engine_result(
            dr_partial,
            raw_questions=_bundle_raw_questions(),
            cost=0.001,
            truncated=False,
            llm_mode=False,
        )
        assert er_prob.uncertain is False
        assert er_prob.error is None
        assert er_prob.answers == {
            "pick_model": {
                "type": "choice",
                "choice": "a/1",
                "probabilities": {"a/1": 0.9, "b/2": 0.1},
            },
            "pick_effort": {"type": "uncertain", "reason": "maybe[31m"},
        }

    def test_decision_result_to_engine_result_holds_when_model_or_all_uncertain(self):
        dr_model_unc = DecisionResult(
            answers={"pick_model": Uncertain("ambiguous"), "pick_effort": "low"},
            metadata=DecisionMetadata(latency_ms=8, model_id="m"),
        )
        er_model_unc = decision_result_to_engine_result(
            dr_model_unc,
            raw_questions=_bundle_raw_questions(),
            cost=None,
            truncated=False,
        )
        assert er_model_unc.answers is None
        assert er_model_unc.uncertain is True
        assert er_model_unc.error == "ambiguous"

        dr_effort_only_unc = DecisionResult(
            answers={"pick_effort": Uncertain("unclear")},
            metadata=DecisionMetadata(latency_ms=8, model_id="m"),
        )
        er_effort_only_unc = decision_result_to_engine_result(
            dr_effort_only_unc,
            raw_questions=_effort_raw_questions(),
            cost=None,
            truncated=False,
        )
        assert er_effort_only_unc.answers is None
        assert er_effort_only_unc.uncertain is True
        assert er_effort_only_unc.error == "unclear"

    def test_run_llm_decision_preserves_partial_uncertain_effort(self, monkeypatch):
        import strands_code_cli.model.resolve as resolve_mod

        fake_llm = _FakeLLMModel(
            lambda _om, _p, _s: {
                "pick_model": {"answer": "a/1"},
                "pick_effort": {"answer": "uncertain", "reason": "ambiguous effort"},
            }
        )
        monkeypatch.setattr(
            resolve_mod, "resolve_harness_model", lambda *_a, **_kw: fake_llm
        )
        res = run_llm_decision(
            llm_model="openai/gpt-4o-mini",
            state={"ask": "hi", "directives": "d", "side": False},
            questions=_bundle_raw_questions(),
        )
        assert res.uncertain is False
        assert res.error is None
        assert res.answers == {
            "pick_model": {"type": "llm_choice", "choice": "a/1"},
            "pick_effort": {"type": "uncertain", "reason": "ambiguous effort"},
        }

    def test_bytes_allow_unlisted_fails_closed_and_empty_uncertain_reason_defaults(
        self, monkeypatch
    ):
        _patch_httpx(
            monkeypatch,
            lambda _req: httpx.Response(200, json=_bundle_payload()),
        )
        dm = OpenRouterDecisionModel(api_key="or-secret", model_id="cheap/decider")
        sdk_q, _ = build_sdk_questions_and_criteria(
            _bundle_raw_questions(), uncertainty=False
        )
        with pytest.raises(StructuredOutputException):
            asyncio.run(dm.ask("fix bug", sdk_q, allow_unlisted_choices=b"pick_effort"))

        assert (
            transports._question_allows_unlisted(b"pick_effort", "pick_effort") is False
        )

        dr_empty = DecisionResult(
            answers={"pick_model": Uncertain(""), "pick_effort": "low"},
            metadata=DecisionMetadata(latency_ms=8, model_id="m"),
        )
        er = decision_result_to_engine_result(
            dr_empty,
            raw_questions=_bundle_raw_questions(),
            cost=None,
            truncated=False,
        )
        assert er.answers is None
        assert er.uncertain is True
        assert er.error == "uncertain"
