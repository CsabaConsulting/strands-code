"""Custom CLI ``subagent`` tool wrapper with live-model inheritance and CLI hooks (D-01, D-08).

# Upstream: strands-agents/harness-sdk — build_default_subagent snapshots startup
# model and omits CLI post-init hooks / REPL isolation; retire wrapper if upstream
# adds live-model & post-build hook seams.
"""

from __future__ import annotations

import contextvars
from collections.abc import Mapping, Sequence
from typing import Any

from strands.context_manager import ContextManager
from strands.hooks.events import BeforeModelCallEvent
from strands.models import Model
from strands.multiagent import AgentSpec, Choice, Fixed
from strands.tools.mcp import MCPClient
from strands.tools.tools import AgentTool
from strands.vended_tools.subagent import make_subagent
from strands.vended_tools.subagent.types import GENERALIST
from strands_harness import create_harness, defaults
from strands_harness.memory import resolve_memory
from strands_harness.options import _normalize_builtin_tools

from strands_code_cli.cost.reported_cost import fresh_side_model
from strands_code_cli.memory.memory_file import load_memory, register_memory_plugin
from strands_code_cli.model.model_switch import (
    model_id_of,
    normalize_model_ref,
    same_provider,
    same_vendor,
    scoped_base_url,
    supports_reasoning,
)
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.model.resolve import (
    configure_base_url_for_model,
    configure_gemini_for_model,
    configure_openai_for_model,
    configure_streaming_for_model,
    reconcile_delegate_builtin_tools,
    resolve_harness_model,
)
from strands_code_cli.policy.monty import close_agent_repls, fresh_tools_for_delegate
from strands_code_cli.policy.tool_use_guard import register_reject_caller_tool_use_hook

_SUBAGENT_DESCRIPTION = (
    "Delegate a self-contained task to a subagent that runs in its own context and returns a "
    "final report. Reach for this when a subtask would otherwise flood your context with "
    "intermediate work and you only need its conclusion. Do not poll for progress or redo its work."
)
_CONTEXT_MODES = ("none", "all", "no_tools")


def _resolve_child_builtins(
    spec_tools: Any, parent_builtin: Mapping[str, Any]
) -> dict[str, Any]:
    """Build clamped child builtin tool mapping with ``subagent`` disabled."""
    if spec_tools is None:
        return {**parent_builtin, "subagent": False}
    return {
        name: False
        if name == "subagent"
        else (setting if name == "web_search" or name in spec_tools else False)
        for name, setting in parent_builtin.items()
    }


def _select_child_tools(
    spec: AgentSpec,
    parent_builtin: Mapping[str, Any],
    consumer_by_name: Mapping[str, Any],
    mcp_clients: Sequence[MCPClient],
    child_config: dict[str, Any],
) -> None:
    """Populate clamped ``builtin_tools`` and isolated ``tools`` on ``child_config``."""
    child_config["builtin_tools"] = _resolve_child_builtins(spec.tools, parent_builtin)
    if spec.tools is not None:
        selected_consumer = [
            consumer_by_name[name] for name in spec.tools if name in consumer_by_name
        ]
    else:
        selected_consumer = list(consumer_by_name.values())

    non_mcp = [t for t in selected_consumer if not isinstance(t, MCPClient)]
    isolated_tools = fresh_tools_for_delegate(non_mcp)
    child_config["tools"] = [*isolated_tools, *mcp_clients]


def _resolve_child_memory(parent_memory: Any) -> Any:
    """Share parent memory stores read-only, or False when parent memory is off."""
    if parent_memory is None or parent_memory is False:
        return False
    if isinstance(parent_memory, Mapping):
        return resolve_memory(
            stores=parent_memory.get("stores"),
            memory_dir=parent_memory.get("dir") or defaults.DEFAULT_MEMORY_DIR,
            writable=False,
        )
    return resolve_memory(writable=False)


