"""Per-ask model routing decision engine (MODEL-03)."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, replace
from typing import Any, Callable

from strands_code_cli.cost.cost_context import (
    AUTO_COMPACT_PCT,
    cost_for,
    price_for,
    window_for,
)
from strands_code_cli.model.model_switch import (
    declared_effort_levels,
    normalize_model_ref,
    supports_documents,
    supports_images,
    supports_reasoning,
)
from strands_code_cli.routing import transports as _transports
from strands_code_cli.routing import validate as _validate
from strands_code_cli.routing.questions import (
    CANONICAL_EFFORT_SET,
    WARM_CACHE_MIN_TOKENS,
    build_decision_state,
    build_effort_question,
    build_model_question,
    build_unified_effort_question,
    ordered_union_effort_levels,
    project_effort_probabilities,
    snap_effort_choice,
)
from strands_code_cli.routing.strategy import (
    RoutingCandidate,
    RoutingPick,
    RoutingStrategy,
    _effective_order,
)
from strands_code_cli.routing.transports import (
    DECISION_TIMEOUT_SECONDS,
    OLLAMA_TIMEOUT_SECONDS,
    TRUNCATION_MARKER,
    EngineResult,
    ollama_base,
    read_env_api_key,
    run_decisions_api_decision,
    run_llm_decision,
    run_ollama_decision,
    run_openrouter_decision,
    run_typesafe_decision,
)

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = _transports._RETRYABLE_STATUS
"""Decision-API codes worth one retry; every 4xx holds immediately."""

_CONNECTION_ERRORS = frozenset({"refused", "unreachable"})
"""Failure classes that pause routing when they take every link (D-09)."""


def _with_truncation(detail: str, truncated: bool) -> str:
    """Append the truncation marker once when the payload shrank."""
    if not truncated or TRUNCATION_MARKER in detail:
        return detail
    return f"{detail}; {TRUNCATION_MARKER}" if detail else TRUNCATION_MARKER


def decide_via_openrouter(
    *,
    decision_model: str,
    state: dict[str, Any],
    questions: dict[str, Any],
    timeout: float = DECISION_TIMEOUT_SECONDS,
) -> EngineResult:
    """One routing decision via OpenRouterDecisionModel."""
    return run_openrouter_decision(
        decision_model=decision_model,
        state=state,
        questions=questions,
        timeout=timeout,
    )


def decide_via_typesafe(
    *,
    native_model: str,
    state: dict[str, Any],
    questions: dict[str, Any],
    timeout: float = DECISION_TIMEOUT_SECONDS,
) -> EngineResult:
    """One routing decision via upstream TypeSafeDecisionModel."""
    return run_typesafe_decision(
        native_model=native_model,
        state=state,
        questions=questions,
        timeout=timeout,
    )


def decide_via_decisions_api(
    *,
    model_id: str | None = None,
    state: dict[str, Any],
    questions: dict[str, Any],
    timeout: float = DECISION_TIMEOUT_SECONDS,
) -> EngineResult:
    """One routing decision via upstream DecisionsAPIDecisionModel."""
    return run_decisions_api_decision(
        model_id=model_id,
        state=state,
        questions=questions,
        timeout=timeout,
    )


def decide_via_llm(
    *,
    llm_model: str,
    state: dict[str, Any],
    questions: dict[str, Any],
    timeout: float = DECISION_TIMEOUT_SECONDS,
) -> EngineResult:
    """One routing decision via upstream LLMDecisionModel."""
    return run_llm_decision(
        llm_model=llm_model,
        state=state,
        questions=questions,
        timeout=timeout,
    )


def decide_via_ollama(
    *,
    local_model: str,
    local_base_url: str | None = None,
    state: dict[str, Any],
    questions: dict[str, Any],
    timeout: float = OLLAMA_TIMEOUT_SECONDS,
) -> EngineResult:
    """One routing decision via OllamaDecisionModel (``/v1/systemone``)."""
    return run_ollama_decision(
        local_model=local_model,
        local_base_url=local_base_url,
        state=state,
        questions=questions,
        timeout=timeout,
    )


def _valid_probability_entry(prob: object) -> bool:
    if isinstance(prob, bool) or not isinstance(prob, (int, float)):
        return False
    fval = float(prob)
    return math.isfinite(fval) and 0.0 <= fval <= 1.0


def _probs_table_valid(probs: object) -> bool:
    if not isinstance(probs, dict) or not probs:
        return False
    if not all(_valid_probability_entry(prob) for prob in probs.values()):
        return False
    vals = probs.values()
    rounded = all(abs(p * 1e4 - round(p * 1e4)) < 1e-6 for p in vals)
    tol = min(0.01, 1e-6 + (len(probs) * 5e-5 if rounded else 0.0))
    return abs(sum(vals) - 1.0) <= tol


def _validate_choice_shape(answer: object) -> dict[str, Any] | None:
    """Typed shape check shared by both decision calls; None holds."""
    if not isinstance(answer, dict) or answer.get("type") != "choice":
        return None
    probs = answer.get("probabilities")
    if not _probs_table_valid(probs):
        return None
    choice = answer.get("choice")
    if not isinstance(choice, str) or choice not in probs:  # type: ignore[operator]
        return None
    return answer


def validate_choice_answer(
    answer: object, candidates: list[RoutingCandidate]
) -> dict[str, Any] | None:
    """Validate one typed choice answer; None holds the current model."""
    answer = _validate_choice_shape(answer)
    if answer is None:
        return None
    live = {candidate.id for candidate in candidates}
    choice = answer.get("choice")
    probs = answer.get("probabilities")
    if (
        not isinstance(choice, str)
        or choice not in live
        or not isinstance(probs, dict)
        or not set(probs).issubset(live)
    ):
        return None
    return answer


def _validate_effort_answer(answer: object) -> dict[str, float] | None:
    """Validate one effort table; the probability mapping or None."""
    answer = _validate_choice_shape(answer)
    if answer is None:
        return None
    return answer["probabilities"]


def _price_total(model_id: str) -> float | None:
    """Almanac in+out price for one id (None when unpriced — D-14)."""
    try:
        prices = price_for(model_id)
    except Exception:
        return None
    if prices is None:
        return None
    return prices[0] + prices[1]


def _is_warm_saar(warm: bool, context_tokens: int) -> bool:
    """Return True when warm SAAR prefix-cache economics apply (D-01)."""
    return warm and context_tokens >= WARM_CACHE_MIN_TOKENS


def _effective_candidate_cost(
    model_id: str,
    *,
    current_model: str | None,
    context_tokens: int,
    warm: bool,
) -> float | None:
    """Warm cache read/write turn USD cost when warm, else catalog price (D-02)."""
    if not _is_warm_saar(warm, context_tokens):
        return _price_total(model_id)
    ask_tok = 256
    try:
        if model_id == current_model:
            return cost_for(
                context_tokens + ask_tok,
                ask_tok,
                model_id,
                cache_read_tokens=context_tokens,
            )
        return cost_for(
            context_tokens + ask_tok,
            ask_tok,
            model_id,
            cache_write_tokens=context_tokens,
        )
    except Exception:
        return None


_MARGIN_EPS = 1e-9


def _warm_switch_margin_hold(
    ranked: list[tuple[str, float]],
    strategy: RoutingStrategy,
    *,
    current_model: str | None,
    warm: bool,
    context_tokens: int,
) -> tuple[str | None, bool, str] | None:
    """Hold current_model on warm sessions unless top_prob leads by > switch_margin."""
    if (
        not _is_warm_saar(warm, context_tokens)
        or strategy.switch_margin <= 0.0
        or not current_model
    ):
        return None
    current_prob = dict(ranked).get(current_model)
    if current_prob is None:
        return None
    top, top_prob = ranked[0]
    if top == current_model:
        return None
    if top_prob - current_prob <= strategy.switch_margin + _MARGIN_EPS:
        return (
            current_model,
            False,
            f"warm cache sticky ({top} {top_prob:.0%} vs {current_model} {current_prob:.0%}, margin {strategy.switch_margin:.0%})",
        )
    return None


def _saar_challengers(
    ranked: list[tuple[str, float]],
    tie_margin: float,
    *,
    current_model: str | None,
    warm_active: bool,
) -> list[str]:
    """Return tie-break challengers: second place plus warm current_model if near-tie."""
    top, top_prob = ranked[0]
    second = ranked[1][0]
    challengers = [second]
    if warm_active and current_model and current_model not in (top, second):
        cur_prob = dict(ranked).get(current_model)
        if cur_prob is not None and top_prob - cur_prob <= tie_margin + _MARGIN_EPS:
            challengers.append(current_model)
    return challengers


def _cheaper_challenger(
    challengers: list[str],
    top_cost: float,
    *,
    current_model: str | None,
    context_tokens: int,
    warm: bool,
) -> str | None:
    """Return the strictly cheapest challenger below top_cost, else None."""
    best_cand: str | None = None
    best_cost = top_cost
    for cand in challengers:
        cost = _effective_candidate_cost(
            cand,
            current_model=current_model,
            context_tokens=context_tokens,
            warm=warm,
        )
        if cost is not None and cost < best_cost:
            best_cand, best_cost = cand, cost
    return best_cand


def _tie_reason_tag(
    winner: str, *, current_model: str | None, warm_active: bool
) -> str:
    """Return tie-break tag ('warm cache' vs 'cheaper')."""
    if warm_active and winner == current_model:
        return "warm cache"
    return "cheaper"


def _saar_tie_winner(
    ranked: list[tuple[str, float]],
    strategy: RoutingStrategy,
    *,
    current_model: str | None,
    context_tokens: int,
    warm: bool,
) -> tuple[str, bool, str]:
    """Resolve near-ties using SAAR warm cache read/write economics (D-02)."""
    top, top_prob = ranked[0]
    if len(ranked) == 1 or top_prob - ranked[1][1] > strategy.tie_margin + _MARGIN_EPS:
        return (top, False, "")
    warm_active = _is_warm_saar(warm, context_tokens)
    if warm_active and strategy.switch_margin > 0.0 and top == current_model:
        return (top, False, "")
    top_cost = _effective_candidate_cost(
        top,
        current_model=current_model,
        context_tokens=context_tokens,
        warm=warm,
    )
    if top_cost is None:
        return (top, False, "")
    challengers = _saar_challengers(
        ranked,
        strategy.tie_margin,
        current_model=current_model,
        warm_active=warm_active,
    )
    winner = _cheaper_challenger(
        challengers,
        top_cost,
        current_model=current_model,
        context_tokens=context_tokens,
        warm=warm,
    )
    if winner is None:
        return (top, False, "")
    win_prob = dict(ranked)[winner]
    tag = _tie_reason_tag(winner, current_model=current_model, warm_active=warm_active)
    return (winner, True, f"tie {top_prob:.0%} vs {win_prob:.0%} → {winner} ({tag})")


def gate_model(
    answer: dict[str, Any],
    strategy: RoutingStrategy,
    *,
    current_model: str | None = None,
    context_tokens: int = 0,
    warm: bool = False,
) -> tuple[str | None, bool, str]:
    """Gate one validated model table: (model|None, tie_break, detail)."""
    ranked = sorted(
        answer["probabilities"].items(), key=lambda item: (-item[1], item[0])
    )
    top, top_prob = ranked[0]
    if top_prob < strategy.confidence_threshold:
        return (
            None,
            False,
            f"confidence {top_prob:.0%} < {strategy.confidence_threshold:.0%}",
        )
    sticky = _warm_switch_margin_hold(
        ranked,
        strategy,
        current_model=current_model,
        warm=warm,
        context_tokens=context_tokens,
    )
    if sticky is not None:
        return sticky
    return _saar_tie_winner(
        ranked,
        strategy,
        current_model=current_model,
        context_tokens=context_tokens,
        warm=warm,
    )


EngineAttempt = Callable[
    [RoutingStrategy, dict[str, Any], dict[str, Any]], EngineResult | None
]
"""One engine try: (strategy, state, questions) -> result or None when skipped."""

_ENGINE_REGISTRY: list[tuple[str, EngineAttempt]] = []
"""Ordered engine chain; each engine is tried once per ask."""


def register_engine(name: str, attempt: EngineAttempt) -> None:
    """Append one named engine to the chain (openrouter, local, native)."""
    _ENGINE_REGISTRY.append((name, attempt))


def _openrouter_attempt(
    strategy: RoutingStrategy, state: dict[str, Any], questions: dict[str, Any]
) -> EngineResult | None:
    """OpenRouter chain link: None without a configured decision model or key (D-03)."""
    decision_model = strategy.engine.decision_model
    if not decision_model:
        return None
    if not read_env_api_key("OPENROUTER_API_KEY"):
        return None
    return decide_via_openrouter(
        decision_model=decision_model, state=state, questions=questions
    )


def _ollama_attempt(
    strategy: RoutingStrategy, state: dict[str, Any], questions: dict[str, Any]
) -> EngineResult | None:
    """Local chain link: None without a configured local model (skipped)."""
    local_model = strategy.engine.local_model
    if not local_model:
        return None
    return decide_via_ollama(
        local_model=local_model,
        local_base_url=strategy.engine.local_base_url,
        state=state,
        questions=questions,
    )


def _typesafe_attempt(
    strategy: RoutingStrategy, state: dict[str, Any], questions: dict[str, Any]
) -> EngineResult | None:
    """Native chain link: None without a model, or without a key (D-03)."""
    native_model = strategy.engine.native_model
    if not native_model:
        return None
    if not read_env_api_key("TYPESAFE_API_KEY"):
        return None
    return decide_via_typesafe(
        native_model=native_model, state=state, questions=questions
    )


def _local_unready_attempt(
    _strategy: RoutingStrategy, _state: dict[str, Any], _questions: dict[str, Any]
) -> EngineResult:
    """Inert local link: an unready daemon skips with zero POSTs."""
    return EngineResult(answers=None, error="unready")


def _decisions_api_attempt(
    strategy: RoutingStrategy, state: dict[str, Any], questions: dict[str, Any]
) -> EngineResult | None:
    """Decisions API chain link: None without JEV_API_KEY."""
    if not read_env_api_key("JEV_API_KEY"):
        return None
    return decide_via_decisions_api(
        model_id=strategy.engine.decisions_api_model,
        state=state,
        questions=questions,
    )


def _llm_attempt(
    strategy: RoutingStrategy, state: dict[str, Any], questions: dict[str, Any]
) -> EngineResult | None:
    """LLM chain link: None without a configured llm_model."""
    llm_model = strategy.engine.llm_model
    if not llm_model:
        return None
    return decide_via_llm(
        llm_model=llm_model,
        state=state,
        questions=questions,
    )


register_engine("openrouter", _openrouter_attempt)
register_engine("local", _ollama_attempt)
register_engine("native", _typesafe_attempt)
register_engine("decisions_api", _decisions_api_attempt)
register_engine("llm", _llm_attempt)


def _link_detail(name: str, error: str | None) -> str:
    """Verdict detail for one failed link: engine plus cause."""
    if error == "unready":
        return f"{name} unready (daemon version or tag not ready)"
    if error is not None and error.startswith("HTTP "):
        return f"{name} {error[len('HTTP ') :]}"
    if error in ("timeout", "refused", "unreachable"):
        return f"{name} {error}"
    if error in ("invalid body", "invalid table"):
        return f"{name} {error}"
    return f"{name} failed"


def _pause_detail(down: list[str]) -> str:
    """Distinct pause detail naming every unreachable link (D-09)."""
    return f"paused: all engines unreachable ({', '.join(down)})"


def is_pause_detail(detail: str) -> bool:
    """True when a verdict detail pauses routing for the ask (D-09)."""
    return detail.startswith("paused:")


def _merge_cost(first: float | None, second: float | None) -> float | None:
    """Summed reported spend; None only when both calls omit cost."""
    if first is None and second is None:
        return None
    return (first if first is not None else 0.0) + (
        second if second is not None else 0.0
    )


def _acc_usage(
    acc: tuple[int, int, float | None], result: EngineResult
) -> tuple[int, int, float | None]:
    """Accumulate decision tokens and cost across engine calls."""
    return (
        acc[0] + result.input_tokens,
        acc[1] + result.output_tokens,
        _merge_cost(acc[2], result.cost),
    )


def _chain_for(strategy: RoutingStrategy) -> list[tuple[str, EngineAttempt]]:
    """Engine links for one strategy: order drives, unconfigured skips."""
    names = _effective_order(strategy.engine)
    by_name = dict(_ENGINE_REGISTRY)
    chain: list[tuple[str, EngineAttempt]] = []
    for name in names:
        if name == "local":
            if not strategy.engine.local_model:
                continue
            base = ollama_base(strategy.engine.local_base_url)
            if not _validate.local_engine_ready(base, strategy.engine.local_model):
                chain.append((name, _local_unready_attempt))
                continue
        attempt = by_name.get(name)
        if attempt is not None:
            chain.append((name, attempt))
    return chain


def _evaluate_effort_answer(
    name: str,
    result: EngineResult,
) -> tuple[str | None, float | None, tuple[int, int, float | None] | None]:
    """Validate one pick_effort answer; returns ``(effort, confidence, usage)``."""
    raw_effort = (result.answers or {}).get("pick_effort")
    if (
        name == "llm"
        and isinstance(raw_effort, dict)
        and raw_effort.get("type") == "llm_choice"
    ):
        choice = raw_effort.get("choice")
        if not isinstance(choice, str) or not choice.strip():
            return None, None, None
        return (
            choice,
            None,
            (result.input_tokens, result.output_tokens, result.cost),
        )
    table = _validate_effort_answer(raw_effort)
    if table is None:
        return None, None, None
    ranked = sorted(table.items(), key=lambda item: (-item[1], item[0]))
    top, top_prob = ranked[0]
    return (
        top,
        float(top_prob),
        (result.input_tokens, result.output_tokens, result.cost),
    )


def _note_link_error(name: str, error: str | None, down: list[str]) -> bool:
    """File one link failure; True when it judges the pause (informative)."""
    if error in _CONNECTION_ERRORS:
        down.append(name)
        return False
    if error not in (None, "unready"):
        return True
    return False


def _safe_attempt(
    attempt: EngineAttempt,
    strategy: RoutingStrategy,
    state: dict[str, Any],
    questions: dict[str, Any],
) -> EngineResult | None:
    try:
        return attempt(strategy, state, questions)
    except Exception:
        return None


def _handle_effort_link_result(
    name: str,
    result: EngineResult,
    down: list[str],
) -> tuple[str | None, float | None, str, str, bool]:
    """Evaluate one non-None effort link result -> (top, prob, failed_name, detail, informative_or_uncertain)."""
    if result.answers is None:
        if result.uncertain:
            return None, None, name, f"{name} uncertain", True
        informative = _note_link_error(name, result.error, down)
        return None, None, name, _link_detail(name, result.error), informative
    if result.model:
        logger.debug("Routing effort decision via %s served by %s", name, result.model)
    top, top_prob, usage_triple = _evaluate_effort_answer(name, result)
    if top is None or usage_triple is None:
        return None, None, name, _link_detail(name, "invalid table"), True
    return top, top_prob, name, "", False


def _initial_failed_engine(
    strategy: RoutingStrategy, chain: list[tuple[str, EngineAttempt]]
) -> str:
    if chain:
        return chain[0][0]
    order = _effective_order(strategy.engine)
    return order[0] if order else "off"


def _decide_effort(
    strategy: RoutingStrategy,
    candidate: RoutingCandidate,
    state: dict[str, Any],
    chain: list[tuple[str, EngineAttempt]],
) -> tuple[str | None, float | None, tuple[int, int, float | None], str, str, bool]:
    """Second sequential choice over the picked levels (D-15)."""
    questions = {
        "pick_effort": build_effort_question(
            candidate=candidate, directives=strategy.directives
        )
    }
    failed = _initial_failed_engine(strategy, chain)
    detail = f"{failed} failed"
    down: list[str] = []
    informative = False
    truncated = False
    spent: tuple[int, int, float | None] = (0, 0, None)
    for name, attempt in chain:
        result = _safe_attempt(attempt, strategy, state, questions)
        if result is None:
            continue
        truncated = truncated or result.truncated
        spent = _acc_usage(spent, result)
        top, top_prob, link_name, link_detail, flag = _handle_effort_link_result(
            name, result, down
        )
        if top is not None:
            return top, top_prob, spent, link_name, "", truncated
        if link_detail.endswith("uncertain"):
            return (None, None, spent, link_name, link_detail, truncated)
        failed, detail = link_name, link_detail
        informative = informative or flag
    if down and not informative:
        return (None, None, spent, down[-1], _pause_detail(down), truncated)
    return (None, None, spent, failed, detail, truncated)


def _state_from_signals(
    ask: str,
    directives: str,
    side: bool,
    signals: RoutingTurnSignals | None,
) -> dict[str, Any]:
    """Build outbound decision state forwarding privacy-safe escalation metadata."""
    if signals is None:
        return build_decision_state(ask=ask, directives=directives, side=side)
    return build_decision_state(
        ask=ask,
        directives=directives,
        side=side,
        prev_model=signals.prev_model,
        prev_effort=signals.prev_effort,
        prev_turn_failed=signals.prev_turn_failed,
        consecutive_failures=signals.consecutive_failures,
    )


def _decide_single_candidate(
    strategy: RoutingStrategy,
    *,
    current_model: str,
    side: bool,
    ask: str,
    signals: RoutingTurnSignals | None = None,
) -> tuple[RoutingPick | None, str, tuple[int, int, float | None], str]:
    """Route the degenerate one-candidate strategy (D-15 fast path)."""
    only = strategy.candidates[0]
    if not only.levels:
        return (
            None,
            "none",
            (0, 0, None),
            "only candidate advertises no levels",
        )
    if len(only.levels) == 1:
        fast = RoutingPick(
            model=only.id,
            effort=only.levels[0],
            model_confidence=None,
            effort_confidence=None,
            tie_break=False,
        )
        if not validate_routed_effort(fast, strategy.candidates):
            return (
                None,
                "none",
                (0, 0, None),
                f"effort {only.levels[0]!r} unsupported by {only.id}",
            )
        return (fast, "none", (0, 0, None), "")
    state = _state_from_signals(ask, strategy.directives, side, signals)
    chain = _chain_for(strategy)
    if not chain:
        order = _effective_order(strategy.engine)
        head = order[0] if order else "off"
        return (None, head, (0, 0, None), f"{head} failed")
    (
        effort,
        effort_confidence,
        usage,
        name,
        effort_detail,
        effort_truncated,
    ) = _decide_effort(strategy, only, state, chain)
    if effort is None:
        return (
            None,
            name,
            usage,
            _with_truncation(effort_detail, effort_truncated),
        )
    fast = RoutingPick(
        model=only.id,
        effort=effort,
        model_confidence=None,
        effort_confidence=effort_confidence,
        tie_break=False,
    )
    if not validate_routed_effort(fast, strategy.candidates):
        return (
            None,
            name,
            usage,
            _with_truncation(
                f"effort {effort!r} unsupported by {only.id}",
                effort_truncated,
            ),
        )
    return (fast, name, usage, _with_truncation("", effort_truncated))


def _has_custom_levels(candidate: RoutingCandidate) -> bool:
    """True when candidate declares any non-canonical effort level (D-04)."""
    return any(lvl not in CANONICAL_EFFORT_SET for lvl in (candidate.levels or []))


def _safe_default_effort(
    candidate: RoutingCandidate, candidates: list[RoutingCandidate]
) -> str | None:
    """Return safe fallback level passing validate_routed_effort() (D-05)."""
    levels = list(candidate.levels or [])
    if not levels:
        return None
    preferred: list[str] = ["medium"] if "medium" in levels else []
    preferred.append(levels[(len(levels) - 1) // 2])
    preferred.extend(levels)
    for lvl in dict.fromkeys(preferred):
        if validate_routed_effort(
            RoutingPick(model=candidate.id, effort=lvl), candidates
        ):
            return lvl
    return None


def _try_1rtt_llm_effort(
    raw_effort: dict[str, Any], levels: list[str]
) -> tuple[str, float | None] | None:
    """Snap a 1-RTT llm_choice pick_effort answer onto candidate levels."""
    choice = raw_effort.get("choice")
    if not isinstance(choice, str) or not choice.strip():
        return None
    snapped = snap_effort_choice(choice.strip(), levels)
    return (snapped, None) if snapped is not None else None


def _try_1rtt_effort(
    name: str, result: EngineResult, candidate: RoutingCandidate
) -> tuple[str, float | None] | None:
    """Project or snap 1-RTT pick_effort onto candidate.levels; None triggers Call 2."""
    if _has_custom_levels(candidate):
        return None
    raw_effort = (result.answers or {}).get("pick_effort")
    if not isinstance(raw_effort, dict) or raw_effort.get("type") == "uncertain":
        return None
    levels = list(candidate.levels or [])
    if name == "llm" and raw_effort.get("type") == "llm_choice":
        return _try_1rtt_llm_effort(raw_effort, levels)
    table = _validate_effort_answer(raw_effort)
    if table is None:
        return None
    return project_effort_probabilities(table, levels)


def _resolve_effort(
    name: str,
    strategy: RoutingStrategy,
    candidate: RoutingCandidate,
    state: dict[str, Any],
    chain: list[tuple[str, EngineAttempt]],
    result: EngineResult,
) -> tuple[str | None, float | None, tuple[int, int, float | None], bool, str, str]:
    """Read effort from 1-RTT pick_effort, falling back to Call 2 when needed."""
    call1_usage = (result.input_tokens, result.output_tokens, result.cost)
    if len(candidate.levels) == 1:
        return (candidate.levels[0], None, call1_usage, False, "", "")
    from_1rtt = _try_1rtt_effort(name, result, candidate)
    if from_1rtt is not None:
        return (from_1rtt[0], from_1rtt[1], call1_usage, False, name, "")
    (
        effort,
        effort_confidence,
        effort_usage,
        effort_engine,
        effort_detail,
        effort_truncated,
    ) = _decide_effort(strategy, candidate, state, chain)
    if effort is None and name == "llm" and effort_detail.endswith("uncertain"):
        fallback = _safe_default_effort(candidate, strategy.candidates)
        if fallback is not None:
            effort, effort_confidence, effort_engine, effort_detail = (
                fallback,
                None,
                name,
                "",
            )
    combined = (
        result.input_tokens + effort_usage[0],
        result.output_tokens + effort_usage[1],
        _merge_cost(result.cost, effort_usage[2]),
    )
    return (
        effort,
        effort_confidence,
        combined,
        effort_truncated,
        effort_engine,
        effort_detail,
    )


def _find_candidate(strategy: RoutingStrategy, model_id: str) -> RoutingCandidate:
    """Return the candidate the gate picked (always present: gated ids win)."""
    return next(entry for entry in strategy.candidates if entry.id == model_id)


def _gate_from_signals(
    answer: dict[str, Any],
    strategy: RoutingStrategy,
    *,
    current_model: str | None,
    signals: RoutingTurnSignals | None,
) -> tuple[str | None, bool, str]:
    """Call gate_model() with SAAR warm-cache fields extracted from signals."""
    context_tokens = 0 if signals is None else signals.context_tokens
    warm = False if signals is None else signals.warm_cache
    return gate_model(
        answer,
        strategy,
        current_model=current_model,
        context_tokens=context_tokens,
        warm=warm,
    )


def _select_model_from_result(
    name: str,
    result: EngineResult,
    strategy: RoutingStrategy,
    *,
    current_model: str | None = None,
    signals: RoutingTurnSignals | None = None,
) -> tuple[str | None, float | None, bool, str] | None:
    raw = (result.answers or {}).get("pick_model")
    if name == "llm" and isinstance(raw, dict) and raw.get("type") == "llm_choice":
        choice = raw.get("choice")
        live = {candidate.id for candidate in strategy.candidates}
        if not isinstance(choice, str) or choice not in live:
            return None
        return choice, None, False, ""
    answer = validate_choice_answer(raw, strategy.candidates)
    if answer is None:
        return None
    model_id, tie_break, gate_detail = _gate_from_signals(
        answer, strategy, current_model=current_model, signals=signals
    )
    if model_id is None:
        return None, None, False, gate_detail
    return model_id, float(answer["probabilities"][model_id]), tie_break, gate_detail


def _evaluate_model_answer(
    name: str,
    result: EngineResult,
    strategy: RoutingStrategy,
    state: dict[str, Any],
    chain: list[tuple[str, EngineAttempt]],
    current_model: str,
    truncated_any: bool,
    *,
    signals: RoutingTurnSignals | None = None,
) -> tuple[
    bool, tuple[RoutingPick | None, str, tuple[int, int, float | None], str] | None
]:
    """Gate and resolve effort for one non-empty model decision result."""
    call1_usage = (result.input_tokens, result.output_tokens, result.cost)
    selection = _select_model_from_result(
        name,
        result,
        strategy,
        current_model=current_model,
        signals=signals,
    )
    if selection is None:
        return False, None
    model_id, model_confidence, tie_break, gate_detail = selection
    if model_id is None:
        return True, (
            None,
            name,
            call1_usage,
            _with_truncation(gate_detail, truncated_any),
        )
    candidate = _find_candidate(strategy, model_id)
    if not candidate.levels:
        return True, (
            None,
            name,
            call1_usage,
            f"picked candidate {model_id} advertises no levels",
        )
    (
        effort,
        effort_confidence,
        total,
        effort_truncated,
        effort_engine,
        effort_detail,
    ) = _resolve_effort(name, strategy, candidate, state, chain, result)
    if effort is None:
        return True, (
            None,
            effort_engine,
            total,
            _with_truncation(effort_detail, truncated_any or effort_truncated),
        )
    pick = RoutingPick(
        model=model_id,
        effort=effort,
        model_confidence=model_confidence,
        effort_confidence=effort_confidence,
        tie_break=tie_break,
    )
    shrunk = truncated_any or effort_truncated
    if not validate_routed_effort(pick, strategy.candidates):
        return True, (
            None,
            name,
            total,
            _with_truncation(
                f"effort {pick.effort!r} unsupported by {model_id}", shrunk
            ),
        )
    return True, (pick, name, total, _with_truncation(gate_detail, shrunk))


def _merge_prior_verdict(
    prior_spent: tuple[int, int, float | None],
    verdict: tuple[RoutingPick | None, str, tuple[int, int, float | None], str],
) -> tuple[RoutingPick | None, str, tuple[int, int, float | None], str]:
    v_pick, v_engine, v_usage, v_detail = verdict
    merged = (
        prior_spent[0] + v_usage[0],
        prior_spent[1] + v_usage[1],
        _merge_cost(prior_spent[2], v_usage[2]),
    )
    return (v_pick, v_engine, merged, v_detail)


def _handle_empty_model_result(
    name: str,
    result: EngineResult,
    prior_spent: tuple[int, int, float | None],
    truncated_any: bool,
    down: list[str],
) -> tuple[
    tuple[RoutingPick | None, str, tuple[int, int, float | None], str] | None,
    tuple[int, int, float | None],
    str,
    str,
    bool,
]:
    prior_spent = _acc_usage(prior_spent, result)
    if result.uncertain:
        verdict = (
            None,
            name,
            prior_spent,
            _with_truncation(f"{name} uncertain", truncated_any),
        )
        return verdict, prior_spent, name, f"{name} uncertain", False
    detail = _link_detail(name, result.error)
    informative = _note_link_error(name, result.error, down)
    return None, prior_spent, name, detail, informative


def _chain_miss_verdict(
    down: list[str],
    informative: bool,
    failed: str,
    prior_spent: tuple[int, int, float | None],
    detail: str,
    truncated_any: bool,
) -> tuple[RoutingPick | None, str, tuple[int, int, float | None], str]:
    if down and not informative:
        return (
            None,
            down[-1],
            prior_spent,
            _with_truncation(_pause_detail(down), truncated_any),
        )
    return (None, failed, prior_spent, _with_truncation(detail, truncated_any))


def _run_chain(
    strategy: RoutingStrategy,
    state: dict[str, Any],
    questions: dict[str, Any],
    chain: list[tuple[str, EngineAttempt]],
    current_model: str,
    *,
    signals: RoutingTurnSignals | None = None,
) -> tuple[RoutingPick | None, str, tuple[int, int, float | None], str]:
    """Attempt each engine link in order; first valid table routes (D-08)."""
    failed = chain[0][0]
    detail = f"{failed} failed"
    down: list[str] = []
    informative = False
    truncated_any = False
    prior_spent: tuple[int, int, float | None] = (0, 0, None)
    for name, attempt in chain:
        result = _safe_attempt(attempt, strategy, state, questions)
        if result is None:
            continue
        truncated_any = truncated_any or result.truncated
        if result.answers is None:
            verdict, prior_spent, failed, detail, err_inf = _handle_empty_model_result(
                name, result, prior_spent, truncated_any, down
            )
            if verdict is not None:
                return verdict
            informative = informative or err_inf
            continue
        if result.model:
            logger.debug("Routing decision via %s served by %s", name, result.model)
        handled, verdict = _evaluate_model_answer(
            name,
            result,
            strategy,
            state,
            chain,
            current_model,
            truncated_any,
            signals=signals,
        )
        if handled and verdict is not None:
            return _merge_prior_verdict(prior_spent, verdict)
        prior_spent = _acc_usage(prior_spent, result)
        failed, detail = name, _link_detail(name, "invalid table")
        informative = True
    return _chain_miss_verdict(
        down, informative, failed, prior_spent, detail, truncated_any
    )


@dataclass(frozen=True)
class RoutingTurnSignals:
    """Pre-routing modality, context-size, cache, and escalation signals."""

    needs_images: bool = False
    needs_documents: bool = False
    estimated_tokens: int = 0
    context_tokens: int = 0
    warm_cache: bool = False
    prev_model: str | None = None
    prev_effort: str | None = None
    prev_turn_failed: bool = False
    consecutive_failures: int = 0


_ZERO_SURVIVOR_LABELS: tuple[tuple[str, str], ...] = (
    ("image", "no candidate supports image attachments"),
    ("document", "no candidate supports document attachments"),
)


def _candidate_exclusion_reason(
    candidate_id: str, signals: RoutingTurnSignals
) -> str | None:
    """Return the first deterministic capability/context exclusion reason, else None."""
    if signals.needs_images and not supports_images(candidate_id):
        return "image"
    if signals.needs_documents and not supports_documents(candidate_id):
        return "document"
    if signals.estimated_tokens <= 0:
        return None
    window = window_for(candidate_id)
    if (
        window is not None
        and signals.estimated_tokens >= (AUTO_COMPACT_PCT / 100.0) * window
    ):
        return "context"
    return None


def _zero_survivors_reason(reasons: set[str], estimated_tokens: int) -> str:
    """Build a specific diagnostic reason when hard pre-filtering drops all candidates."""
    parts = [msg for key, msg in _ZERO_SURVIVOR_LABELS if key in reasons]
    if "context" in reasons:
        approx_k = max(1, round(estimated_tokens / 1000))
        parts.append(f"no candidate fits ~{approx_k}k token context")
    return "; ".join(parts) if parts else "no viable candidate"


def filter_viable_candidates(
    candidates: list[RoutingCandidate], signals: RoutingTurnSignals | None
) -> tuple[list[RoutingCandidate], str]:
    """Filter candidates deterministically before building routing questions."""
    if signals is None:
        return (candidates, "")
    viable: list[RoutingCandidate] = []
    reasons: set[str] = set()
    for candidate in candidates:
        reason = _candidate_exclusion_reason(candidate.id, signals)
        if reason is None:
            viable.append(candidate)
        else:
            reasons.add(reason)
    if viable:
        return (viable, "")
    return ([], _zero_survivors_reason(reasons, signals.estimated_tokens))


def decide(
    strategy: RoutingStrategy,
    *,
    current_model: str,
    side: bool = False,
    ask: str,
    signals: RoutingTurnSignals | None = None,
) -> tuple[RoutingPick | None, str, tuple[int, int, float | None], str]:
    """Route one ask: pre-filter, state build, engine chain, validate, gate."""
    order = _effective_order(strategy.engine)
    if not order:
        return (None, "off", (0, 0, None), "routing disabled by config")
    viable, reject_reason = filter_viable_candidates(strategy.candidates, signals)
    if not viable:
        return (None, "filter", (0, 0, None), reject_reason)
    active = (
        strategy
        if len(viable) == len(strategy.candidates)
        else replace(strategy, candidates=viable)
    )
    if len(active.candidates) == 1:
        return _decide_single_candidate(
            active,
            current_model=current_model,
            side=side,
            ask=ask,
            signals=signals,
        )
    state = _state_from_signals(ask, active.directives, side, signals)
    questions: dict[str, Any] = {
        "pick_model": build_model_question(
            candidates=active.candidates, directives=active.directives
        )
    }
    union_levels = ordered_union_effort_levels(active.candidates)
    if union_levels:
        questions["pick_effort"] = build_unified_effort_question(
            levels=union_levels, directives=active.directives
        )
    chain = _chain_for(active)
    if not chain:
        head = order[0]
        return (None, head, (0, 0, None), f"{head} failed")
    return _run_chain(active, state, questions, chain, current_model, signals=signals)


_EFFORT_NO_THINKING = ("auto", "off")
"""Effort values that need no thinking support (harness default / disabled)."""


def _harness_provider_supports_effort(model_id: str, effort: str) -> bool:
    try:
        import strands_harness.models as harness_models
    except ImportError:
        return True
    normalized = normalize_model_ref(model_id)
    split_fn = getattr(harness_models, "_split_provider", None)
    provider, tail = (
        split_fn(normalized) if callable(split_fn) else normalized.partition("/")[::2]
    )
    if provider == "bedrock":
        bedrock_levels_fn = getattr(harness_models, "_bedrock_levels", None)
        if callable(bedrock_levels_fn):
            return effort in bedrock_levels_fn(tail)
    prov_cfg = getattr(harness_models, "_PROVIDERS", {}).get(provider)
    if prov_cfg is None:
        return True
    model_levels_fn = getattr(harness_models, "_model_levels", None)
    levels = (
        model_levels_fn(provider, tail, prov_cfg.thinking_levels)
        if callable(model_levels_fn)
        else prov_cfg.thinking_levels
    )
    return effort in levels


def _effort_supported_by_target(model_id: str, effort: str) -> bool:
    """True when the target model accepts ``effort`` without upstream ValueError/400."""
    if effort in _EFFORT_NO_THINKING:
        return True
    if not supports_reasoning(model_id):
        return False
    declared = declared_effort_levels(model_id)
    if declared is not None:
        return effort in declared
    return _harness_provider_supports_effort(model_id, effort)


def validate_routed_effort(
    pick: RoutingPick, candidates: list[RoutingCandidate]
) -> bool:
    """True when the pick effort may apply; False holds current (D-05)."""
    candidate = next((entry for entry in candidates if entry.id == pick.model), None)
    if candidate is None:
        return False
    if candidate.levels is not None and pick.effort not in candidate.levels:
        return False
    return _effort_supported_by_target(pick.model, pick.effort)


def default_levels_for_model(model_id: str) -> list[str]:
    """Derive supported effort levels for a setup candidate without prompting (D-02)."""
    supported = [
        lvl
        for lvl in ("low", "medium", "high")
        if _effort_supported_by_target(model_id, lvl)
    ]
    return supported or ["off"]
