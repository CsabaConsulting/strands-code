"""Routing question builders, cost delta & transcript formatting helpers."""

from __future__ import annotations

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


def build_decision_state(*, ask: str, directives: str, side: bool) -> dict[str, Any]:
    """Build the Decision-API state for one ask (T-08-23)."""
    return {
        "ask": ask[:ASK_TRUNCATE_CHARS],
        "directives": directives[:ASK_TRUNCATE_CHARS] if directives else "",
        "side": side,
    }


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


def route_cost_delta(new_model: str, prev_model: str, ask: str) -> str:
    """``+0.0123``-style per-ask delta of new vs prev, or ``n/a``."""
    try:
        estimate = estimate_messages_tokens(
            [{"role": "user", "content": [{"text": ask}]}]
        )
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
) -> str:
    """One transcript line for a routed ask (D-12)."""
    delta = route_cost_delta(model, prev_model, ask)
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