def _resolve_spec_model(
    spec_model: Any,
    base_url: str | None,
    base_url_provider: str | None,
    api_mode: str | None,
) -> Any:
    """Resolve an explicit ``spec.model`` override for custom Meta/OpenAI-chat endpoints."""
    if not isinstance(spec_model, str):
        return spec_model
    from strands_code_cli.model.resolve import effective_api_mode_for

    scoped = scoped_base_url(base_url, base_url_provider, spec_model)
    normalized_spec = normalize_model_ref(spec_model)
    eff_mode = effective_api_mode_for(
        normalized_spec, base_url=scoped, api_mode=api_mode
    )
    owner = provider_of(normalized_spec)
    needs_adapter = owner == "meta" or (owner == "openai" and eff_mode == "chat")
    if not needs_adapter:
        return spec_model
    try:
        return resolve_harness_model(
            normalized_spec, base_url=scoped, api_mode=eff_mode
        )
    except ImportError:
        return spec_model


def _resolve_child_model(
    spec: AgentSpec,
    parent: Any,
    parent_config: Mapping[str, Any],
    child_config: dict[str, Any],
    *,
    base_url: str | None = None,
    base_url_provider: str | None = None,
    api_mode: str | None = None,
) -> None:
    """Resolve explicit spec model or live parent model onto ``child_config``."""
    live_model = (
        getattr(parent, "model", None)
        if parent is not None
        else parent_config.get("model")
    )
    if spec.model is not None:
        child_config["model"] = _resolve_spec_model(
            spec.model, base_url, base_url_provider, api_mode
        )
    elif live_model is not None:
        child_config["model"] = fresh_side_model(live_model)
    chosen = child_config.get("model")
    if isinstance(chosen, Model) or isinstance(
        getattr(chosen, "_strands_model_ref", None), str
    ):
        child_config["caching"] = False
        child_config.pop("effort", None)


def _strip_foreign_signatures_hook(parent_id: str, target_id: str):
    """Strip parent toolUse thought signatures before cross-provider child model calls."""

    def _on_before_model(event: Any) -> None:
        if (
            parent_id
            and target_id
            and supports_reasoning(target_id)
            and same_vendor(parent_id, target_id)
            and same_provider(parent_id, target_id)
        ):
            return
        agent_obj = getattr(event, "agent", None)
        for msg in getattr(agent_obj, "messages", None) or ():
            for blk in msg.get("content", ()):
                tu = blk.get("toolUse")
                if isinstance(tu, dict):
                    tu.pop("reasoningSignature", None)

    return _on_before_model


def _resolve_child_cancel_tag(gate: Any, parent: Any) -> str | None:
    """Inherit ``"btw"`` cancel channel when a child is spawned under a side parent."""
    if parent is None:
        return None
    cancel_tag_fn = getattr(gate, "cancel_tag_for", None)
    tag_fn = (
        cancel_tag_fn if callable(cancel_tag_fn) else getattr(gate, "tag_for", None)
    )
    if callable(tag_fn) and tag_fn(parent) == "btw":
        return "btw"
    return None


def _attach_child_gate_state(gate: Any, child: Any, parent: Any) -> None:
    """Register child tag/cancel-tag on ``gate`` and inherit read-only state."""
    cancel_tag = _resolve_child_cancel_tag(gate, parent)
    if cancel_tag is not None:
        try:
            gate.register_agent(child, "subagent", cancel_tag=cancel_tag)
        except TypeError:
            gate.register_agent(child, cancel_tag)
    else:
        gate.register_agent(child, "subagent")
    child._policy_gate = gate
    is_ro = getattr(gate, "is_read_only", None)
    enter_ro = getattr(gate, "enter_read_only", None)
    if parent is not None and callable(is_ro) and callable(enter_ro) and is_ro(parent):
        enter_ro(child)


