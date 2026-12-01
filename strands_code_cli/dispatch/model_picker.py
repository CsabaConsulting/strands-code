"""Interactive ``/model`` picker, validation, and routing warn dialog."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from strands_code_cli.ui.console import console, sanitize_display
from strands_code_cli.ui.output import prompt_inline

if TYPE_CHECKING:
    from strands_code_cli.routing.strategy import RoutingState

_MODEL_USAGE = "Usage: /model [provider/name|id|ARN]"
_MODEL_CUSTOM = "custom-model-id"
_MODEL_BACK = "back-one-level"
_MODEL_CANCEL = "cancel-stay-with-current"

_SDK_EXTRA_HINTS = {
    "litellm": "litellm",
    "openrouter": "litellm",
    "bedrock": "agentcore",
    "bedrock-mantle": "openai",
    "google": "gemini",
    "openai": "openai",
    "anthropic": "anthropic",
    "meta": "meta",
    "ollama": "ollama",
}
"""Optional-extra install hints keyed by provider prefix."""

ModelTree = list[tuple[str, list[tuple[str, list[tuple[str, list[str]]]]]]]
"""Vendor → family → [(base, routes)] nesting from build_model_tree."""


def _sdk_hint(selection: str) -> str:
    """Install hint for a missing provider SDK (ImportError path)."""
    if selection.startswith("arn:") or "/" not in selection:
        provider = "bedrock"
    else:
        provider = selection.split("/", 1)[0].lower()
    extra = _SDK_EXTRA_HINTS.get(provider)
    if extra is None:
        return " (provider SDK not installed)"
    return f" (install the '{extra}' extra: pip install strands-code-agent[{extra}])"


def _model_count_label(name: str, count: int) -> str:
    """Picker label with correct singular/plural ("moonshot (1 model)")."""
    noun = "model" if count == 1 else "models"
    return f"{name} ({count} {noun})"


def _model_list_message(tree: ModelTree, seen: list) -> tuple[str, str | None]:
    """Render the off-tty bare-/model catalog listing."""
    if not seen:
        return ("reply", f"No models discovered offline. {_MODEL_USAGE}")
    lines = ["Available models:"]
    for vendor, families in tree:
        lines.append(f"  {vendor}:")
        for family, models in families:
            lines.append(f"    {family}:")
            for base, routes in models:
                if len(routes) == 1:
                    lines.append(f"      {routes[0]}")
                else:
                    lines.append(f"      {base}:")
                    lines.extend(f"        {route}" for route in routes)
    lines.append(f"Custom: {_MODEL_USAGE}")
    return ("reply", "\n".join(lines))


def _ask_radio(title, items, default):
    """One radio prompt; RuntimeError (closed stdin) answers None."""
    from strands_code_cli.ui.choice import radio_choice

    try:
        return radio_choice(title, items, default=default)
    except RuntimeError:
        return None


def _default_index(items, contains):
    """First index whose item contains the current model, else 0."""
    return next((i for i, item in enumerate(items) if contains(item)), 0)


def _select_with_fallback(
    selected: object, candidates: list[str], items: list[Any], contains: Any
) -> int:
    if selected in candidates:
        return candidates.index(selected)  # type: ignore[arg-type]
    return _default_index(items, contains)


class _ModelCascade:
    """Bare-/model tty cascade: vendor → family → base → route with Back."""

    def __init__(self, tree: ModelTree, current_model: str | None) -> None:
        self._tree = tree
        self._current = current_model
        self._picks: list = [None, None, None]
        self._stage = 0
        self._backing = False
        self._vendor = ""
        self._family = ""

    def run(self) -> tuple:
        """Drive stages until one returns the final action tuple."""
        stage_handlers = (
            self._stage_vendor,
            self._stage_family,
            self._stage_model,
            self._stage_route,
        )
        while True:
            done = stage_handlers[self._stage]()
            if done is not None:
                return done

    def _vendor_contains_current(self, vf: tuple[str, list]) -> bool:
        return any(
            self._current in routes for _, models in vf[1] for _, routes in models
        )

    def _stage_vendor(self) -> tuple | None:
        """Pick the vendor (top level: cancel or custom instead of Back)."""
        items = [
            (v, _model_count_label(v, sum(len(m) for _, m in f))) for v, f in self._tree
        ]
        default = _select_with_fallback(
            self._picks[0],
            [v for v, _ in items],
            self._tree,
            self._vendor_contains_current,
        )
        cancel_label = (
            f"Cancel (stay with {self._current})" if self._current else "Cancel"
        )
        picked = _ask_radio(
            "Select vendor",
            items
            + [(_MODEL_CUSTOM, "Custom model id / ARN / endpoint…")]
            + [(_MODEL_CANCEL, cancel_label)],
            default,
        )
        if picked is None or picked == _MODEL_CANCEL:
            return ("reply", "Model unchanged.")
        if picked == _MODEL_CUSTOM:
            return ("reply", f"Enter a custom model as: {_MODEL_USAGE}")
        self._vendor = picked
        self._picks = [self._vendor, None, None]
        self._backing = False
        self._stage = 1
        return None

    def _step_single_or_back(self, back_stage: int, next_pick: Any, slot: int) -> None:
        if self._backing:
            self._stage = back_stage
            return
        if slot == 1:
            self._family = next_pick
        self._picks[slot] = next_pick
        self._stage = slot + 1

    def _stage_family(self) -> tuple | None:
        """Pick the vendor family (single family auto-advances)."""
        families = next(f for v, f in self._tree if v == self._vendor)
        if len(families) == 1:
            self._step_single_or_back(0, families[0][0], 1)
            return None
        self._backing = False
        names = [name for name, _ in families]
        default = _select_with_fallback(
            self._picks[1],
            names,
            families,
            lambda fm: any(self._current in routes for _, routes in fm[1]),
        )
        picked = _ask_radio(
            f"Select {self._vendor} family",
            [(name, _model_count_label(name, len(m))) for name, m in families]
            + [(_MODEL_BACK, "← Back to vendors")],
            default,
        )
        if picked is None:
            return ("reply", "Model unchanged.")
        if picked == _MODEL_BACK:
            self._backing = True
            self._stage = 0
            return None
        self._family = picked
        self._picks[1:] = [self._family, None]
        self._stage = 2
        return None

    def _family_models(self) -> list[tuple[str, list[str]]]:
        """Return `(base, routes)` pairs for the currently chosen vendor and family."""
        families = next(f for v, f in self._tree if v == self._vendor)
        return next(m for name, m in families if name == self._family)

    def _stage_model(self) -> tuple | None:
        """Pick the base model (single base auto-advances)."""
        models = self._family_models()
        if len(models) == 1:
            self._step_single_or_back(1, models[0][0], 2)
            return None
        self._backing = False
        bases = [b for b, _ in models]
        default = _select_with_fallback(
            self._picks[2],
            bases,
            models,
            lambda br: self._current in br[1],
        )
        options = [
            (b, b if len(r) == 1 else f"{b} ({len(r)} routes)") for b, r in models
        ]
        options.append((_MODEL_BACK, "← Back to families"))
        picked = _ask_radio(
            f"Select {self._vendor} {self._family} model", options, default
        )
        if picked is None:
            return ("reply", "Model unchanged.")
        if picked == _MODEL_BACK:
            self._backing = True
            self._stage = 1
            return None
        self._picks[2] = picked
        self._stage = 3
        return None

    def _stage_route(self) -> tuple | None:
        """Pick the route for the base (single route resolves directly)."""
        from strands_code_cli.model.discovery import route_label
        from strands_code_cli.model.model_switch import normalize_model_ref

        routes = next(r for b, r in self._family_models() if b == self._picks[2])
        if len(routes) == 1:
            return ("model", normalize_model_ref(routes[0]))
        options = [(route, route_label(route)) for route in routes]
        options.append((_MODEL_BACK, "← Back to models"))
        picked = _ask_radio(f"Select route for {self._picks[2]}", options, 0)
        if picked is None:
            return ("reply", "Model unchanged.")
        if picked == _MODEL_BACK:
            self._backing = True
            self._stage = 2
            return None
        return ("model", normalize_model_ref(picked))


_UNSET = object()


def _resolve_meta_candidate(target: str, *, base_url: Any = _UNSET) -> None:
    from strands_code_cli.model.model_switch import (
        normalize_model_ref,
        scoped_base_url,
    )
    from strands_code_cli.model.provider_config import ProviderConfig
    from strands_code_cli.model.provider_id import provider_of
    from strands_code_cli.model.resolve import build_meta_model

    scoped_url: str | None = None
    if base_url is _UNSET:
        try:
            cfg = ProviderConfig.load()
            owner = (
                provider_of(normalize_model_ref(cfg.model), unwrap_litellm=True)
                if cfg.model
                else None
            )
            scoped_url = scoped_base_url(cfg.base_url, owner, target)
        except ValueError:
            pass
    else:
        scoped_url = base_url
    build_meta_model(target, base_url=scoped_url)


def _validate_model_selection(target: str) -> Any:
    """Validate a ``/model <id>`` target with scoped ProviderConfig endpoint settings."""
    from strands_harness.defaults import DEFAULT_MODEL

    from strands_code_cli.model.model_switch import (
        _provider_of,
        normalize_model_ref,
        scoped_base_url,
        upstream_supports_meta,
    )
    from strands_code_cli.model.provider_config import ProviderConfig
    from strands_code_cli.model.provider_id import provider_of
    from strands_code_cli.model.resolve import (
        effective_api_mode_for,
        resolve_harness_model,
    )

    try:
        cfg = ProviderConfig.load()
    except ValueError:
        cfg = ProviderConfig()
    owner_provider = (
        provider_of(normalize_model_ref(cfg.model), unwrap_litellm=True)
        if cfg.model
        else None
    )
    scoped = scoped_base_url(cfg.base_url, owner_provider, target)
    if _provider_of(target) == "meta" and not upstream_supports_meta():
        return _resolve_meta_candidate(target, base_url=scoped)
    eff_mode = effective_api_mode_for(target, base_url=scoped, api_mode=cfg.api_mode)
    return resolve_harness_model(
        target, DEFAULT_MODEL, base_url=scoped, api_mode=eff_mode
    )


def _model_message(rest: str, current_model: str | None) -> tuple:
    """Handle /model: validate a selection or offer the discovered list."""
    from strands_code_cli.model.discovery import build_model_tree, discover_models
    from strands_code_cli.model.model_switch import normalize_model_ref

    if not rest:
        configured = [current_model] if current_model else []
        options, _offline = discover_models(configured=configured)
        seen = list(dict.fromkeys(configured + options))
        tree = build_model_tree(seen)
        if sys.stdin.isatty():
            return _ModelCascade(tree, current_model).run()
        return _model_list_message(tree, seen)
    selection = rest.strip()
    target = normalize_model_ref(selection)
    try:
        _validate_model_selection(target)
    except ValueError as exc:
        return ("reply", f"Unknown model {selection!r}: {exc}")
    except ImportError as exc:
        return ("reply", f"Cannot use model {selection!r}: {exc}{_sdk_hint(selection)}")
    return ("model", target)


def _routing_warns(routing: RoutingState | None) -> bool:
    """True when a /model selection must pass the warn-and-cancel dialog."""
    from strands_code_cli.routing.strategy import warn_applies

    return warn_applies(routing)


def _model_warn_action(selection: str) -> tuple:
    """Warn-and-cancel around a /model selection while routing is on."""
    from strands_code_cli.routing.strategy import MODEL_ROUTING_KEEP_REPLY

    safe_selection = sanitize_display(selection)

    def _keep() -> tuple:
        return ("reply", MODEL_ROUTING_KEEP_REPLY)

    if sys.stdin.isatty():
        from strands_code_cli.ui.choice import radio_choice

        try:
            picked = radio_choice(
                f"Switch to {safe_selection}? This turns routing off.",
                [
                    ("proceed", "Switch — turn routing off"),
                    ("cancel", "Cancel — keep routing"),
                ],
                default=1,
            )
        except (RuntimeError, KeyboardInterrupt):
            return _keep()
        return ("model", selection) if picked == "proceed" else _keep()
    prompt_inline(
        console,
        f"Switch to {safe_selection}? This turns routing off. "
        "[yes to switch, anything else keeps routing]: ",
    )
    try:
        typed = input().strip().lower()
    except (KeyboardInterrupt, EOFError):
        return _keep()
    return ("model", selection) if typed in ("y", "yes") else _keep()
