"""Strands Box provider detection, egress profiles & host runtime path resolution."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import sys
import sysconfig
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import platformdirs

from strands_code_cli.model.provider_config import ProviderConfig
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.platform_io import (
    _REFUSED_ROOTS,
    APP_CONFIG_DIR_NAME,
    REGION_RE,
    has_unsafe_chars,
    nonempty_env,
    refuse_symlink,
)
from strands_code_cli.routing.strategy import RoutingStrategy, load_strategy

_BOX_APP_NAME = "strands-box"
_REPOS_DIR = "repos"

CORE_PROVIDERS: tuple[str, ...] = (
    "bedrock",
    "bedrock-mantle",
    "google",
    "anthropic",
    "openai",
    "meta",
    "openrouter",
    "typesafe",
    "decisions_api",
)
OPTIONAL_PROFILES: tuple[str, ...] = ("github_skills",)
_ALL_PROFILES = frozenset((*CORE_PROVIDERS, *OPTIONAL_PROFILES))

_AWS_PROFILE_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

_EGRESS_MODEL_PROVIDERS = frozenset(
    {"bedrock", "bedrock-mantle", "google", "anthropic", "openai", "meta", "openrouter"}
)


@dataclass(frozen=True)
class EgressSpec:
    """One Strands Box TOML ``[egress.<name>]`` section and Dogwood targets."""

    section: str
    destinations: tuple[str, ...]
    secret_ref: str | None = None
    placement: str | None = None
    header: str | None = None
    prefix: str | None = None


def _reject_control_chars(value: str, label: str) -> str:
    if has_unsafe_chars(value, allow_whitespace=True):
        raise ValueError(f"Invalid control or surrogate character in {label}")
    return value


def _validate_region(region: str) -> str:
    cleaned = _reject_control_chars(region.strip(), "AWS region")
    if not REGION_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid AWS region {region!r}")
    return cleaned


def _validate_aws_profile(profile: str) -> str:
    cleaned = _reject_control_chars(profile.strip(), "AWS profile")
    if (
        not cleaned
        or cleaned in (".", "..")
        or ".." in cleaned
        or not _AWS_PROFILE_RE.match(cleaned)
    ):
        raise ValueError(f"Invalid AWS profile {profile!r}")
    return cleaned


def _is_refused_root(path: Path) -> bool:
    return Path(os.path.realpath(path)) in _REFUSED_ROOTS


def _shebang_interpreter(tool_path: Path) -> Path | None:
    try:
        with tool_path.open("rb") as handle:
            head = handle.read(256)
    except OSError:
        return None
    if not head.startswith(b"#!"):
        return None
    first_line = head.splitlines()[0][2:].decode("utf-8", errors="ignore").strip()
    tokens = first_line.split()
    if not tokens:
        return None
    return Path(os.path.realpath(tokens[0]))


def _is_under_any(target: Path, dirs: Sequence[Path]) -> bool:
    return any(target == d or d in target.parents for d in dirs)


def repo_config_id(repo_root: Path) -> str:
    """Return unique ``<slug>-<hash8>`` identifier for ``repo_root`` (D-02)."""
    resolved = Path(os.path.realpath(repo_root))
    slug = re.sub(r"[^a-z0-9]+", "-", resolved.name.lower()).strip("-") or "repo"
    slug = slug[:32].rstrip("-") or "repo"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{digest}"


def _box_name(repo_root: Path) -> str:
    """Return Strands Box ``name`` capped to 32 ASCII bytes (``sc-<slug>-<hash8>``)."""
    resolved = Path(os.path.realpath(repo_root))
    slug = re.sub(r"[^a-z0-9]+", "-", resolved.name.lower()).strip("-") or "repo"
    slug = slug[:20].rstrip("-") or "repo"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
    return f"sc-{slug}-{digest}"


def default_box_config_dir(repo_root: Path) -> Path:
    """Return host-only ``~/.config/strands-box/repos/<repo-id>`` directory."""
    base = Path(platformdirs.user_config_dir(_BOX_APP_NAME))
    return base / _REPOS_DIR / repo_config_id(repo_root)


def default_box_data_dir(repo_root: Path, *, home: Path | None = None) -> Path:
    """Return host-only ``~/.local/share/strands-box/repos/<repo-id>`` box_dir."""
    base = (
        home / ".local" / "share" / _BOX_APP_NAME
        if home is not None
        else Path(platformdirs.user_data_dir(_BOX_APP_NAME))
    )
    return base / _REPOS_DIR / repo_config_id(repo_root)


def _provider_from_model_id(model_id: str | None) -> str | None:
    if not isinstance(model_id, str) or not model_id.strip():
        return None
    prov = provider_of(model_id, unwrap_litellm=True)
    if prov == "gemini":
        prov = "google"
    return prov if prov in _EGRESS_MODEL_PROVIDERS else None


def _strategy_engines(strategy: RoutingStrategy | None) -> list[str]:
    if strategy is None:
        return []
    return list(strategy.engine.order)


def _providers_from_routing(strategy: RoutingStrategy | None) -> set[str]:
    engines = _strategy_engines(strategy)
    if strategy is None or not engines:
        return set()
    found: set[str] = set()
    for eng_name, profile in (
        ("native", "typesafe"),
        ("decisions_api", "decisions_api"),
        ("openrouter", "openrouter"),
    ):
        if eng_name in engines:
            found.add(profile)
    if "llm" in engines:
        prov = _provider_from_model_id(strategy.engine.llm_model)
        if prov:
            found.add(prov)
    for cand in strategy.candidates:
        prov = _provider_from_model_id(cand.id)
        if prov:
            found.add(prov)
    return found


def _providers_from_env(env: Mapping[str, str]) -> set[str]:
    checks = (
        ("bedrock", ("AWS_BEARER_TOKEN_BEDROCK", "AWS_ACCESS_KEY_ID", "AWS_PROFILE")),
        ("google", ("GOOGLE_API_KEY", "GEMINI_API_KEY")),
        ("anthropic", ("ANTHROPIC_API_KEY",)),
        ("openai", ("OPENAI_API_KEY",)),
        ("meta", ("MODEL_API_KEY", "META_API_KEY")),
        ("openrouter", ("OPENROUTER_API_KEY", "LITELLM_API_KEY")),
        ("typesafe", ("TYPESAFE_API_KEY",)),
        ("decisions_api", ("JEV_API_KEY",)),
    )
    return {
        name for name, keys in checks if any(nonempty_env(key, env) for key in keys)
    }


def _safe_load_provider_config() -> ProviderConfig:
    try:
        return ProviderConfig.load()
    except ValueError:
        return ProviderConfig()


def _safe_load_strategy(repo_root: Path) -> RoutingStrategy | None:
    try:
        return load_strategy(repo_path=repo_root / ".agent" / "routing.yaml")
    except ValueError:
        return None


def detect_active_providers(
    repo_root: Path,
    *,
    config: ProviderConfig | None = None,
    routing_strategy: RoutingStrategy | None = None,
    env: Mapping[str, str] | None = None,
    allow_decisions_api: bool = False,
    allow_github_skills: bool = False,
) -> list[str]:
    """Detect minimal active egress profiles from config, routing, and env presence."""
    env_map = os.environ if env is None else env
    cfg = config if config is not None else _safe_load_provider_config()
    strategy = (
        routing_strategy
        if routing_strategy is not None
        else _safe_load_strategy(repo_root)
    )
    detected: set[str] = set()
    cfg_prov = _provider_from_model_id(cfg.model)
    if cfg_prov:
        detected.add(cfg_prov)
    detected.update(_providers_from_routing(strategy))
    detected.update(_providers_from_env(env_map))
    if not detected:
        detected.add("bedrock")
    if allow_decisions_api:
        detected.add("decisions_api")

    ordered = [p for p in CORE_PROVIDERS if p in detected]
    if allow_github_skills:
        ordered.append("github_skills")
    return ordered


def _normalize_requested_providers(
    providers: Sequence[str],
    *,
    allow_decisions_api: bool,
    allow_github_skills: bool,
) -> list[str]:
    selected: set[str] = set()
    for item in providers:
        for part in item.split(","):
            cleaned = _reject_control_chars(part.strip().lower(), "provider")
            if not cleaned:
                continue
            if cleaned not in _ALL_PROFILES:
                raise ValueError(
                    f"Unknown provider {cleaned!r}: expected {', '.join(sorted(_ALL_PROFILES))}"
                )
            selected.add(cleaned)
    if allow_decisions_api:
        selected.add("decisions_api")
    if allow_github_skills:
        selected.add("github_skills")
    return [p for p in (*CORE_PROVIDERS, *OPTIONAL_PROFILES) if p in selected]


def _append_unique(bucket: list[Path], cand: Path) -> None:
    if cand not in bucket:
        bucket.append(cand)


def _coalesce_dirs(paths: Sequence[Path]) -> list[Path]:
    """Collapse duplicate or nested directory grants to their minimal enclosing set."""
    unique: list[Path] = []
    for path in paths:
        _append_unique(unique, path)
    ordered = sorted(unique, key=lambda p: len(p.parts))
    kept: list[Path] = []
    for cand in ordered:
        if not any(cand == parent or parent in cand.parents for parent in kept):
            kept.append(cand)
    return [p for p in unique if p in kept]


def _valid_shebang(real: Path, write_paths: Sequence[Path]) -> bool:
    interp = _shebang_interpreter(real)
    if interp is None:
        return True
    return interp.is_file() and not _is_under_any(interp, write_paths)


def _usable_non_writable_candidate(
    cand: Path, write_paths: Sequence[Path]
) -> Path | None:
    if not cand.is_file() or not os.access(cand, os.X_OK):
        return None
    real = Path(os.path.realpath(cand))
    if not real.is_file() or _is_under_any(real, write_paths):
        return None
    if not _valid_shebang(real, write_paths):
        return None
    return real


def _unique_bin_dirs(*dirs: Path | None) -> list[Path]:
    out: list[Path] = []
    for item in dirs:
        if item is not None:
            _append_unique(out, item)
    return out


def _normalize_bin_dirs(
    venv_bins: Path | Sequence[Path | None] | None,
) -> list[Path]:
    if venv_bins is None:
        return []
    if isinstance(venv_bins, Path):
        return [venv_bins]
    return _unique_bin_dirs(*venv_bins)


def _first_non_writable_tool(
    name: str,
    venv_bins: Path | Sequence[Path | None] | None,
    env_path: str,
    write_paths: Sequence[Path],
) -> Path | None:
    for bin_dir in _normalize_bin_dirs(venv_bins):
        hit = _usable_non_writable_candidate(bin_dir / name, write_paths)
        if hit is not None:
            return hit

    for raw_dir in env_path.split(os.pathsep):
        if not raw_dir:
            continue
        hit = _usable_non_writable_candidate(Path(raw_dir) / name, write_paths)
        if hit is not None:
            return hit
    return None


def _resolve_tool_commands(
    venv_bins: Path | Sequence[Path | None] | None,
    env_path: str,
    write_paths: Sequence[Path],
) -> dict[str, Path]:
    resolved: dict[str, Path] = {}
    for name in ("git", "pytest", "rg", "ruff", "uv"):
        hit = _first_non_writable_tool(name, venv_bins, env_path, write_paths)
        if hit is not None:
            resolved[name] = hit
    return resolved


def _first_existing_file(cands: Sequence[Path]) -> Path | None:
    for cand in cands:
        if cand.is_file():
            return cand
    return None


def _resolve_cli_command(
    venv_bins: Sequence[Path | None],
    py_real: Path,
    env_path: str,
    exec_paths: list[Path],
) -> list[str]:
    """Resolve strands-code launcher command and record its canonical executable path."""
    hit = _first_existing_file(
        [b / "strands-code" for b in _unique_bin_dirs(*venv_bins)]
    )
    cli_bin = (
        str(hit) if hit is not None else shutil.which("strands-code", path=env_path)
    )
    if cli_bin and Path(cli_bin).is_file():
        cli_real = Path(os.path.realpath(cli_bin))
        _append_unique(exec_paths, cli_real)
        return [str(cli_real)]
    return [
        str(py_real),
        "-c",
        "from strands_code_cli.entry.main import main; main()",
    ]


def _valid_monty_candidate(cand: Path | None) -> Path | None:
    if cand is None or not cand.is_file():
        return None
    real = Path(os.path.realpath(cand))
    if (
        not real.is_file()
        or not os.access(real, os.X_OK)
        or _valid_nonroot_dir(real.parent) is None
    ):
        return None
    return real


def _resolve_monty_binary(
    venv_bins: Sequence[Path | None],
    env_path: str,
    env_map: Mapping[str, str],
) -> Path | None:
    """Resolve canonical non-root ``monty`` binary for Strands Box ``exec``."""
    raw_override = env_map.get("MONTY_BIN", "")
    if isinstance(raw_override, str) and raw_override.strip():
        cleaned = _reject_control_chars(raw_override.strip(), "MONTY_BIN")
        return _valid_monty_candidate(Path(cleaned))

    candidates: list[Path | None] = [b / "monty" for b in _unique_bin_dirs(*venv_bins)]
    candidates.append(
        Path(hit) if (hit := shutil.which("monty", path=env_path)) else None
    )
    scripts_dir = sysconfig.get_path("scripts")
    if scripts_dir:
        candidates.append(Path(scripts_dir) / "monty")
    for cand in candidates:
        resolved = _valid_monty_candidate(cand)
        if resolved is not None:
            return resolved
    return None


def _valid_nonroot_dir(cand: Path | None) -> Path | None:
    if cand is None:
        return None
    resolved = Path(os.path.realpath(cand))
    if not resolved.is_dir() or resolved in _REFUSED_ROOTS:
        return None
    return resolved


def _resolve_cli_venv_dir(py_bin: Path) -> Path | None:
    if py_bin.parent.name == "bin":
        return _valid_nonroot_dir(py_bin.parent.parent)
    return None


def _distinct_cli_venv_dir(py_bin: Path, venv_dir: Path | None) -> Path | None:
    cli_venv = _resolve_cli_venv_dir(py_bin)
    return None if cli_venv == venv_dir else cli_venv


def _resolve_venv_dir(ws: Path, py_bin: Path) -> Path | None:
    if (ws / ".venv").exists():
        return _valid_nonroot_dir(ws / ".venv")
    return _resolve_cli_venv_dir(py_bin)


def _resolve_code_dirs(
    home_dir: Path, explicit_home: Path | None
) -> tuple[Path, Path, Path]:
    cfg_raw = (
        home_dir / ".config" / APP_CONFIG_DIR_NAME
        if explicit_home is not None
        else platformdirs.user_config_dir(APP_CONFIG_DIR_NAME)
    )
    cache_raw = (
        home_dir / ".cache" / APP_CONFIG_DIR_NAME
        if explicit_home is not None
        else platformdirs.user_cache_dir(APP_CONFIG_DIR_NAME)
    )
    raw_cfg = Path(cfg_raw)
    raw_cache = Path(cache_raw)
    refuse_symlink(raw_cfg, "strands-code config dir", max_ancestors=1)
    refuse_symlink(raw_cache, "strands-code cache dir", max_ancestors=1)
    refuse_symlink(raw_cache / "tmp", "strands-code tmp dir", max_ancestors=1)
    code_cfg = Path(os.path.realpath(raw_cfg))
    code_cache = Path(os.path.realpath(raw_cache))
    return code_cfg, code_cache, code_cache / "tmp"


def _system_arch_lib_dir() -> Path | None:
    for cand in (
        Path(f"/usr/lib/{platform.machine()}-linux-gnu"),
        Path("/usr/lib64"),
    ):
        valid = _valid_nonroot_dir(cand)
        if valid is not None:
            return valid
    return None


def _venv_site_packages_dirs(venv_dir: Path) -> list[Path]:
    dirs: list[Path] = []
    for sp in sorted(venv_dir.glob("lib/python*/site-packages")):
        valid = _valid_nonroot_dir(sp)
        if valid is not None:
            dirs.append(valid)
    return dirs


def _python_extension_exec_dirs(
    stdlib_dir: Path | None, venv_dirs: Sequence[Path | None]
) -> list[Path]:
    cands: list[Path] = []
    if stdlib_dir is not None:
        dyn = _valid_nonroot_dir(stdlib_dir / "lib-dynload")
        if dyn is not None:
            cands.append(dyn)
    raw_platlib = sysconfig.get_paths().get("platlib")
    if raw_platlib:
        plat = _valid_nonroot_dir(Path(raw_platlib))
        if plat is not None:
            cands.append(plat)
    for venv_dir in _unique_bin_dirs(*venv_dirs):
        cands.extend(_venv_site_packages_dirs(venv_dir))
    return _coalesce_dirs(cands)


def _coalesce_non_refused(cands: Sequence[Path | None]) -> list[Path]:
    paths: list[Path] = []
    for cand in cands:
        if cand is not None and not _is_refused_root(cand):
            _append_unique(paths, cand)
    return _coalesce_dirs(paths)


def resolve_runtime_paths(
    repo_root: Path,
    *,
    python_executable: Path | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve canonical repo, `.venv`, `uv` Python, and config/cache paths."""
    env_map = os.environ if env is None else env
    home_dir = Path(os.path.realpath(home if home is not None else Path.home()))
    env_path = env_map.get("PATH", os.defpath)
    ws = Path(os.path.realpath(repo_root))
    py_bin = (
        python_executable if python_executable is not None else Path(sys.executable)
    )
    py_real = Path(os.path.realpath(py_bin))

    venv_dir = _resolve_venv_dir(ws, py_bin)
    venv_bin = venv_dir / "bin" if venv_dir is not None else None
    cli_venv_dir = _distinct_cli_venv_dir(py_bin, venv_dir)
    cli_venv_bin = cli_venv_dir / "bin" if cli_venv_dir is not None else None
    code_cfg, code_cache, tmp_dir = _resolve_code_dirs(home_dir, home)

    raw_stdlib = sysconfig.get_paths().get("stdlib")
    stdlib_dir = _valid_nonroot_dir(Path(raw_stdlib)) if raw_stdlib else None
    package_root = _valid_nonroot_dir(Path(__file__).resolve().parents[2])
    py_root = _valid_nonroot_dir(py_real.parent.parent)
    uv_python_dir = _valid_nonroot_dir(home_dir / ".local" / "share" / "uv" / "python")
    arch_lib_dir = _system_arch_lib_dir()
    venv_bins = (cli_venv_bin, venv_bin)
    monty_bin = _resolve_monty_binary(venv_bins, env_path, env_map)
    monty_dir = _valid_nonroot_dir(monty_bin.parent) if monty_bin is not None else None

    read_paths = _coalesce_non_refused(
        (
            ws,
            venv_dir,
            cli_venv_dir,
            package_root,
            stdlib_dir,
            py_root,
            uv_python_dir,
            arch_lib_dir,
            monty_dir,
            code_cfg,
            code_cache,
        )
    )
    write_paths = _coalesce_non_refused((ws, code_cfg, code_cache))
    tools = _resolve_tool_commands(venv_bins, env_path, write_paths)
    exec_paths: list[Path] = [py_real]
    if monty_bin is not None:
        _append_unique(exec_paths, monty_bin)
    agent_cmd = _resolve_cli_command(venv_bins, py_real, env_path, exec_paths)
    exec_paths.extend(_python_extension_exec_dirs(stdlib_dir, (venv_dir, cli_venv_dir)))
    exec_paths = _coalesce_dirs(exec_paths)
    return {
        "home": home_dir,
        "workspace": ws,
        "venv_dir": venv_dir,
        "venv_bin": venv_bin,
        "cli_venv_dir": cli_venv_dir,
        "cli_venv_bin": cli_venv_bin,
        "package_root": package_root,
        "stdlib_dir": stdlib_dir,
        "py_root": py_root,
        "uv_python_dir": uv_python_dir,
        "arch_lib_dir": arch_lib_dir,
        "monty_bin": monty_bin,
        "py_bin": py_bin,
        "py_real": py_real,
        "code_cfg": code_cfg,
        "code_cache": code_cache,
        "tmp_dir": tmp_dir,
        "agent_command": agent_cmd,
        "read": read_paths,
        "write": write_paths,
        "exec": exec_paths,
        "tools": tools,
    }


