"""Strands Box read-only host binary, kernel/AppArmor & config diagnostics."""

from __future__ import annotations

import os
import platform
import re
import shutil
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strands_code_cli.platform_io import has_unsafe_chars, refuse_symlink
from strands_code_cli.sandbox.providers import (
    _reject_control_chars,
    default_box_config_dir,
)

_BOX_BINARIES: tuple[str, ...] = (
    "box",
    "strands-box-contain-trampoline",
    "strands-box-sock-alias",
)
_APPARMOR_SYSCTL = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
_APPARMOR_PROFILE = Path("/etc/apparmor.d/strands-box")
APPARMOR_PROFILE_SNIPPET = """abi <abi/4.0>,
include <tunables/global>

profile strands-box /usr/local/libexec/strands-box/{box,strands-box-contain-trampoline} flags=(unconfined) {
  userns,
  include if exists <local/strands-box>
}"""


@dataclass(frozen=True)
class BoxDoctorCheck:
    """Single read-only Linux / Box / config check."""

    name: str
    ok: bool
    detail: str
    remediation: str | None = None


@dataclass(frozen=True)
class BoxDoctorReport:
    """Aggregate report produced by :func:`run_box_doctor`."""

    checks: tuple[BoxDoctorCheck, ...]
    ok: bool


def _is_exec_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _raw_box_binary_path(
    box_bin: str | Path | None, env_map: Mapping[str, str]
) -> str | None:
    if box_bin is not None:
        return str(box_bin)
    return env_map.get("STRANDS_BOX_BIN") or shutil.which(
        "box", path=env_map.get("PATH")
    )


