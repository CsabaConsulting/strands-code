"""Routing question builders, cost delta & transcript formatting helpers."""

from __future__ import annotations

import time
from typing import Any

from strands_code_cli.cost.cost_context import (
    confidence_cell,
    cost_for,
    estimate_messages_tokens,
)
from strands_code_cli.routing.strategy import RoutingCandidate
from strands_code_cli.routing.transports import ASK_TRUNCATE_CHARS, TRUNCATION_MARKER

_MODEL_INSTRUCTIONS_BASE = (
    "Which candidate model should serve the ask in `ask`? "
    "Judge the ask, not its length. "
)

WARM_CACHE_TTL_SECONDS = 300.0
"""Idle TTL window (seconds) for an active warm prefix cache (D-01)."""

WARM_CACHE_MIN_TOKENS = 4096
"""Minimum accumulated history tokens for warm prefix-cache economics (D-01)."""


def is_warm_prefix_cache(
    last_turn_monotonic: float | None,
    context_tokens: int,
    *,
    now: float | None = None,
) -> bool:
    """Return True iff history meets both the token floor and 300s TTL (D-01)."""
    if (
        last_turn_monotonic is None
        or isinstance(last_turn_monotonic, bool)
        or context_tokens < WARM_CACHE_MIN_TOKENS
    ):
        return False
    elapsed = (time.monotonic() if now is None else now) - last_turn_monotonic
    return 0.0 <= elapsed <= WARM_CACHE_TTL_SECONDS


def build_decision_state(
    *,
    ask: str,
    directives: str,
    side: bool,
    prev_model: str | None = None,
    prev_effort: str | None = None,
    prev_turn_failed: bool = False,
    consecutive_failures: int = 0,
) -> dict[str, Any]:
    """Build the Decision-API state for one ask (T-08-23, D-03)."""
    state: dict[str, Any] = {
        "ask": ask[:ASK_TRUNCATE_CHARS],
        "directives": directives[:ASK_TRUNCATE_CHARS] if directives else "",
        "side": side,
    }
    if prev_model is not None:
        state["prev_model"] = prev_model[:200]
        state["prev_effort"] = (
            prev_effort[:50] if isinstance(prev_effort, str) and prev_effort else None
        )
        state["prev_turn_failed"] = bool(prev_turn_failed)
        state["consecutive_failures"] = max(0, int(consecutive_failures))
    return state


def _criteria_text(candidate: RoutingCandidate) -> str:
    """One criteria prose line: criteria, else note, tier, or the id."""
    for text in (candidate.criteria, candidate.note, candidate.tier):
        if isinstance(text, str) and text.strip():
            return text.strip()[:500]
    return candidate.id[:500]


def build_model_question(
    *, candidates: list[RoutingCandidate], directives: str
) -> dict[str, Any]:
    """Build the pick_model choice question (D-02, D-07)."""
    shaped = directives[:ASK_TRUNCATE_CHARS] if directives else ""
    return {
        "type": "choice",
        "instructions": _MODEL_INSTRUCTIONS_BASE + shaped,
        "criteria": {
            candidate.id: _criteria_text(candidate) for candidate in candidates
        },
    }


_EFFORT_CRITERIA = {
    "auto": "Let the model decide how much thinking this ask needs",
    "off": "Answer directly with no thinking budget",
    "minimal": "Minimal thinking for trivial asks answerable at a glance",
    "low": "Light thinking for simple asks with a clear answer",
    "medium": "Moderate thinking for everyday implementation and debugging",
    "high": "Deep thinking for complex refactors and multi-step work",
    "xhigh": "Extended thinking for the hardest asks needing careful reasoning",
    "max": "Maximum thinking budget for the most demanding asks",
}
"""Fixed code-side prose per known effort level (the harness Effort set)."""


def build_effort_question(
    *, candidate: RoutingCandidate, directives: str
) -> dict[str, Any]:
    """Build the pick_effort choice question over one candidate (D-05, D-15)."""
    shaped = directives[:ASK_TRUNCATE_CHARS] if directives else ""
    return {
        "type": "choice",
        "instructions": (
            f"How much thinking budget does the ask in `ask` need "
            f"on {candidate.id}? "
            "Judge the ask, not its length. " + shaped
        ),
        "criteria": {
            level: _EFFORT_CRITERIA.get(level, level)
            for level in candidate.levels or []
        },
    }


def _turn_cost_estimate(
    model_id: str,
    ask_tokens: int,
    context_tokens: int,
    *,
    warm_read: bool,
) -> float | None:
    """Estimate one turn's USD cost under warm cache read vs cold write (D-02)."""
    if warm_read:
        return cost_for(
            context_tokens + ask_tokens,
            ask_tokens,
            model_id,
            cache_read_tokens=context_tokens,
        )
    return cost_for(
        context_tokens + ask_tokens,
        ask_tokens,
        model_id,
        cache_write_tokens=context_tokens,
    )


def route_cost_delta(
    new_model: str,
    prev_model: str,
    ask: str,
    *,
    context_tokens: int = 0,
    warm: bool = False,
) -> str:
    """``+0.0123``-style per-ask delta of new vs prev, or ``n/a``."""
    try:
        estimate = estimate_messages_tokens(
            [{"role": "user", "content": [{"text": ask}]}]
        )
        if warm and context_tokens >= WARM_CACHE_MIN_TOKENS:
            prev_cost = _turn_cost_estimate(
                prev_model, estimate, context_tokens, warm_read=True
            )
            new_cost = (
                prev_cost
                if new_model == prev_model
                else _turn_cost_estimate(
                    new_model, estimate, context_tokens, warm_read=False
                )
            )
        else:
            new_cost = cost_for(estimate, estimate, new_model)
            prev_cost = cost_for(estimate, estimate, prev_model)
    except Exception:
        return "n/a"
    if new_cost is None or prev_cost is None:
        return "n/a"
    return f"{new_cost - prev_cost:+.4f}"


def format_routed_line(
    *,
    model: str,
    effort: str,
    model_confidence: float | None,
    effort_confidence: float | None = None,
    tie_break: bool = False,
    truncated: bool = False,
    prev_model: str,
    ask: str,
    side: bool = False,
    context_tokens: int = 0,
    warm: bool = False,
) -> str:
    """One transcript line for a routed ask (D-12)."""
    delta = route_cost_delta(
        model, prev_model, ask, context_tokens=context_tokens, warm=warm
    )
    head = "Routed (btw)" if side else "Routed"
    line = (
        f"{head} \u2192 {model} ({effort}): "
        f"model {confidence_cell(model_confidence)}, "
        f"effort {confidence_cell(effort_confidence)} "
        f"\u00b7 ~${delta}/ask vs {prev_model}"
    )
    if tie_break:
        line += " \u00b7 tie-break (cheaper of near-tie)"
    if truncated:
        line += f" \u00b7 {TRUNCATION_MARKER}"
    return line


def format_hold_line(*, current: str, detail: str) -> str:
    """Hold-current note with the reason detail (D-08, D-16)."""
    return f"Routing held on {current} ({detail}; retrying next ask)"