def _attach_child_gate(
    child: Any, parent: Any, child_config: Mapping[str, Any]
) -> None:
    """Register child on parent PolicyGateHandler and inherit read-only state."""
    gate = getattr(parent, "_policy_gate", None)
    for handler in child_config.get("interventions") or ():
        if callable(getattr(handler, "register_agent", None)):
            gate = handler
            break
    if gate is None or not callable(getattr(gate, "register_agent", None)):
        return
    _attach_child_gate_state(gate, child, parent)


def _attach_delegate_repl_tools(child: Any, child_config: Mapping[str, Any]) -> None:
    """Attach isolated python_repl handles onto ``child``, ignoring read-only doubles."""
    repl_tools = [
        t
        for t in (child_config.get("tools") or ())
        if getattr(t, "tool_name", None) == "python_repl"
    ]
    if repl_tools:
        try:
            child._delegate_repl_tools = repl_tools
        except (AttributeError, TypeError):
            pass


def _configure_child_agent(
    child: Any,
    parent: Any,
    child_config: Mapping[str, Any],
    base_url: str | None,
    base_url_provider: str | None,
) -> None:
    """Attach CLI gate identity/read-only posture, provider config, and memory."""
    _attach_child_gate(child, parent, child_config)
    resolved_model = getattr(child, "model", None)
    raw_model = child_config.get("model")
    target_id = (
        raw_model if isinstance(raw_model, str) else model_id_of(resolved_model, "")
    )
    parent_id = model_id_of(getattr(parent, "model", None), "")
    register_reject_caller_tool_use_hook(child)
    if callable(getattr(child, "add_hook", None)):
        child.add_hook(
            _strip_foreign_signatures_hook(parent_id, target_id), BeforeModelCallEvent
        )
    configure_streaming_for_model(target_id, resolved_model)
    configure_gemini_for_model(target_id, resolved_model)
    configure_openai_for_model(target_id, resolved_model)
    configure_base_url_for_model(
        target_id,
        resolved_model,
        base_url=scoped_base_url(base_url, base_url_provider, target_id),
    )
    _attach_delegate_repl_tools(child, child_config)
    register_memory_plugin(child, load_memory)


def build_cli_subagent(
    parent_holder: Mapping[str, Any],
    parent_config: Mapping[str, Any],
    *,
    max_depth: int = defaults.DEFAULT_SUBAGENT_MAX_DEPTH,
) -> AgentTool:
    """Build the CLI ``subagent`` tool backed by :func:`make_subagent`."""
    raw_tools = list(parent_config.get("tools") or [])
    consumer_by_name: dict[str, Any] = {
        t.tool_name: t for t in raw_tools if hasattr(t, "tool_name")
    }
    mcp_clients = [t for t in raw_tools if isinstance(t, MCPClient)]
    parent_builtin = {
        **_normalize_builtin_tools(parent_config.get("builtin_tools")),
        "subagent": False,
    }

    built_children: list[Any] = []
    in_flight_ids: set[int] = set()
    active_slot: contextvars.ContextVar[set[int] | None] = contextvars.ContextVar(
        "subagent_active_children", default=None
    )

    def builder(spec: AgentSpec) -> Any:
        child_config = dict(parent_config)
        base_url = child_config.pop("_base_url", None)
        base_url_provider = child_config.pop("_base_url_provider", None)
        api_mode = child_config.pop("_api_mode", None)
        steering_hook = child_config.pop("steering_hook", None)
        if "hooks" in child_config:
            child_config["hooks"] = [
                h for h in (child_config["hooks"] or ()) if h is not steering_hook
            ]
        if isinstance(child_config.get("context_manager"), ContextManager):
            child_config["context_manager"] = defaults.DEFAULT_CONTEXT_MANAGER
        parent = parent_holder.get("agent")
        if parent is not None:
            if hasattr(parent, "_base_url"):
                base_url = getattr(parent, "_base_url", None)
            if hasattr(parent, "_base_url_provider"):
                base_url_provider = getattr(parent, "_base_url_provider", None)
            if hasattr(parent, "_api_mode"):
                api_mode = getattr(parent, "_api_mode", None)
        _resolve_child_model(
            spec,
            parent,
            parent_config,
            child_config,
            base_url=base_url,
            base_url_provider=base_url_provider,
            api_mode=api_mode,
        )
        if spec.instructions is not None:
            child_config["instructions"] = spec.instructions
        _select_child_tools(
            spec, parent_builtin, consumer_by_name, mcp_clients, child_config
        )
        child_config["builtin_tools"] = reconcile_delegate_builtin_tools(
            child_config.get("builtin_tools"),
            child_config.get("model"),
            base_url=base_url,
            base_url_provider=base_url_provider,
            api_mode=api_mode,
        )
        child_config["memory"] = _resolve_child_memory(parent_config.get("memory"))
        child_config["session"] = False
        child_config["callback_handler"] = None
        child = create_harness(**child_config)
        _configure_child_agent(child, parent, child_config, base_url, base_url_provider)
        built_children.append(child)
        slot = active_slot.get()
        if slot is not None:
            slot.add(id(child))
            in_flight_ids.add(id(child))
        return child

    builtin_names = [
        name
        for name, setting in parent_builtin.items()
        if setting is not False and name != "web_search"
    ]
    inherited_tools = list(
        dict.fromkeys([*builtin_names, *consumer_by_name, "subagent"])
    )
    tool = make_subagent(
        builder=builder,
        presets={"generalist": GENERALIST},
        tools=Choice(inherited_tools, multiple=True) if inherited_tools else Fixed([]),
        context=Choice(list(_CONTEXT_MODES)),
        max_depth=max_depth,
        description=_SUBAGENT_DESCRIPTION,
    )
    _wrap_subagent_cleanup(tool, built_children, in_flight_ids, active_slot)
    consumer_by_name["subagent"] = tool
    return tool


