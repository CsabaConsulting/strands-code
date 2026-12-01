"""strands-code entry point: no-arg REPL with --session-id routing."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import typer
from strands.vended_plugins.skills import AgentSkills
from strands_harness import create_harness
from strands_harness.defaults import DEFAULT_SESSION_DIR, DEFAULT_SKILLS_DIR

from strands_code_agent.code_agent import (
    CODE_AGENT_INSTRUCTIONS,
    DEFAULT_CODE_AGENT_CALLBACK_HANDLER,
)
from strands_code_cli.dispatch.session_cmd import show_picker
from strands_code_cli.entry.first_run import preflight_credentials
from strands_code_cli.loop.btw import LockedHandler
from strands_code_cli.loop.core import run_loop
from strands_code_cli.loop.steering import register_steering_hook
from strands_code_cli.loop.subagent import build_cli_subagent
from strands_code_cli.memory.memory_file import load_memory, register_memory_plugin
from strands_code_cli.memory.skills import discover_plugin_sources
from strands_code_cli.model.credentials import (
    has_openai_credentials,
    litellm_gateway_api_key,
    openai_base_url,
)
from strands_code_cli.model.model_switch import (
    model_id_of,
    normalize_model_ref,
    scoped_base_url,
    upstream_supports_meta,
)
from strands_code_cli.model.provider_config import ProviderConfig
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.model.resolve import (
    _custom_web_fetch_model,
    _stamp_model_ref,
    build_meta_model,
    configure_base_url_for_model,
    configure_gemini_for_model,
    configure_openai_for_model,
    configure_streaming_for_model,
    effective_api_mode_for,
)
from strands_code_cli.platform_io import ensure_private_dir, has_unsafe_chars
from strands_code_cli.policy.diff_gate import (
    DEFAULT_MODE,
    DiffModeState,
    PendingStore,
    bind_session,
    make_gated_edit,
    make_gated_write,
    make_safe_search_tool,
)
from strands_code_cli.policy.monty import MontyPythonInterpreter
from strands_code_cli.policy.policy_gate import build_interventions
from strands_code_cli.policy.tool_use_guard import register_reject_caller_tool_use_hook
from strands_code_cli.sandbox.cli import box_app
from strands_code_cli.session.session_index import (
    SessionIndex,
    resolve_session_prefix,
)
from strands_code_cli.session.session_index import (
    validate_session_id as _validate_session_id,
)

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="Conversational coding CLI. Runs the REPL immediately; resumes with --session-id.",
)
app.add_typer(
    box_app,
    name="box",
    help="Strands Box Linux sandbox config, diagnostics, and execution.",
)


def _preflight_credentials(
    *, model: str | None = None, base_url: str | None = None
) -> str | None:
    """Validate credentials for the target provider or infer an opening model."""
    return preflight_credentials(model=model, base_url=base_url)


def _known_index_ids(index: Any) -> set[str]:
    """Return known session ids from ``index``, safe against test doubles."""
    list_recent = getattr(index, "list_recent", None)
    if not callable(list_recent):
        return set()
    entries = list_recent(limit=None)
    if not isinstance(entries, (list, tuple)):
        return set()
    return {
        entry["id"]
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    }


def resolve_session_id(explicit: str | None, index: SessionIndex) -> str:
    """Map argv to a session id: resolve unique prefix/exact match, or mint fresh."""
    if explicit is not None:
        try:
            checked = _validate_session_id(explicit)
        except ValueError as exc:
            raise typer.BadParameter(f"invalid --session-id: {exc}") from exc
        resolved, err, _ = resolve_session_prefix(_known_index_ids(index), checked)
        if err is not None:
            raise typer.BadParameter(err)
        target = resolved if resolved is not None else checked
        index.ensure(target)
        return target
    return index.mint()


def _build_chat_completions_adapter(
    model: str, prefix: str, rest: str, eff_base_url: str
) -> Any | None:
    """Build a Chat Completions OpenAIModel adapter when optional SDK is available."""
    try:
        from strands.models.openai import OpenAIModel
    except ImportError:
        return None
    chat_id = rest if prefix == "openai" else model
    client_args: dict[str, Any] = {"base_url": eff_base_url}
    if prefix == "litellm":
        client_args["api_key"] = litellm_gateway_api_key(model) or "not-required"
    elif not has_openai_credentials():
        client_args["api_key"] = "not-required"
    resolved = OpenAIModel(model_id=chat_id, client_args=client_args)
    resolved._strands_model_ref = model
    return resolved


def _safe_build_meta(model: str, base_url: str | None) -> Any:
    """Resolve custom Meta adapter or fall back to raw ref on missing optional SDK."""
    try:
        return build_meta_model(model, base_url=base_url)
    except ImportError:
        return model


def _maybe_build_chat_adapter(
    model: str, prefix: str, rest: str, base_url: str | None, api_mode: str | None
) -> Any | None:
    """Build legacy Chat Completions OpenAIModel adapter when gateway URL applies."""
    eff_base_url = (
        openai_base_url()
        if base_url is None and prefix == "openai" and api_mode == "chat"
        else base_url
    )
    wants_chat = prefix == "litellm" or (prefix == "openai" and api_mode == "chat")
    if eff_base_url and wants_chat:
        return _build_chat_completions_adapter(model, prefix, rest, eff_base_url)
    return None


def model_for_config(
    model: str | None,
    base_url: str | None = None,
    api_mode: str | None = None,
) -> Any:
    """Map a persisted model string (+ optional endpoint host / api_mode) to a model."""
    if model is None:
        return None
    model = normalize_model_ref(model)
    raw_prefix, _, rest = (
        model.partition("/") if "/" in model else ("bedrock", "", model)
    )
    prefix = raw_prefix.lower()
    if prefix == "meta" and not upstream_supports_meta():
        return _safe_build_meta(model, base_url)
    adapter = _maybe_build_chat_adapter(model, prefix, rest, base_url, api_mode)
    return adapter if adapter is not None else model


def _apply_custom_web_fetch(
    kwargs: dict[str, Any],
    model: Any,
    base_url: str | None,
    api_mode: str | None,
) -> None:
    model_ref = (
        model if isinstance(model, str) else getattr(model, "_strands_model_ref", None)
    )
    if not isinstance(model_ref, str) or not model_ref:
        return
    owner = provider_of(normalize_model_ref(model_ref), unwrap_litellm=True)
    wf_model = _custom_web_fetch_model(
        model_ref,
        base_url=base_url,
        base_url_provider=owner if base_url else None,
        api_mode=api_mode,
    )
    if wf_model is not None:
        kwargs["builtin_tools"]["web_fetch"] = {"model": wf_model}


def _apply_api_mode_metadata(
    agent: Any,
    kwargs: dict[str, Any],
    target_id: str,
    base_url: str | None,
    api_mode: str | None,
) -> None:
    """Persist ``_api_mode`` on ``agent`` and harness kwargs when endpoint-applicable."""
    eff_mode = effective_api_mode_for(target_id, base_url=base_url, api_mode=api_mode)
    if eff_mode:
        kwargs["_api_mode"] = eff_mode
        agent._api_mode = eff_mode


def _apply_initial_endpoint_metadata(
    agent: Any,
    kwargs: dict[str, Any],
    target_id: str,
    base_url: str | None,
    api_mode: str | None,
) -> None:
    """Attach scoped base_url and api_mode metadata on agent and harness kwargs."""
    if not target_id:
        return
    _apply_api_mode_metadata(agent, kwargs, target_id, base_url, api_mode)
    if not base_url:
        return
    owner = provider_of(normalize_model_ref(target_id), unwrap_litellm=True)
    if owner is None:
        return
    kwargs["_base_url"] = base_url
    kwargs["_base_url_provider"] = owner
    agent._base_url = base_url
    agent._base_url_provider = owner


def _maybe_wrap_openrouter_agent(agent: Any, model: Any) -> None:
    """Wrap an OpenRouter model handle on turn one for live cost reporting."""
    if not isinstance(model, str):
        return
    try:
        import strands_code_cli.cost.live_pricing as live_pricing
        from strands_code_cli.cost.reported_cost import wrap_for_openrouter

        resolved = getattr(agent, "model", None)
        if (
            live_pricing.is_openrouter_id(model)
            and callable(getattr(resolved, "format_chunk", None))
            and not callable(getattr(resolved, "take_reported_costs", None))
        ):
            agent.model = _stamp_model_ref(
                wrap_for_openrouter(model, resolved), normalize_model_ref(model)
            )
    except Exception:
        pass


def build_agent(
    session_id: str,
    session_dir: str | Path,
    model: Any = None,
    *,
    base_url: str | None = None,
    api_mode: str | None = None,
    diff_mode: str | None = None,
):
    """Construct the session agent through the harness factory only."""
    session_path = ensure_private_dir(
        session_dir, "session dir", mode=0o700, max_ancestors=1
    )
    interpreter = MontyPythonInterpreter()
    repl_tool = interpreter.get_tool()
    cwd = os.getcwd()
    store = PendingStore(session_path, session_id=session_id)
    bind_session(session_id, store)
    diff_holder = DiffModeState(initial=diff_mode or DEFAULT_MODE)
    skills_plugin = AgentSkills(
        skills=discover_plugin_sources(Path(DEFAULT_SKILLS_DIR))
    )
    kwargs: dict[str, Any] = {
        "tools": [
            repl_tool,
            make_safe_search_tool(cwd=cwd),
            make_gated_write(
                cwd=cwd,
                get_mode=lambda: diff_holder.mode,
                store=store,
                gate_active=True,
            ),
            make_gated_edit(
                cwd=cwd,
                get_mode=lambda: diff_holder.mode,
                store=store,
                gate_active=True,
            ),
        ],
        "builtin_tools": {
            "shell": True,
            "read": True,
            "write": False,
            "edit": False,
            "programmatic_tool_caller": False,
            "subagent": False,
        },
        "interventions": (interventions := build_interventions()),
        "instructions": CODE_AGENT_INSTRUCTIONS,
        "session": {"id": session_id, "dir": str(session_path)},
        "context_manager": "auto",
        "callback_handler": LockedHandler(DEFAULT_CODE_AGENT_CALLBACK_HANDLER),
        "skills": skills_plugin,
        "memory": True,
    }
    _apply_custom_web_fetch(kwargs, model, base_url, api_mode)
    if model is not None:
        kwargs["model"] = model
        if isinstance(getattr(model, "_strands_model_ref", None), str):
            kwargs["caching"] = False
    parent_holder: dict[str, Any] = {"agent": None}
    subagent_tool = build_cli_subagent(parent_holder, kwargs)
    kwargs["tools"].append(subagent_tool)
    agent = create_harness(**kwargs)
    parent_holder["agent"] = agent
    resolved_model = getattr(agent, "model", None)
    if isinstance(model, str):
        _stamp_model_ref(resolved_model, normalize_model_ref(model))
    target_id = model if isinstance(model, str) else model_id_of(resolved_model, "")
    _apply_initial_endpoint_metadata(agent, kwargs, target_id, base_url, api_mode)
    agent._harness_kwargs = kwargs
    configure_streaming_for_model(target_id, resolved_model)
    configure_gemini_for_model(target_id, resolved_model)
    configure_openai_for_model(target_id, resolved_model)
    configure_base_url_for_model(target_id, resolved_model, base_url=base_url)
    _maybe_wrap_openrouter_agent(agent, model)
    agent._skills_plugin = skills_plugin
    agent._diff_mode = diff_holder
    agent._python_repl_tool = repl_tool
    agent._subagent_tool = subagent_tool
    gate = interventions[0]
    agent._policy_gate = gate
    gate.bind_main_agent(agent)
    register_steering_hook(agent)
    register_reject_caller_tool_use_hook(agent)
    register_memory_plugin(agent, load_memory)
    gate.set_mode("act")
    return agent


def _validate_cli_model(model: str | None) -> None:
    """Reject empty or unsafe/control-char ``--model`` values before preflight."""
    if model is None:
        return
    cleaned = model.strip()
    if not cleaned or has_unsafe_chars(cleaned):
        raise typer.BadParameter(
            "invalid --model: must be a non-empty model id without whitespace or control characters"
        )


def _validate_cli_launch_flags(
    session_id: str | None, codeact: str | None, model: str | None
) -> ProviderConfig:
    """Validate CLI flags and load saved ProviderConfig before session setup."""
    if session_id is not None:
        try:
            _validate_session_id(session_id)
        except ValueError as exc:
            raise typer.BadParameter(f"invalid --session-id: {exc}") from exc
    if codeact is not None and codeact not in ("tool", "code", "both"):
        raise typer.BadParameter("invalid --codeact: expected tool|code|both")
    _validate_cli_model(model)
    try:
        return ProviderConfig.load()
    except ValueError as exc:
        typer.echo(f"Invalid config.yaml: {exc}", err=True)
        raise typer.Exit(2) from exc


def _resolve_launch_model_config(
    model: str | None, config: ProviderConfig
) -> tuple[str | None, str | None, str | None]:
    """Compute effective model id, scoped base_url, and api_mode for launch."""
    raw_model = model.strip() if model is not None else config.model
    effective_model = (
        normalize_model_ref(raw_model) if isinstance(raw_model, str) else raw_model
    )
    owner_provider = (
        provider_of(normalize_model_ref(config.model), unwrap_litellm=True)
        if config.model is not None
        else None
    )
    effective_base_url = (
        scoped_base_url(config.base_url, owner_provider, effective_model)
        if owner_provider is not None
        else None
    )
    effective_api_mode = (
        effective_api_mode_for(
            effective_model, base_url=effective_base_url, api_mode=config.api_mode
        )
        if isinstance(effective_model, str)
        else None
    )
    return effective_model, effective_base_url, effective_api_mode


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    session_id: str | None = typer.Option(
        None, "--session-id", help="Resume the session with this id."
    ),
    codeact: str | None = typer.Option(
        None,
        "--codeact",
        help="Start the session on this action interface (tool|code|both).",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="Model reference for this session only (for example: google/gemini-3.8-flash).",
    ),
) -> None:
    """Open the REPL immediately (D-01); --session-id resumes directly (D-02)."""
    if ctx.invoked_subcommand is not None:
        return
    config = _validate_cli_launch_flags(session_id, codeact, model)
    effective_model, effective_base_url, effective_api_mode = (
        _resolve_launch_model_config(model, config)
    )
    detected_model = _preflight_credentials(
        model=effective_model, base_url=effective_base_url
    )
    if effective_model is None:
        effective_model = detected_model
    index = SessionIndex(Path(DEFAULT_SESSION_DIR).parent / "session_index")
    if session_id is not None:
        resolved = resolve_session_id(session_id, index)
    else:
        picked = show_picker(index, session_dir=DEFAULT_SESSION_DIR)
        resolved = index.ensure(picked)["id"] if picked is not None else index.mint()
    agent = build_agent(
        resolved,
        DEFAULT_SESSION_DIR,
        model=model_for_config(effective_model, effective_base_url, effective_api_mode),
        base_url=effective_base_url,
        api_mode=effective_api_mode,
        diff_mode=config.diff_mode,
    )
    run_loop(
        agent,
        session_id=resolved,
        index=index,
        codeact=codeact,
        model_id=effective_model,
    )


def main() -> None:
    """Console script entry."""
    app()
