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

CANONICAL_EFFORT_ORDER: tuple[str, ...] = (
    "off",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)
"""Canonical ordered effort scale used for 1-RTT union & nearest-rank snapping."""

CANONICAL_EFFORT_SET: frozenset[str] = frozenset(CANONICAL_EFFORT_ORDER) | {"auto"}
"""Full canonical effort set including unranked ``auto``."""


def ordered_union_effort_levels(candidates: list[RoutingCandidate]) -> list[str]:
    """Ordered canonical union of candidate levels, or [] when all have <= 1."""
    if all(len(c.levels or []) <= 1 for c in candidates):
        return []
    present = {lvl for c in candidates for lvl in (c.levels or [])}
    union = [lvl for lvl in CANONICAL_EFFORT_ORDER if lvl in present]
    if "auto" in present:
        union.append("auto")
    return union


def build_unified_effort_question(
    *, levels: list[str], directives: str
) -> dict[str, Any]:
    """Build the 1-RTT pick_effort choice question over the ordered union (D-04)."""
    shaped = directives[:ASK_TRUNCATE_CHARS] if directives else ""
    return {
        "type": "choice",
        "instructions": (
            "How much thinking depth does the ask in `ask` need "
            "for the chosen model? Judge the ask, not its length. " + shaped
        ),
        "criteria": {lvl: _EFFORT_CRITERIA.get(lvl, lvl) for lvl in levels},
    }


def project_effort_probabilities(
    probs: dict[str, float], candidate_levels: list[str]
) -> tuple[str, float] | None:
    """Project and renormalize 1-RTT effort probabilities onto candidate_levels."""
    subset = {lvl: float(probs[lvl]) for lvl in candidate_levels if lvl in probs}
    total = sum(subset.values())
    if total <= 0.0:
        return None
    renorm = {lvl: val / total for lvl, val in subset.items()}
    top, top_prob = sorted(renorm.items(), key=lambda item: (-item[1], item[0]))[0]
    return (top, float(top_prob))


def snap_effort_choice(choice: str, candidate_levels: list[str]) -> str | None:
    """Keep exact level or snap to nearest-rank canonical level in candidate_levels."""
    if choice in candidate_levels:
        return choice
    if choice not in CANONICAL_EFFORT_ORDER:
        return None
    target_idx = CANONICAL_EFFORT_ORDER.index(choice)
    ranked_candidates = [
        lvl for lvl in candidate_levels if lvl in CANONICAL_EFFORT_ORDER
    ]
    if not ranked_candidates:
        return None
    return min(
        ranked_candidates,
        key=lambda lvl: (
            abs(CANONICAL_EFFORT_ORDER.index(lvl) - target_idx),
            CANONICAL_EFFORT_ORDER.index(lvl),
        ),
    )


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
