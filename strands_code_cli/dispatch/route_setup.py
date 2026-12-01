"""Guided ``/route setup`` wizard and ``/route`` / ``/route validate`` handlers."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from strands_code_cli.platform_io import has_unsafe_chars
from strands_code_cli.ui.console import console, sanitize_display
from strands_code_cli.ui.output import print_plain, prompt_inline

if TYPE_CHECKING:
    from strands_code_cli.routing.strategy import RoutingState

_SETUP_DONE = "setup-done-pick"
"""Sentinel value for the Done entry ending tty candidate picking."""

_SETUP_ABORTED = "Setup cancelled — no changes written."

_ENGINE_LABELS = {
    "native": "Native TypeSafe API (needs TYPESAFE_API_KEY)",
    "decisions_api": "TypeSafe Decisions API (needs JEV_API_KEY)",
    "openrouter": "OpenRouter API (needs OPENROUTER_API_KEY at runtime)",
    "local": "Local Ollama daemon",
    "llm": "Direct LLM model call",
}
"""Display labels for the setup order builder (D-01, D-06)."""

_ENGINE_MODEL_DISPLAY = (
    ("decision_model", "openrouter"),
    ("local_model", "local"),
    ("native_model", "native"),
    ("decisions_api_model", "decisions_api"),
    ("llm_model", "llm"),
)


def _routing_holder(routing: RoutingState | None) -> RoutingState:
    """Loop-owned holder when present, else a throwaway off default."""
    from strands_code_cli.routing.strategy import RoutingState

    return routing if routing is not None else RoutingState(initial="off")


def _arch_is_chat(arch: object) -> bool:
    """True when the architecture allows chat (missing keys fail open)."""
    if not isinstance(arch, dict):
        return True
    for side in ("input_modalities", "output_modalities"):
        modalities = arch.get(side)
        if isinstance(modalities, list) and not any(
            isinstance(entry, str) and entry.lower() == "text" for entry in modalities
        ):
            return False
    return True


def _catalog_entry_prices(pricing: object) -> tuple[float | None, float | None]:
    """Per-1M (prompt, completion) prices; hostile shapes yield Nones."""
    if not isinstance(pricing, dict):
        return (None, None)
    try:
        if "prompt" in pricing and "completion" in pricing:
            return (
                float(pricing["prompt"]) * 1_000_000,
                float(pricing["completion"]) * 1_000_000,
            )
    except (TypeError, ValueError):
        pass
    return (None, None)


def _clean_catalog_model_id(raw: object) -> str | None:
    """Return stripped model id free of ANSI/control/Bidi/whitespace/comma chars."""
    if not isinstance(raw, str):
        return None
    stripped = raw.strip(" ")
    if not stripped or has_unsafe_chars(stripped, forbid_chars=","):
        return None
    clean = sanitize_display(stripped)
    if not clean or clean != stripped:
        return None
    return clean


def _arch_is_decision(arch: object) -> bool:
    """True when the architecture lists ``decisions`` in output modalities."""
    if not isinstance(arch, dict):
        return False
    modalities = arch.get("output_modalities")
    return isinstance(modalities, list) and any(
        isinstance(entry, str) and entry.lower() == "decisions" for entry in modalities
    )


def _has_positive_context(raw: object) -> bool:
    """True when ``raw`` parses as a strictly positive context length."""
    try:
        return float(raw) > 0  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def _catalog_label_and_sort(
    model_id: str, pricing: object, *, input_only: bool = False
) -> tuple[str, float]:
    """Return ``(display_label, sort_key)`` for one validated catalog entry."""
    in_price, out_price = _catalog_entry_prices(pricing)
    if in_price is None or out_price is None:
        return (f"{model_id} (price n/a)", float("inf"))
    label = f"{model_id} (${in_price:g}/${out_price:g} per 1M)"
    sort_key = in_price if input_only else (in_price + out_price)
    return (label, sort_key)


def _setup_catalog_entries(models: object) -> list[dict[str, Any]]:
    """Chat-capable catalog entries, validated and price-sorted (T-08-11)."""
    entries: list[dict[str, Any]] = []
    if not isinstance(models, list):
        return entries
    for model in models:
        if not isinstance(model, dict):
            continue
        model_id = _clean_catalog_model_id(model.get("id"))
        if model_id is None:
            continue
        lowered = model_id.lower()
        if "embed" in lowered or "rerank" in lowered:
            continue
        if not _arch_is_chat(model.get("architecture")):
            continue
        params = model.get("supported_parameters")
        structured = isinstance(params, list) and any(
            param in ("response_format", "structured_outputs") for param in params
        )
        label, sort_key = _catalog_label_and_sort(model_id, model.get("pricing"))
        entries.append(
            {"id": model_id, "label": label, "sort": sort_key, "structured": structured}
        )
    entries.sort(key=lambda entry: (entry["sort"], entry["id"]))
    return entries


def _setup_decision_entries(models: object) -> list[dict[str, Any]]:
    """Decision-capable catalog entries, validated and price-sorted (T-08-33)."""
    entries: list[dict[str, Any]] = []
    if not isinstance(models, list):
        return entries
    for model in models:
        if not isinstance(model, dict):
            continue
        model_id = _clean_catalog_model_id(model.get("id"))
        if model_id is None or model_id.startswith("~"):
            continue
        if not _has_positive_context(model.get("context_length", 0)):
            continue
        if not _arch_is_decision(model.get("architecture")):
            continue
        label, sort_key = _catalog_label_and_sort(
            model_id, model.get("pricing"), input_only=True
        )
        entries.append({"id": model_id, "label": label, "sort": sort_key})
    entries.sort(key=lambda entry: (entry["sort"], entry["id"]))
    return entries


def _typed_setup_choice(safe_options: list[tuple[Any, str]]) -> Any | None:
    prompt_inline(console, "Enter a number (empty aborts): ")
    try:
        typed = input().strip()
    except (KeyboardInterrupt, EOFError):
        return None
    if not typed:
        return None
    try:
        picked = int(typed)
    except ValueError:
        picked = -1
    if 1 <= picked <= len(safe_options):
        return safe_options[picked - 1][0]
    for value, label in safe_options:
        if typed == str(value) or typed.lower() == label.lower():
            return value
    return None


def _setup_ask(
    title: str, options: list[tuple[Any, str]], *, default: int = 0
) -> Any | None:
    """One setup choice: radio on tty, numbered typed prompt off-tty."""
    safe_title = sanitize_display(title)
    safe_options = [(value, sanitize_display(label)) for value, label in options]
    if sys.stdin.isatty():
        from strands_code_cli.ui.choice import radio_choice

        try:
            return radio_choice(safe_title, safe_options, default=default)
        except (RuntimeError, KeyboardInterrupt):
            return None
    print_plain(console, f"{safe_title}:")
    for pos, (_, label) in enumerate(safe_options, start=1):
        print_plain(console, f"  {pos}. {label}")
    return _typed_setup_choice(safe_options)


def _setup_confirm(prompt: str, *, default: bool) -> bool | None:
    """Yes/no setup prompt on any tty; empty takes the default."""
    hint = "Yes/no" if default else "yes/No"
    default_word = "yes" if default else "no"
    safe_prompt = sanitize_display(prompt)
    for attempt in range(2):
        prompt_inline(console, f"{safe_prompt} [{hint}] (empty takes {default_word}): ")
        try:
            typed = input().strip().lower()
        except (KeyboardInterrupt, EOFError):
            return None
        if not typed:
            return default
        if typed in ("y", "yes"):
            return True
        if typed in ("n", "no"):
            return False
        if attempt == 0:
            print_plain(console, "Answer yes or no (empty takes the default).")
    return None


def _setup_pick_candidates_tty(entries: list[dict[str, Any]]) -> list[str] | None:
    """Repeated radio over the remaining entries plus Done; None aborts."""
    picked: list[str] = []
    remaining = list(entries)
    while True:
        options = [
            (entry["id"], sanitize_display(entry["label"])) for entry in remaining
        ]
        options.append((_SETUP_DONE, "Done — finish picking"))
        choice = _setup_ask(
            "Pick a candidate model (cheapest first)",
            options,
            default=len(options) - 1 if picked else 0,
        )
        if choice is None:
            return None
        if choice == _SETUP_DONE:
            if not picked:
                print_plain(console, "Pick at least one candidate (ESC aborts).")
                continue
            return picked
        picked.append(choice)
        remaining = [entry for entry in remaining if entry["id"] != choice]
        if not remaining:
            return picked


def _parse_deduped_items(
    typed: str, known: set[str] | list[str]
) -> tuple[list[str], list[str]]:
    """Split a comma list preserving order and separate valid from unknown items."""
    parts = [part.strip() for part in typed.split(",") if part.strip()]
    deduped = list(dict.fromkeys(parts))
    valid = [item for item in deduped if item in known]
    unknown = [item for item in deduped if item not in known]
    return valid, unknown


def _filter_typed_candidate_ids(
    typed: str, known: set[str], attempt: int
) -> tuple[list[str] | None, bool]:
    """Return `(valid_ids, should_retry)` for one typed comma list attempt."""
    valid, unknown = _parse_deduped_items(typed, known)
    if unknown:
        shown_unknown = ", ".join(sanitize_display(piece) for piece in unknown)
        if attempt == 0:
            print_plain(
                console,
                f"Unknown model ids (not in the live catalog): {shown_unknown} — try again.",
            )
            return (None, True)
        print_plain(console, f"Dropping unknown ids: {shown_unknown}.")
    return (valid or None, False)


def _setup_pick_candidates_typed(entries: list[dict[str, Any]]) -> list[str] | None:
    """Off-tty candidates: comma-separated ids, validated, re-prompted once."""
    known = {entry["id"] for entry in entries}
    print_plain(console, "Candidate models (cheapest first):")
    for entry in entries:
        print_plain(console, f"  {sanitize_display(entry['label'])}")
    for attempt in range(2):
        prompt_inline(console, "Enter candidate ids, comma-separated (empty aborts): ")
        try:
            typed = input().strip()
        except (KeyboardInterrupt, EOFError):
            return None
        if not typed:
            return None
        valid, retry = _filter_typed_candidate_ids(typed, known, attempt)
        if retry:
            continue
        return valid
    return None


def _setup_prompt_model_id(prompt: str, *, default: str | None = None) -> str | None:
    """Prompt for one model id validated by ``valid_model_id`` (1 re-prompt)."""
    from strands_code_cli.routing.transports import valid_model_id

    for attempt in range(2):
        prompt_inline(console, prompt)
        try:
            typed = input().strip()
        except (KeyboardInterrupt, EOFError):
            return None
        if not typed:
            return default
        if valid_model_id(typed):
            return typed
        if attempt == 0:
            print_plain(
                console,
                "Invalid model id (whitespace or control characters) — try again.",
            )
            continue
        return None
    return None


def _setup_typed_id_list(prompt: str) -> list[str] | None:
    """Comma-separated ids with no catalog to check against (typed fallback)."""
    from strands_code_cli.routing.transports import valid_model_id

    for attempt in range(2):
        prompt_inline(console, f"{sanitize_display(prompt)} (empty aborts): ")
        try:
            typed = input().strip()
        except (KeyboardInterrupt, EOFError):
            return None
        if not typed:
            return None
        ids = list(
            dict.fromkeys(part.strip() for part in typed.split(",") if part.strip())
        )
        if not ids:
            return None
        if all(valid_model_id(item) for item in ids):
            return ids
        if attempt == 0:
            print_plain(
                console,
                "Invalid model id (whitespace or control characters) — try again.",
            )
            continue
        return None
    return None


def _pick_decision_typed(entries: list[dict[str, Any]]) -> str | None:
    known = {entry["id"] for entry in entries}
    print_plain(
        console, "Decision-model candidates (decisions catalog, cheapest first):"
    )
    for entry in entries:
        print_plain(console, f"  {sanitize_display(entry['label'])}")
    for attempt in range(2):
        prompt_inline(console, "Enter the decision model id (empty aborts): ")
        try:
            typed = input().strip()
        except (KeyboardInterrupt, EOFError):
            return None
        if not typed:
            return None
        if typed in known:
            return typed
        if attempt == 0:
            print_plain(
                console,
                f"Unknown decision model {sanitize_display(typed)!r} — pick one from the list above.",
            )
            continue
        return None
    return None


def _setup_pick_decision(
    entries: list[dict[str, Any]], *, typed_only: bool
) -> str | None:
    """Decision-model pick over decisions-catalog entries (D-06, T-08-34)."""
    if typed_only or not entries:
        msg = (
            "Decisions catalog unreachable — enter a decision model id manually."
            if typed_only
            else "No usable decision models in the live catalog — enter a decision model id manually."
        )
        print_plain(console, msg)
        return _setup_prompt_model_id("Decision model id (empty aborts): ")
    if sys.stdin.isatty():
        return _setup_ask(
            "Pick the decision model (explicit choice, no default)",
            [(entry["id"], sanitize_display(entry["label"])) for entry in entries],
        )
    return _pick_decision_typed(entries)


def _setup_local_model() -> str | None:
    """Local decision-model tag as pulled in Ollama (empty takes nimble)."""
    return _setup_prompt_model_id(
        "Local decision model tag as pulled in Ollama [nimble] (empty takes nimble): ",
        default="nimble",
    )


def _pick_remaining_fallbacks(available: list[str], primary: str) -> list[str] | None:
    """Append optional fallback engines in TTY order."""
    order = [primary]
    remaining = [name for name in available if name != primary]
    while remaining:
        options = [(name, _ENGINE_LABELS[name]) for name in remaining]
        options.append((_SETUP_DONE, "Done — no more fallbacks"))
        choice = _setup_ask("Add a fallback engine", options, default=len(options) - 1)
        if choice is None:
            return None
        if choice == _SETUP_DONE:
            return order
        order.append(choice)
        remaining = [name for name in remaining if name != choice]
    return order


def _setup_pick_order_tty(available: list[str]) -> list[str] | None:
    """Order builder on tty: primary radio, then fallback radios plus Done."""
    primary = _setup_ask(
        "Primary decision engine",
        [(name, _ENGINE_LABELS[name]) for name in available],
    )
    if primary is None:
        return None
    return _pick_remaining_fallbacks(available, primary)


def _parse_typed_order_attempt(
    typed: str, available: list[str], attempt: int
) -> tuple[list[str] | None, bool]:
    names, unknown = _parse_deduped_items(typed, available)
    if unknown:
        if attempt == 0:
            shown_unknown = ", ".join(sanitize_display(name) for name in unknown)
            print_plain(console, f"Unknown engines: {shown_unknown} — try again.")
            return (None, True)
        return (None, False)
    return (names or None, False)


def _setup_pick_order_typed(available: list[str]) -> list[str] | None:
    """Order builder off-tty: typed comma list, one re-prompt, fail-closed."""
    print_plain(console, "Available engines:")
    for name in available:
        print_plain(console, f"  {name} — {_ENGINE_LABELS[name]}")
    for attempt in range(2):
        prompt_inline(
            console, "Enter engines in try order, comma-separated (empty aborts): "
        )
        try:
            typed = input().strip()
        except (KeyboardInterrupt, EOFError):
            return None
        if not typed:
            return None
        names, retry = _parse_typed_order_attempt(typed, available, attempt)
        if retry:
            continue
        return names
    return None


def _setup_engine_order() -> list[str] | None:
    """Order proposal auto-detecting keyed engines plus 5-engine builder."""
    from strands_code_cli.routing.validate import (
        decisions_api_engine_ready,
        local_engine_ready,
        native_engine_ready,
    )

    proposal: list[str] = []
    if native_engine_ready():
        proposal.append("native")
    if decisions_api_engine_ready():
        proposal.append("decisions_api")
    proposal.extend(["openrouter", "local"])
    print_plain(
        console,
        f"Proposed engine order: {', '.join(proposal)}.",
    )
    if not local_engine_ready(None, "nimble"):
        print_plain(
            console,
            "Note: local Ollama daemon not ready for nimble "
            "(down, outdated, or tag not pulled) — "
            "the local link will skip until it is.",
        )
    use_proposal = _setup_confirm("Use this order?", default=True)
    if use_proposal is None:
        return None
    if use_proposal:
        return proposal
    available = ["native", "decisions_api", "openrouter", "local", "llm"]
    if sys.stdin.isatty():
        return _setup_pick_order_tty(available)
    return _setup_pick_order_typed(available)


def _setup_pick_native_model() -> str | None:
    """Pinned Jev pick: full-semver pin plus the explicit alias (D-05)."""
    from strands_code_cli.routing.strategy import NATIVE_JEV_ALIAS, NATIVE_JEV_PIN

    picked = _setup_ask(
        "Pick the native Jev model (pin recommended)",
        [
            (NATIVE_JEV_PIN, f"{NATIVE_JEV_PIN} (pinned build, recommended)"),
            (NATIVE_JEV_ALIAS, f"{NATIVE_JEV_ALIAS} (moving alias — may drift)"),
        ],
    )
    if picked == NATIVE_JEV_ALIAS:
        print_plain(
            console,
            f"Warning: {NATIVE_JEV_ALIAS} is a moving alias — it can resolve "
            "to a new build without notice; every verdict logs the serving "
            "snapshot so drift stays visible.",
        )
    return picked


def _setup_directives() -> str | None:
    """Directive lines until a blank line; empty needs an explicit confirm."""
    print_plain(console, "Enter one directive per line; a blank line finishes.")
    lines: list[str] = []
    while True:
        try:
            line = input()
        except (KeyboardInterrupt, EOFError):
            return None
        if not line.strip():
            break
        lines.append(line)
    if not lines:
        prompt_inline(
            console, "No directives — write the strategy anyway? [yes to confirm]: "
        )
        try:
            confirm = input().strip().lower()
        except (KeyboardInterrupt, EOFError):
            return None
        return "" if confirm in ("y", "yes") else None
    return "\n".join(lines)


def _prefix_openrouter_candidates(candidates: list[str]) -> list[str]:
    """Prefix OpenRouter catalog picks with ``litellm/openrouter/`` (D-02)."""
    return [
        cid
        if cid.lower().startswith("litellm/openrouter/")
        else f"litellm/openrouter/{cid}"
        for cid in candidates
    ]


def _setup_gather_candidates(
    order: list,
) -> tuple[list[str], object, list[dict[str, Any]]] | None:
    """Fetch catalogs and pick candidates; None aborts with session unchanged."""
    from strands_code_cli.cost.live_pricing import (
        fetch_openrouter_decision_models,
        fetch_openrouter_models,
    )

    try:
        models = fetch_openrouter_models()
    except Exception:
        models = None
    entries = _setup_catalog_entries(models)
    decision_models = None
    if "openrouter" in order:
        try:
            decision_models = fetch_openrouter_decision_models()
        except Exception:
            decision_models = None
    decision_entries = _setup_decision_entries(decision_models)
    if entries:
        candidates = (
            _setup_pick_candidates_tty(entries)
            if sys.stdin.isatty()
            else _setup_pick_candidates_typed(entries)
        )
        if candidates is not None:
            candidates = _prefix_openrouter_candidates(candidates)
    else:
        print_plain(
            console,
            "Live catalog unreachable — enter model ids manually "
            "(check spelling carefully).",
        )
        candidates = _setup_typed_id_list("Candidate model ids, comma-separated")
    if candidates is None:
        return None
    return (candidates, decision_models, decision_entries)


def _setup_decisions_api_model() -> str | None:
    """Prompt for decisions_api model id (empty takes default)."""
    from strands_code_cli.routing.transports import DECISIONS_API_DEFAULT_MODEL

    return _setup_prompt_model_id(
        f"Decisions API model id [{DECISIONS_API_DEFAULT_MODEL}] (empty takes default): ",
        default=DECISIONS_API_DEFAULT_MODEL,
    )


def _setup_llm_model() -> str | None:
    """Prompt for LLM routing model id (e.g. openai/gpt-4o-mini; empty aborts)."""
    return _setup_prompt_model_id(
        "LLM routing model id (e.g. openai/gpt-4o-mini, empty aborts): "
    )


def _setup_gather_engine_models(
    order: list,
    decision_entries: list[dict[str, Any]],
    decision_models: object,
) -> dict[str, str] | None:
    """Pick per-engine models for listed engines; None aborts unchanged."""
    pickers: list[tuple[str, str, Any]] = [
        (
            "openrouter",
            "decision_model",
            lambda: _setup_pick_decision(
                decision_entries, typed_only=decision_models is None
            ),
        ),
        ("local", "local_model", _setup_local_model),
        ("native", "native_model", _setup_pick_native_model),
        ("decisions_api", "decisions_api_model", _setup_decisions_api_model),
        ("llm", "llm_model", _setup_llm_model),
    ]
    selected = set(order)
    models: dict[str, str] = {}
    for engine_name, yaml_key, fn in pickers:
        if engine_name not in selected:
            continue
        picked = fn()
        if picked is None:
            return None
        models[yaml_key] = picked
    return models


def _format_setup_summary(
    scope: str,
    path: object,
    candidates: list[str],
    order: list[str],
    engine_models: dict[str, str],
) -> str:
    noun = "candidate" if len(candidates) == 1 else "candidates"
    model_bits = [
        f"{label} {sanitize_display(engine_models[key])}"
        for key, label in _ENGINE_MODEL_DISPLAY
        if key in engine_models
    ]
    models_bit = f" ({', '.join(model_bits)})" if model_bits else ""
    return (
        f"Routing strategy saved ({scope}): {path}\n"
        f"{len(candidates)} {noun}, engine order {', '.join(order)}"
        f"{models_bit}.\n"
        "Manual /model always wins over routing.\n"
        "Run /route validate to check the file."
    )


def _setup_finalize(
    scope: str,
    order: list,
    candidates: list[str],
    engine_models: dict[str, str],
    *,
    routing: RoutingState | None = None,
) -> str:
    """Confirm notes/directives, write the strategy, enable routing, report outcome."""
    from strands_code_cli.routing.core import default_levels_for_model
    from strands_code_cli.routing.strategy import save_strategy

    skip_notes = _setup_confirm(
        "Print a one-line note when a listed engine is skipped", default=True
    )
    if skip_notes is None:
        return _SETUP_ABORTED
    directives = _setup_directives()
    if directives is None:
        return _SETUP_ABORTED
    payload: dict[str, Any] = {
        "candidates": [
            {"id": candidate, "levels": default_levels_for_model(candidate)}
            for candidate in candidates
        ],
        "directives": directives,
        "engine": {"order": order, "skip_notes": skip_notes, **engine_models},
    }
    try:
        path = save_strategy(payload, scope)
    except (ValueError, OSError) as exc:
        return f"Setup failed — {exc} (nothing written)."
    if routing is not None and candidates:
        routing.set("on")
    return _format_setup_summary(scope, path, candidates, order, engine_models)


def _route_setup_message(routing: RoutingState | None = None) -> str:
    """Guided ``/route setup``: scope, order, candidates, models, directives."""
    scope = _setup_ask(
        "Where should the strategy live",
        [
            ("global", "Global — all repos"),
            ("repo", "This repo only (./.agent/routing.yaml)"),
        ],
    )
    if scope is None:
        return _SETUP_ABORTED
    order = _setup_engine_order()
    if order is None:
        return _SETUP_ABORTED
    gathered = _setup_gather_candidates(order)
    if gathered is None:
        return _SETUP_ABORTED
    candidates, decision_models, decision_entries = gathered
    engine_models = _setup_gather_engine_models(
        order, decision_entries, decision_models
    )
    if engine_models is None:
        return _SETUP_ABORTED
    return _setup_finalize(scope, order, candidates, engine_models, routing=routing)


def _append_native_ping_result(
    report: Any, native_model: str, result: Any, native_pin: str
) -> None:
    if result.answers is not None:
        snapshot = result.model or native_model
        report.lines.append(f"native: engine ok (snapshot {snapshot})")
        return
    error = result.error or "no answer"
    if error in ("HTTP 401", "HTTP 403"):
        report.valid = False
        report.lines.append(f"native: INVALID — TypeSafe key rejected ({error})")
        report.lines.append(
            "fix: set TYPESAFE_API_KEY to a valid key and re-run /route validate"
        )
    elif error == "HTTP 400":
        report.valid = False
        report.lines.append(
            f"native: INVALID — unknown native model {native_model!r} ({error})"
        )
        report.lines.append(
            f"fix: set engine.native_model to {native_pin} and re-run /route validate"
        )
    else:
        report.lines.append(
            f"note: native ping inconclusive ({error}) — file checks stand; "
            "re-run /route validate to retry"
        )


def _route_validate_message() -> str:
    """File validity report plus a conditional native live-ping (D-07)."""
    from strands_code_cli.routing.core import decide_via_typesafe
    from strands_code_cli.routing.strategy import NATIVE_JEV_PIN, load_strategy
    from strands_code_cli.routing.validate import native_engine_ready, validate_strategy

    report = validate_strategy()
    if not report.valid:
        return report.format()
    strategy = load_strategy()
    if strategy is None or "native" not in (strategy.engine.order or []):
        return report.format()
    if not native_engine_ready():
        report.lines.append(
            "note: native ping skipped (no TypeSafe key in the environment)"
        )
        return report.format()
    result = decide_via_typesafe(
        native_model=strategy.engine.native_model or "",
        state={"ask": "validate", "directives": "", "side": False},
        questions={
            "ping": {
                "type": "choice",
                "instructions": "Which option?",
                "criteria": {"a": "first", "b": "second"},
            }
        },
    )
    _append_native_ping_result(
        report, strategy.engine.native_model or "", result, NATIVE_JEV_PIN
    )
    return report.format()


def _route_message(rest: str, routing: RoutingState | None) -> str:
    """Handle /route: toggle, status, guided setup, and validation."""
    from strands_code_cli.routing.strategy import (
        ROUTE_USAGE,
        load_strategy,
        route_status_text,
    )

    holder = _routing_holder(routing)
    verb = rest.strip().lower()
    if not verb or verb == "status":
        try:
            strategy = load_strategy()
        except ValueError:
            strategy = None
        return route_status_text(holder, strategy)
    if verb in ("on", "off"):
        return holder.set(verb)
    if verb == "setup":
        return _route_setup_message(holder)
    if verb == "validate":
        return _route_validate_message()
    return ROUTE_USAGE