_STATIC_EGRESS_SPECS: dict[str, EgressSpec] = {
    "anthropic": EgressSpec(
        "anthropic",
        ("api.anthropic.com",),
        "env://ANTHROPIC_API_KEY",
        "header",
        "Authorization",
        "Bearer",
    ),
    "openai": EgressSpec(
        "openai",
        ("api.openai.com",),
        "env://OPENAI_API_KEY",
        "header",
        "Authorization",
        "Bearer",
    ),
    "typesafe": EgressSpec(
        "typesafe",
        ("api.typesafe.ai",),
        "env://TYPESAFE_API_KEY",
        "header",
        "Authorization",
        "Bearer",
    ),
    "decisions_api": EgressSpec(
        "decisions_api",
        ("decisionapi.net",),
        "env://JEV_API_KEY",
        "header",
        "Authorization",
        "Bearer",
    ),
}


def _bedrock_egress_spec(
    aws_region: str,
    aws_profile: str | None,
    env: Mapping[str, str],
    *,
    section: str = "bedrock",
    host: str | None = None,
) -> EgressSpec:
    dest = (host or f"bedrock-runtime.{aws_region}.amazonaws.com",)
    if aws_profile:
        return EgressSpec(section, dest, secret_ref=f"aws://{aws_profile}")
    if nonempty_env("AWS_BEARER_TOKEN_BEDROCK", env) and not nonempty_env(
        "AWS_ACCESS_KEY_ID", env
    ):
        return EgressSpec(
            section,
            dest,
            secret_ref="env://AWS_BEARER_TOKEN_BEDROCK",
            placement="header",
            header="Authorization",
            prefix="Bearer",
        )
    return EgressSpec(section, dest, secret_ref="aws://")


