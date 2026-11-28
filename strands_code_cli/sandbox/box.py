"""Strands Box config generation & containment launch orchestration (SANDBOX-01)."""

from __future__ import annotations

import os
import platform
import subprocess
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strands_code_cli.model.provider_config import ProviderConfig
from strands_code_cli.platform_io import (
    _REFUSED_ROOTS,
    TRUTHY,
    atomic_write_text,
    ensure_private_dir,
    nonempty_env,
    refuse_symlink,
)
from strands_code_cli.routing.strategy import RoutingStrategy
from strands_code_cli.sandbox.doctor import (
    _resolve_custom_policy_path,
    discover_box_binaries,
)
from strands_code_cli.sandbox.providers import (
    _egress_specs_for_providers,
    _normalize_requested_providers,
    _reject_control_chars,
    _safe_load_provider_config,
    _safe_load_strategy,
    _strategy_engines,
    _validate_aws_profile,
    _validate_region,
    default_box_config_dir,
    default_box_data_dir,
    detect_active_providers,
    resolve_runtime_paths,
)
from strands_code_cli.sandbox.render import (
    _render_agent_env,
    render_box_toml,
    render_policy_dw,
)

_BASE_ENV_VARS = (
    "OPENAI_BASE_URL",
    "ANTHROPIC_BASE_URL",
    "META_BASE_URL",
    "LITELLM_BASE_URL",
)


@dataclass(frozen=True)
class BoxInitResult:
    """Result returned by :func:`init_box_config`."""

    config_dir: Path
    box_toml: Path
    policy_dw: Path
    providers: tuple[str, ...]
    warnings: tuple[str, ...]
    self_tamper_risk: bool


def _is_writable_target(target_dir: Path, runtime: dict[str, Any]) -> bool:
    real_target = Path(os.path.realpath(target_dir))
    for w_path in runtime["write"]:
        real_w = Path(os.path.realpath(w_path))
        if real_target == real_w or real_w in real_target.parents:
            return True
    return False


def _configured_model_refs(
    config: ProviderConfig, strategy: RoutingStrategy | None
) -> list[str]:
    refs = [config.model] if config.model else []
    if strategy is not None:
        if strategy.engine.llm_model:
            refs.append(strategy.engine.llm_model)
        refs.extend(c.id for c in strategy.candidates if c.id)
    return refs


def _append_endpoint_warnings(
    warnings: list[str],
    config: ProviderConfig,
    env_map: Mapping[str, str],
) -> None:
    if env_map.get("GOOGLE_GENAI_USE_VERTEXAI", "").strip().lower() in TRUTHY:
        warnings.append(
            "Note: GOOGLE_GENAI_USE_VERTEXAI is set — Vertex AI ADC/endpoints are not "
            "pre-configured in Strands Box; use GOOGLE_API_KEY / GEMINI_API_KEY or add "
            "custom Vertex egress."
        )
    if config.base_url or any(nonempty_env(k, env_map) for k in _BASE_ENV_VARS):
        warnings.append(
            "Note: custom base_url detected — generated box.toml permits only standard "
            "vendor endpoints; add your proxy host to box.toml and policy.dw if needed."
        )


def _append_model_ref_warnings(
    warnings: list[str],
    refs: Sequence[str],
    strategy: RoutingStrategy | None,
    selected: Sequence[str],
) -> None:
    if any(
        r.lower().startswith(("ollama/", "litellm/ollama")) for r in refs
    ) or "local" in _strategy_engines(strategy):
        warnings.append(
            "Note: local Ollama model/engine detected — loopback 127.0.0.1:11434 is "
            "unreachable inside Strands Box's isolated network namespace."
        )
    if (
        any(r.lower().startswith("bedrock-mantle/") for r in refs)
        and "bedrock-mantle" not in selected
    ):
        warnings.append(
            "Note: bedrock-mantle model detected — default bedrock profile permits "
            "bedrock-runtime.<region>.amazonaws.com only, not bedrock-mantle endpoints."
        )


