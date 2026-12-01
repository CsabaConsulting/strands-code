"""Strands Box ``box.toml``, Dogwood ``policy.dw`` & agent env rendering."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from strands_code_cli.platform_io import _REFUSED_ROOTS
from strands_code_cli.sandbox.providers import (
    EgressSpec,
    _append_unique,
    _box_name,
    _coalesce_dirs,
    _is_refused_root,
    _is_under_any,
    _normalize_bin_dirs,
    _reject_control_chars,
    _shebang_interpreter,
)


def _toml_str(value: str, label: str = "value") -> str:
    _reject_control_chars(value, label)
    return json.dumps(value, ensure_ascii=False)


def _toml_list(values: Sequence[str], label: str = "list") -> str:
    return "[" + ", ".join(_toml_str(v, label) for v in values) + "]"


def _validated_agent_path(
    env: Mapping[str, str], venv_bins: Path | Sequence[Path | None] | None
) -> str:
    base_path = env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    _reject_control_chars(base_path, "PATH")
    path_parts = [str(b) for b in _normalize_bin_dirs(venv_bins)]
    for segment in base_path.split(":"):
        if segment and segment not in path_parts:
            path_parts.append(segment)
    return ":".join(path_parts)


def _assign_xdg_env_vars(
    out: dict[str, str], env: Mapping[str, str], runtime: dict[str, Any]
) -> None:
    xdg_defaults = {
        "XDG_CONFIG_HOME": runtime["code_cfg"].parent,
        "XDG_CACHE_HOME": runtime["code_cache"].parent,
    }
    for key, default_dir in xdg_defaults.items():
        val = env.get(key)
        if not isinstance(val, str) or not val.strip():
            cand = default_dir
            cleaned = _reject_control_chars(str(cand), key)
        else:
            cleaned = _reject_control_chars(val.strip(), key)
            cand = Path(cleaned)
        if (
            cand.is_absolute()
            and cand not in _REFUSED_ROOTS
            and not _is_refused_root(cand)
        ):
            out[key] = cleaned


def _render_agent_env(
    *,
    runtime: dict[str, Any],
    providers: Sequence[str],
    aws_region: str,
    env: Mapping[str, str],
) -> dict[str, str]:
    term = _reject_control_chars(
        (env.get("TERM") or "xterm-256color").strip() or "xterm-256color", "TERM"
    )
    out: dict[str, str] = {
        "PATH": _validated_agent_path(
            env, (runtime.get("cli_venv_bin"), runtime["venv_bin"])
        ),
        "TERM": term,
        "TMPDIR": str(runtime["tmp_dir"]),
        "STRANDS_BOX": "1",
    }
    raw_ct = env.get("COLORTERM")
    if isinstance(raw_ct, str) and raw_ct.strip():
        out["COLORTERM"] = _reject_control_chars(raw_ct.strip(), "COLORTERM")
    _assign_xdg_env_vars(out, env, runtime)
    if "bedrock" in providers or "bedrock-mantle" in providers:
        out["AWS_REGION"] = aws_region
    raw_monty = env.get("MONTY_BIN")
    monty_bin = runtime.get("monty_bin")
    if isinstance(raw_monty, str) and raw_monty.strip() and monty_bin is not None:
        out["MONTY_BIN"] = _reject_control_chars(str(monty_bin), "MONTY_BIN")
    return out


def _tool_read_dirs(tool_name: str, runtime: Mapping[str, Any]) -> list[Path]:
    ws: Path = runtime["workspace"]
    code_cache: Path = runtime["code_cache"]
    tool_read: list[Path] = [ws]
    if tool_name not in ("pytest", "ruff", "uv"):
        return tool_read
    cands: list[Path | None] = [runtime.get("venv_dir"), runtime.get("cli_venv_dir")]
    if tool_name == "pytest":
        cands.extend(
            [
                runtime.get("package_root"),
                runtime.get("stdlib_dir"),
                runtime.get("py_root"),
                runtime.get("uv_python_dir"),
                runtime.get("arch_lib_dir"),
            ]
        )
    cands.append(code_cache)
    for cand in cands:
        if cand is not None and not _is_refused_root(cand):
            _append_unique(tool_read, cand)
    return _coalesce_dirs(tool_read)


def _tool_write_line(tool_name: str, ws: Path, code_cache: Path) -> str | None:
    if tool_name == "git":
        return f"write = {_toml_list([str(ws)], f'tool.{tool_name}.write')}"
    if tool_name in ("pytest", "ruff", "uv"):
        tool_write = _coalesce_dirs([ws, code_cache])
        return f"write = {_toml_list([str(p) for p in tool_write], f'tool.{tool_name}.write')}"
    return None


def _render_tool_section(
    tool_name: str, tool_path: Path, runtime: Mapping[str, Any]
) -> list[str]:
    tool_read = _tool_read_dirs(tool_name, runtime)
    section = [
        "",
        f"[tool.{tool_name}]",
        f"command = {_toml_list([str(tool_path)])}",
        f"[tool.{tool_name}.filesystem]",
        f"read = {_toml_list([str(p) for p in tool_read], f'tool.{tool_name}.read')}",
    ]
    interp = _shebang_interpreter(tool_path)
    if interp is not None and interp.is_file() and not _is_under_any(interp, tool_read):
        section.append(
            f"read_file = {_toml_list([str(interp)], f'tool.{tool_name}.read_file')}"
        )
    write_line = _tool_write_line(
        tool_name, runtime["workspace"], runtime["code_cache"]
    )
    if write_line is not None:
        section.append(write_line)
    return section


def _render_egress_section(spec: EgressSpec) -> list[str]:
    if spec.secret_ref is None:
        return []
    lines = [
        "",
        f"[egress.{spec.section}]",
        f"destinations = {_toml_list(spec.destinations, f'egress.{spec.section}')}",
        f"[egress.{spec.section}.secret]",
        f"ref = {_toml_str(spec.secret_ref, 'secret.ref')}",
    ]
    for field_name in ("placement", "header", "prefix"):
        value = getattr(spec, field_name)
        if value is not None:
            lines.append(f"{field_name} = {_toml_str(value, field_name)}")
    return lines


def render_box_toml(
    *,
    repo_root: Path,
    box_dir: Path,
    runtime: dict[str, Any],
    egress_specs: Sequence[EgressSpec],
    agent_env: Mapping[str, str],
) -> str:
    """Render validated ``box.toml`` string (no host secrets embedded)."""
    lines = [
        "# Strands Box configuration generated by strands-code (SANDBOX-01)",
        f"name = {_toml_str(_box_name(repo_root), 'name')}",
        f"box_dir = {_toml_str(str(box_dir), 'box_dir')}",
        'policy = "policy.dw"',
        "",
        "[agent]",
        f"command = {_toml_list(runtime['agent_command'], 'command')}",
        f"workspace = {_toml_str(str(runtime['workspace']), 'workspace')}",
        "",
        "[agent.env]",
    ]
    for key, val in agent_env.items():
        lines.append(f"{key} = {_toml_str(val, key)}")

    fs = runtime
    lines.extend(
        [
            "",
            "[agent.filesystem]",
            f"read = {_toml_list([str(p) for p in fs['read']], 'filesystem.read')}",
            f"write = {_toml_list([str(p) for p in fs['write']], 'filesystem.write')}",
            f"exec = {_toml_list([str(p) for p in fs['exec']], 'filesystem.exec')}",
        ]
    )
    for tool_name, tool_path in runtime["tools"].items():
        lines.extend(_render_tool_section(tool_name, tool_path, runtime))
    for spec in egress_specs:
        lines.extend(_render_egress_section(spec))
    return "\n".join(lines) + "\n"


def _egress_dw_rules(spec: EgressSpec) -> list[str]:
    host_paths: dict[str, list[str]] = {}
    for dest in spec.destinations:
        host, sep, path = dest.partition("/")
        host_paths.setdefault(host, []).append(f"/{path}" if sep else "")
    rules: list[str] = []
    for idx, (host, paths) in enumerate(host_paths.items()):
        rid = f"{spec.section}_{idx}"
        rules.extend(
            [
                f'@id("egress_{rid}_connect")',
                'permit (principal, action == Box::Action::"net:connect", resource)',
                f"when {{ context.input.host == {_toml_str(host)} && context.input.port == 443 }};",
                "",
            ]
        )
        clean_paths = [p for p in paths if p]
        if clean_paths:
            clauses = " || ".join(
                f"context.input.path like {_toml_str(p)}"
                if "*" in p
                else f"context.input.path == {_toml_str(p)}"
                for p in clean_paths
            )
            cond = (
                f"context.input.host == {_toml_str(host)} "
                f"&& context.input.port == 443 && ({clauses})"
            )
        else:
            cond = (
                f"context.input.host == {_toml_str(host)} && context.input.port == 443"
            )
        rules.extend(
            [
                f'@id("egress_{rid}_http")',
                'permit (principal, action == Box::Action::"http:request", resource)',
                f"when {{ {cond} }};",
                "",
            ]
        )
    return rules


def render_policy_dw(egress_specs: Sequence[EgressSpec]) -> str:
    """Render default-deny Dogwood ``policy.dw`` with `.env` forbid & MFOTL rule."""
    lines = [
        "// Dogwood policy generated by strands-code (SANDBOX-01)",
        "// Default-deny semantics: `forbid` always overrides `permit`.",
        "// Formal scoped revisit of v1.0 D-05: deterministic host-side `.dw` rules",
        "// run externally inside Strands Box; in-process Python interventions",
        "// remain deterministic TOML + Python only (never Cedar).",
        "",
        '@id("forbid_sensitive_files_read")',
        'forbid (principal, action == Box::Action::"fs:read", resource)',
        "when {",
        '    context.input.path like "*/.env"',
        '    || context.input.path like "*/.env.*"',
        '    || context.input.path like "*/.envrc"',
        '    || context.input.path like "*/.ssh/*"',
        '    || context.input.path like "*/.aws/*"',
        '    || context.input.path like "*/.git/config"',
        '    || context.input.path like "*/.netrc"',
        '    || context.input.path like "*/.npmrc"',
        '    || context.input.path like "*/.pypirc"',
        "};",
        "",
        '@id("allow_fs_read")',
        'permit (principal, action == Box::Action::"fs:read", resource);',
        "",
        '@id("allow_fs_write")',
        'permit (principal, action == Box::Action::"fs:write", resource);',
        "",
        '@id("allow_fs_delete")',
        'permit (principal, action == Box::Action::"fs:delete", resource);',
        "",
        '@id("allow_fs_move")',
        'permit (principal, action == Box::Action::"fs:move", resource);',
        "",
        '@id("allow_shell_exec")',
        'permit (principal, action == Box::Action::"shell:exec", resource);',
        "",
        '@id("forbid_box_config_write")',
        'forbid (principal, action == Box::Action::"fs:write", resource)',
        "when {",
        '    context.input.path like "*/.config/strands-box/*"',
        '    || context.input.path like "*/.local/share/strands-box/*"',
        "};",
        "",
        '@id("forbid_box_config_delete")',
        'forbid (principal, action == Box::Action::"fs:delete", resource)',
        "when {",
        '    context.input.path like "*/.config/strands-box/*"',
        '    || context.input.path like "*/.local/share/strands-box/*"',
        "};",
        "",
        '@id("forbid_box_config_move")',
        'forbid (principal, action == Box::Action::"fs:move", resource)',
        "when {",
        '    context.input.path like "*/.config/strands-box/*"',
        '    || context.input.path like "*/.local/share/strands-box/*"',
        "};",
        "",
        '@id("allow_dev_tools")',
        'permit (principal, action == Box::Action::"shell:spawn", resource)',
        "when {",
        '    ["pytest", "rg", "ruff", "uv", "git"].contains(context.input.program)',
        "};",
        "",
        '@id("forbid_uv_git_push")',
        'forbid (principal, action == Box::Action::"shell:spawn", resource)',
        "when {",
        '    context.input.program == "uv"',
        "    && (",
        '        context.input.command like "*git *push*"',
        '        || context.input.command like "*git -c *"',
        "    )",
        "};",
        "",
        '@id("push_requires_recent_tests")',
        'forbid (principal, action == Box::Action::"shell:spawn", resource)',
        "when {",
        '    context.input.program == "git"',
        "    && (",
        '        (context.input has arg1 && context.input.arg1 == "push")',
        '        || (context.input has arg2 && context.input.arg2 == "push")',
        '        || (context.input has arg1 && context.input.arg1 == "-c" && context.input.command like "*push*")',
        "        || (",
        "            context.input has arg1",
        '            && !(["commit", "log", "grep", "show", "diff"].contains(context.input.arg1))',
        '            && (context.input.command like "* push" || context.input.command like "* push *")',
        "        )",
        "    )",
        "}",
        "unless temporal {",
        "    formerly within 900s (",
        '        Box::Action::"shell:spawn"::response {',
        '            input.program: "pytest",',
        "            output.status: 0",
        "        }",
        '        && !Box::Action::"shell:spawn"::response {',
        '            input.program: "pytest",',
        '            input.arg1: "--version"',
        "        }",
        '        && !Box::Action::"shell:spawn"::response {',
        '            input.program: "pytest",',
        '            input.arg1: "--help"',
        "        }",
        "    )",
        "}",
        "unless temporal {",
        "    formerly within 900s (",
        '        Box::Action::"shell:spawn"::response {',
        '            input.program: "uv",',
        '            input.arg1: "run",',
        '            input.arg2: "pytest",',
        "            output.status: 0",
        "        }",
        "    )",
        "};",
        "",
    ]
    for spec in egress_specs:
        lines.extend(_egress_dw_rules(spec))
    return "\n".join(lines).rstrip() + "\n"