def _track_resumed_child(
    tool: Any, tool_use: Any, own_ids: set[int], in_flight: set[int]
) -> None:
    """Keep a resumed pending child protected for the duration of this stream()."""
    if not isinstance(tool_use, Mapping):
        return
    pending_map = getattr(tool, "_pending", None)
    if not isinstance(pending_map, Mapping):
        return
    resumed = pending_map.get(tool_use.get("toolUseId"))
    if resumed is not None:
        own_ids.add(id(resumed))
        in_flight.add(id(resumed))


def _close_finished_children(
    tool: Any, built_children: list[Any], in_flight: set[int]
) -> None:
    """Close completed non-pending, non-in-flight child REPLs cleanly."""
    pending_map = getattr(tool, "_pending", None) or {}
    keep_ids = {id(c) for c in pending_map.values()} | in_flight
    remaining: list[Any] = []
    for child in built_children:
        if id(child) in keep_ids:
            remaining.append(child)
        else:
            close_agent_repls(child)
    built_children[:] = remaining


def _wrap_subagent_cleanup(
    tool: Any,
    built_children: list[Any],
    in_flight_ids: set[int] | None = None,
    active_slot: contextvars.ContextVar[set[int] | None] | None = None,
) -> None:
    """Deterministically close finished child REPL sessions after stream completes."""
    orig_stream = tool.stream
    in_flight = in_flight_ids if in_flight_ids is not None else set()

    async def _closing_stream(
        tool_use: Any, invocation_state: dict[str, Any], **kwargs: Any
    ):
        own_ids: set[int] = set()
        _track_resumed_child(tool, tool_use, own_ids, in_flight)
        token = active_slot.set(own_ids) if active_slot is not None else None
        try:
            async for event in orig_stream(tool_use, invocation_state, **kwargs):
                yield event
        finally:
            if token is not None and active_slot is not None:
                active_slot.reset(token)
            in_flight.difference_update(own_ids)
            _close_finished_children(tool, built_children, in_flight)

    def _close_all_children() -> None:
        for child in list(built_children):
            close_agent_repls(child)
        built_children.clear()

    tool.stream = _closing_stream
    tool._close_children = _close_all_children