def _collect_box_warnings(
    cfg_dir: Path,
    out_dir: Path | None,
    runtime: dict[str, Any],
    config: ProviderConfig,
    strategy: RoutingStrategy | None,
    env_map: Mapping[str, str],
    selected: Sequence[str] = (),
) -> tuple[list[str], bool]:
    warnings: list[str] = []
    self_tamper_risk = False
    if out_dir is not None and _is_writable_target(cfg_dir, runtime):
        self_tamper_risk = True
        warnings.append(
            f"Warning: '{cfg_dir}' lies inside writable sandbox paths — "
            "an in-session write could tamper with next-launch containment. "
            "Prefer default host-only ~/.config/strands-box/ storage."
        )
    _append_endpoint_warnings(warnings, config, env_map)
    _append_model_ref_warnings(
        warnings, _configured_model_refs(config, strategy), strategy, selected
    )
    return warnings, self_tamper_risk


def _select_box_providers(
    root: Path,
    *,
    providers: Sequence[str] | None,
    cfg: ProviderConfig,
    strategy: RoutingStrategy | None,
    env_map: Mapping[str, str],
    allow_decisions_api: bool,
    allow_github_skills: bool,
) -> list[str]:
    if providers:
        return _normalize_requested_providers(
            providers,
            allow_decisions_api=allow_decisions_api,
            allow_github_skills=allow_github_skills,
        )
    return detect_active_providers(
        root,
        config=cfg,
        routing_strategy=strategy,
        env=env_map,
        allow_decisions_api=allow_decisions_api,
        allow_github_skills=allow_github_skills,
    )


def _resolve_validated_aws_context(
    aws_region: str | None,
    aws_profile: str | None,
    env_map: Mapping[str, str],
) -> tuple[str, str | None]:
    region = _validate_region(
        aws_region
        or env_map.get("AWS_REGION")
        or env_map.get("AWS_DEFAULT_REGION")
        or "us-west-2"
    )
    raw_profile = aws_profile if aws_profile else env_map.get("AWS_PROFILE")
    profile = (
        _validate_aws_profile(raw_profile)
        if raw_profile and raw_profile.strip()
        else None
    )
    return region, profile