def _github_egress_specs(env: Mapping[str, str]) -> list[EgressSpec]:
    gh_var = (
        "GITHUB_TOKEN"
        if nonempty_env("GITHUB_TOKEN", env)
        else ("GH_TOKEN" if nonempty_env("GH_TOKEN", env) else None)
    )
    return [
        EgressSpec(
            "github_api",
            ("api.github.com",),
            f"env://{gh_var}" if gh_var else None,
            "header" if gh_var else None,
            "Authorization" if gh_var else None,
            "Bearer" if gh_var else None,
        ),
        EgressSpec(
            "github_downloads",
            ("codeload.github.com", "objects.githubusercontent.com"),
        ),
    ]


def _google_egress_spec(env: Mapping[str, str]) -> EgressSpec:
    g_var = (
        "GEMINI_API_KEY"
        if nonempty_env("GEMINI_API_KEY", env)
        and not nonempty_env("GOOGLE_API_KEY", env)
        else "GOOGLE_API_KEY"
    )
    return EgressSpec(
        "google",
        ("generativelanguage.googleapis.com",),
        f"env://{g_var}",
        "header",
        "x-goog-api-key",
        "",
    )


def _meta_egress_spec(env: Mapping[str, str]) -> EgressSpec:
    m_var = (
        "META_API_KEY"
        if nonempty_env("META_API_KEY", env) and not nonempty_env("MODEL_API_KEY", env)
        else "MODEL_API_KEY"
    )
    return EgressSpec(
        "meta",
        ("api.meta.ai",),
        f"env://{m_var}",
        "header",
        "Authorization",
        "Bearer",
    )