def discover_box_binaries(
    box_bin: str | Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[Path | None, list[str]]:
    """Locate ``box`` and verify all 3 co-located Linux helpers exist and execute."""
    env_map = os.environ if env is None else env
    raw = _raw_box_binary_path(box_bin, env_map)
    if not raw or has_unsafe_chars(raw, allow_whitespace=True, forbid_chars="\t"):
        return None, list(_BOX_BINARIES)
    cand = Path(raw).expanduser()
    if cand.is_dir():
        cand = cand / "box"
    if not _is_exec_file(cand):
        return None, list(_BOX_BINARIES)
    missing = [name for name in _BOX_BINARIES if not _is_exec_file(cand.parent / name)]
    return (cand if not missing else None), missing


def _check_linux_arch(
    system_name: str, machine: str, env_map: Mapping[str, str]
) -> BoxDoctorCheck:
    low_sys = system_name.lower()
    low_arch = machine.lower()
    if low_sys != "linux":
        return BoxDoctorCheck(
            "linux_arch",
            False,
            f"Unsupported host OS '{system_name}' (Linux required for this workflow).",
            "Run Strands Box Linux binaries on Linux aarch64 or x86_64.",
        )
    if low_arch in ("x86_64", "amd64"):
        has_flag = env_map.get("EXPERIMENTAL_X86_SUPPORT") == "TRUE"
        return BoxDoctorCheck(
            "linux_arch",
            has_flag,
            "Linux x86_64 (`EXPERIMENTAL_X86_SUPPORT=TRUE` is "
            + ("set)." if has_flag else "NOT set)."),
            None
            if has_flag
            else "Set `export EXPERIMENTAL_X86_SUPPORT=TRUE` (or use `strands-code box run`).",
        )
    return BoxDoctorCheck("linux_arch", True, f"Linux {machine} (GA supported).")


def _apparmor_has_userns(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.split("#", 1)[0].strip()
        if re.search(r"(?<![A-Za-z0-9_])userns(?![A-Za-z0-9_])", stripped):
            return True
    return False


def _check_apparmor(sysctl_path: Path, profile_path: Path) -> BoxDoctorCheck:
    if not sysctl_path.exists():
        return BoxDoctorCheck(
            "apparmor_userns",
            True,
            "No Ubuntu AppArmor userns sysctl restriction detected.",
        )
    try:
        val = sysctl_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        return BoxDoctorCheck(
            "apparmor_userns",
            False,
            f"Cannot read {sysctl_path}: {exc}",
            f"Inspect {sysctl_path} permissions or install {profile_path}.",
        )
    if val != "1":
        return BoxDoctorCheck(
            "apparmor_userns",
            True,
            f"AppArmor userns restriction disabled ({sysctl_path.name}={val}).",
        )
    if profile_path.is_file():
        try:
            profile_text = profile_path.read_text(encoding="utf-8")
        except OSError as exc:
            return BoxDoctorCheck(
                "apparmor_userns",
                False,
                f"Cannot read AppArmor profile {profile_path}: {exc}",
                f"Ensure {profile_path} is readable and allows `userns,`.",
            )
        if not _apparmor_has_userns(profile_text):
            return BoxDoctorCheck(
                "apparmor_userns",
                False,
                f"AppArmor profile {profile_path} is missing `userns,` rule.",
                f"Update {profile_path} with:\n{APPARMOR_PROFILE_SNIPPET}",
            )
        return BoxDoctorCheck(
            "apparmor_userns",
            True,
            f"AppArmor userns=1 with profile present ({profile_path}).",
        )
    return BoxDoctorCheck(
        "apparmor_userns",
        False,
        f"Ubuntu AppArmor blocks CLONE_NEWUSER ({sysctl_path.name}=1) and {profile_path} is missing.",
        f"Install AppArmor profile at {profile_path}:\n{APPARMOR_PROFILE_SNIPPET}",
    )


def _resolve_custom_policy_path(
    cfg_toml: Path, parsed_cfg: dict[str, Any]
) -> Path | None:
    pol_val = parsed_cfg.get("policy")
    if isinstance(pol_val, str) and pol_val.strip():
        cleaned_pol = _reject_control_chars(pol_val.strip(), "policy")
        return (
            Path(cleaned_pol)
            if Path(cleaned_pol).is_absolute()
            else cfg_toml.parent / cleaned_pol
        )
    return None


def _check_box_config(cfg_toml: Path, cfg_dw: Path) -> BoxDoctorCheck:
    try:
        refuse_symlink(cfg_toml, "box.toml", max_ancestors=3)
        refuse_symlink(cfg_dw, "policy.dw", max_ancestors=3)
    except ValueError as exc:
        return BoxDoctorCheck(
            "box_config",
            False,
            f"Symlink refused in Box config path: {exc}",
            "Remove symlinks and re-run `strands-code box init`.",
        )
    if not cfg_toml.is_file():
        return BoxDoctorCheck(
            "box_config",
            False,
            f"Config not found in {cfg_toml.parent}",
            "Run `strands-code box init` to generate box.toml and policy.dw.",
        )
    try:
        content = cfg_toml.read_text(encoding="utf-8")
        parsed_cfg = tomllib.loads(content)
        custom_pol = _resolve_custom_policy_path(cfg_toml, parsed_cfg)
        active_pol = custom_pol if custom_pol is not None else cfg_dw
        refuse_symlink(active_pol, "policy", max_ancestors=3)
    except Exception as exc:
        return BoxDoctorCheck(
            "box_config",
            False,
            f"Invalid {cfg_toml.name}: {exc}",
            "Re-run `strands-code box init` to regenerate box.toml.",
        )
    if not active_pol.is_file():
        return BoxDoctorCheck(
            "box_config",
            False,
            f"Policy not found: {active_pol}",
            "Run `strands-code box init` to generate box.toml and policy.dw.",
        )
    return BoxDoctorCheck("box_config", True, f"Valid config at {cfg_toml}")


def _check_box_binaries_layout(
    box_bin: str | Path | None, env_map: Mapping[str, str]
) -> BoxDoctorCheck:
    found_box, missing_bins = discover_box_binaries(box_bin, env=env_map)
    if found_box is not None:
        return BoxDoctorCheck(
            "box_binaries",
            True,
            f"Found co-located 3-binary layout at {found_box.parent}",
        )
    return BoxDoctorCheck(
        "box_binaries",
        False,
        f"Missing co-located Strands Box binaries: {', '.join(missing_bins)}",
        "Install `box`, `strands-box-contain-trampoline`, and `strands-box-sock-alias` into the same directory (or pass `--box-bin` / `STRANDS_BOX_BIN`).",
    )


def _check_dogwood_cli(env_map: Mapping[str, str]) -> BoxDoctorCheck:
    dw_bin = shutil.which("dogwood", path=env_map.get("PATH"))
    detail = (
        f"Optional dogwood CLI installed at {dw_bin}"
        if dw_bin
        else "Optional dogwood CLI not on PATH (Dogwood engine is embedded in `box`)."
    )
    return BoxDoctorCheck("dogwood_cli", True, detail)


def run_box_doctor(
    repo_root: Path | None = None,
    *,
    config_path: Path | None = None,
    box_bin: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    system_name: str | None = None,
    machine: str | None = None,
    apparmor_sysctl_path: Path | None = None,
    apparmor_profile_path: Path | None = None,
) -> BoxDoctorReport:
    """Run read-only diagnostics covering Linux arch, 3-binary layout, AppArmor & config."""
    env_map = os.environ if env is None else env
    root = Path(os.path.realpath(repo_root if repo_root is not None else Path.cwd()))
    cfg_toml = (
        config_path
        if config_path is not None
        else default_box_config_dir(root) / "box.toml"
    )
    cfg_dw = cfg_toml.parent / "policy.dw"
    py_real = Path(os.path.realpath(sys.executable))
    checks = (
        _check_linux_arch(
            system_name or platform.system(),
            machine or platform.machine(),
            env_map,
        ),
        _check_box_binaries_layout(box_bin, env_map),
        _check_apparmor(
            apparmor_sysctl_path or _APPARMOR_SYSCTL,
            apparmor_profile_path or _APPARMOR_PROFILE,
        ),
        _check_dogwood_cli(env_map),
        _check_box_config(cfg_toml, cfg_dw),
        BoxDoctorCheck(
            "uv_python_realpath", True, f"Python realpath resolved to {py_real}"
        ),
    )
    return BoxDoctorReport(checks=checks, ok=all(c.ok for c in checks))


def format_doctor_report(report: BoxDoctorReport) -> str:
    """Render plain-text diagnostic summary (no secrets)."""
    lines = ["Strands Box Linux Diagnostics:"]
    for chk in report.checks:
        tag = "[OK]" if chk.ok else "[FAIL]"
        lines.append(f"  {tag} {chk.name}: {chk.detail}")
        if chk.remediation:
            lines.append(f"       fix: {chk.remediation}")
    lines.append(
        "Status: READY" if report.ok else "Status: ACTION REQUIRED (see [FAIL] items)"
    )
    return "\n".join(lines)