def init_box_config(
    repo_root: Path | None = None,
    *,
    out_dir: Path | None = None,
    providers: Sequence[str] | None = None,
    aws_region: str | None = None,
    aws_profile: str | None = None,
    allow_decisions_api: bool = False,
    allow_github_skills: bool = False,
    config: ProviderConfig | None = None,
    routing_strategy: RoutingStrategy | None = None,
    python_executable: Path | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> BoxInitResult:
    """Generate and persist ``box.toml`` + ``policy.dw`` safely for a repository."""
    env_map = os.environ if env is None else env
    root = Path(os.path.realpath(repo_root if repo_root is not None else Path.cwd()))
    region, profile = _resolve_validated_aws_context(aws_region, aws_profile, env_map)
    cfg = config if config is not None else _safe_load_provider_config()
    strategy = (
        routing_strategy if routing_strategy is not None else _safe_load_strategy(root)
    )
    selected = _select_box_providers(
        root,
        providers=providers,
        cfg=cfg,
        strategy=strategy,
        env_map=env_map,
        allow_decisions_api=allow_decisions_api,
        allow_github_skills=allow_github_skills,
    )
    cfg_dir = out_dir if out_dir is not None else default_box_config_dir(root)
    refuse_symlink(cfg_dir, "box config dir", max_ancestors=2)
    data_dir = default_box_data_dir(root, home=home)
    ensure_private_dir(data_dir.parent, "box data parent", mode=0o700, max_ancestors=2)
    runtime = resolve_runtime_paths(
        root, python_executable=python_executable, home=home, env=env_map
    )
    for key, label in (
        ("code_cfg", "strands-code config dir"),
        ("code_cache", "strands-code cache dir"),
        ("tmp_dir", "strands-code tmp dir"),
    ):
        ensure_private_dir(runtime[key], label, mode=0o700, max_ancestors=2)
    egress_specs = _egress_specs_for_providers(
        selected, aws_region=region, aws_profile=profile, env=env_map
    )
    agent_env = _render_agent_env(
        runtime=runtime, providers=selected, aws_region=region, env=env_map
    )
    toml_text = render_box_toml(
        repo_root=root,
        box_dir=data_dir,
        runtime=runtime,
        egress_specs=egress_specs,
        agent_env=agent_env,
    )
    tomllib.loads(toml_text)
    box_toml = atomic_write_text(
        cfg_dir / "box.toml",
        toml_text,
        mode=0o600,
        dir_mode=0o700,
        refuse_ancestors=2,
        label="box.toml",
    )
    policy_dw = atomic_write_text(
        cfg_dir / "policy.dw",
        render_policy_dw(egress_specs),
        mode=0o600,
        dir_mode=0o700,
        refuse_ancestors=2,
        label="policy.dw",
    )
    warnings, self_tamper_risk = _collect_box_warnings(
        cfg_dir, out_dir, runtime, cfg, strategy, env_map, selected
    )
    return BoxInitResult(
        config_dir=cfg_dir,
        box_toml=box_toml,
        policy_dw=policy_dw,
        providers=tuple(selected),
        warnings=tuple(warnings),
        self_tamper_risk=self_tamper_risk,
    )


def _validate_launch_box_dir(raw_box_dir: str) -> None:
    cleaned = _reject_control_chars(raw_box_dir, "box_dir")
    box_dir = Path(cleaned)
    if not box_dir.is_absolute():
        raise ValueError("Invalid box_dir: must be an absolute path")
    refuse_symlink(box_dir, "box_dir", max_ancestors=2)
    parent = box_dir.parent
    real_parent = Path(os.path.realpath(parent))
    home_real = Path(os.path.realpath(Path.home()))
    if (
        parent in _REFUSED_ROOTS
        or real_parent in _REFUSED_ROOTS
        or real_parent == home_real
    ):
        raise ValueError(f"Refusing unsafe box_dir parent: {parent}")
    ensure_private_dir(parent, "box data parent", mode=0o700, max_ancestors=2)


def _validate_launch_config(cfg_toml: Path) -> None:
    refuse_symlink(cfg_toml, "box.toml", max_ancestors=3)
    refuse_symlink(cfg_toml.parent / "policy.dw", "policy.dw", max_ancestors=3)
    if not cfg_toml.is_file():
        raise ValueError(
            f"Box config not found: {cfg_toml}. Run `strands-code box init` first."
        )
    try:
        parsed_cfg = tomllib.loads(cfg_toml.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid {cfg_toml.name}: {exc}") from exc
    pol_path = _resolve_custom_policy_path(cfg_toml, parsed_cfg)
    if pol_path is not None:
        refuse_symlink(pol_path, "policy", max_ancestors=3)
    box_dir_val = parsed_cfg.get("box_dir")
    if isinstance(box_dir_val, str) and box_dir_val.strip():
        _validate_launch_box_dir(box_dir_val)


def launch_box_run(
    extra_args: Sequence[str] = (),
    *,
    repo_root: Path | None = None,
    config_path: Path | None = None,
    box_bin: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    machine: str | None = None,
    runner: Callable[..., Any] | None = None,
) -> tuple[int, list[str]]:
    """Invoke ``box run --config <box.toml> -- <args>`` fail-closed on symlinks/missing bins."""
    env_map = os.environ if env is None else env
    root = Path(os.path.realpath(repo_root if repo_root is not None else Path.cwd()))
    cfg_toml = (
        config_path
        if config_path is not None
        else default_box_config_dir(root) / "box.toml"
    )
    _validate_launch_config(cfg_toml)
    resolved_box, missing = discover_box_binaries(box_bin, env=env_map)
    if resolved_box is None:
        raise ValueError(
            f"Strands Box binary layout incomplete (missing: {', '.join(missing)}). "
            "Run `strands-code box doctor` for setup steps."
        )

    child_env = dict(env_map)
    notices: list[str] = []
    arch = (machine or platform.machine()).lower()
    if (
        arch in ("x86_64", "amd64")
        and child_env.get("EXPERIMENTAL_X86_SUPPORT") != "TRUE"
    ):
        child_env["EXPERIMENTAL_X86_SUPPORT"] = "TRUE"
        notices.append(
            "Enabled EXPERIMENTAL_X86_SUPPORT=TRUE for Linux x86_64 Strands Box runtime."
        )

    cmd = [str(resolved_box), "run", "--config", str(cfg_toml)]
    if extra_args:
        cmd.append("--")
        cmd.extend(extra_args)
    exec_fn = runner if runner is not None else subprocess.run
    proc = exec_fn(cmd, env=child_env, check=False)
    return int(proc.returncode), notices