def _openrouter_egress_specs(env: Mapping[str, str]) -> list[EgressSpec]:
    or_var = (
        "LITELLM_API_KEY"
        if nonempty_env("LITELLM_API_KEY", env)
        and not nonempty_env("OPENROUTER_API_KEY", env)
        else "OPENROUTER_API_KEY"
    )
    return [
        EgressSpec(
            "openrouter",
            ("openrouter.ai/api/v1/chat/*", "openrouter.ai/api/alpha/decisions"),
            f"env://{or_var}",
            "header",
            "Authorization",
            "Bearer",
        ),
        EgressSpec("openrouter_models", ("openrouter.ai/api/v1/models*",)),
    ]


def _provider_egress_entries(
    name: str,
    *,
    aws_region: str,
    aws_profile: str | None,
    env: Mapping[str, str],
) -> list[EgressSpec]:
    if name in _STATIC_EGRESS_SPECS:
        return [_STATIC_EGRESS_SPECS[name]]
    if name == "openrouter":
        return _openrouter_egress_specs(env)
    if name == "bedrock":
        return [_bedrock_egress_spec(aws_region, aws_profile, env)]
    if name == "bedrock-mantle":
        return [
            _bedrock_egress_spec(
                aws_region,
                aws_profile,
                env,
                section="bedrock_mantle",
                host=f"bedrock-mantle.{aws_region}.api.aws",
            )
        ]
    if name == "google":
        return [_google_egress_spec(env)]
    if name == "meta":
        return [_meta_egress_spec(env)]
    if name == "github_skills":
        return _github_egress_specs(env)
    return []


def _egress_specs_for_providers(
    providers: Sequence[str],
    *,
    aws_region: str,
    aws_profile: str | None,
    env: Mapping[str, str],
) -> list[EgressSpec]:
    specs: list[EgressSpec] = []
    for name in providers:
        specs.extend(
            _provider_egress_entries(
                name, aws_region=aws_region, aws_profile=aws_profile, env=env
            )
        )
    return specs
