"""Typer subcommand group for ``strands-code box`` (SANDBOX-01)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import typer

from strands_code_cli.sandbox import box as _box
from strands_code_cli.sandbox import doctor as _doctor
from strands_code_cli.ui.console import console, stderr_console
from strands_code_cli.ui.output import print_plain


def _emit_lines(lines: Sequence[str], *, err: bool = False) -> None:
    """Print plain text lines without Rich markup interpretation."""
    target = stderr_console if err else console
    for line in lines:
        print_plain(target, line)


def _cmd_box_init(
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Write box.toml and policy.dw here (defaults to ~/.config/strands-box/repos/<id>/).",
    ),
    provider: list[str] | None = typer.Option(
        None,
        "--provider",
        help="Enable an egress profile for this provider (repeatable).",
    ),
    region: str | None = typer.Option(
        None, "--region", help="AWS region for Bedrock egress host."
    ),
    aws_profile: str | None = typer.Option(
        None, "--aws-profile", help="AWS profile passed into Strands Box."
    ),
    allow_decisions_api: bool = typer.Option(
        False,
        "--allow-decisions-api",
        help="Force-enable decisionapi.net egress (auto-detected from routing.yaml or JEV_API_KEY).",
    ),
    allow_github_skills: bool = typer.Option(
        False,
        "--allow-github-skills",
        help="Allow GitHub skills marketplace egress (api.github.com + codeload/objects).",
    ),
) -> None:
    """Generate box.toml and policy.dw for the current repository."""
    try:
        res = _box.init_box_config(
            out_dir=out,
            providers=provider,
            aws_region=region,
            aws_profile=aws_profile,
            allow_decisions_api=allow_decisions_api,
            allow_github_skills=allow_github_skills,
        )
    except ValueError as exc:
        _emit_lines([f"Error: {exc}"], err=True)
        raise typer.Exit(code=1) from exc
    lines = [
        f"Wrote Strands Box config: {res.box_toml}",
        f"Wrote Dogwood policy:     {res.policy_dw}",
        f"Providers ({len(res.providers)}):        {', '.join(res.providers) or 'none'}",
    ]
    lines.extend(
        warn if warn.startswith(("Warning:", "Note:")) else f"Warning: {warn}"
        for warn in res.warnings
    )
    _emit_lines(lines)


def _cmd_box_doctor(
    config: Path | None = typer.Option(
        None, "--config", help="Path to box.toml (defaults to repo config)."
    ),
    box_bin: str | None = typer.Option(
        None, "--box-bin", help="Explicit path to the `box` binary."
    ),
) -> None:
    """Check Linux host requirements for Strands Box (x86_64, AppArmor, binaries)."""
    report = _doctor.run_box_doctor(config_path=config, box_bin=box_bin)
    _emit_lines([_doctor.format_doctor_report(report)])
    if not report.ok:
        raise typer.Exit(code=1)


def _cmd_box_run(
    ctx: typer.Context,
    config: Path | None = typer.Option(
        None, "--config", help="Path to box.toml (defaults to repo config)."
    ),
    box_bin: str | None = typer.Option(
        None, "--box-bin", help="Explicit path to the `box` binary."
    ),
) -> None:
    """Launch ``strands-code`` inside Strands Box containment."""
    extra = list(ctx.args)
    if extra and extra[0] == "--":
        extra = extra[1:]
    try:
        rc, notices = _box.launch_box_run(extra, config_path=config, box_bin=box_bin)
    except ValueError as exc:
        _emit_lines([f"Error: {exc}"], err=True)
        raise typer.Exit(code=1) from exc
    if notices:
        _emit_lines(notices, err=True)
    if rc != 0:
        raise typer.Exit(code=rc)


def build_box_app() -> typer.Typer:
    """Construct the ``strands-code box`` Typer subcommand group."""
    sub_app = typer.Typer(
        no_args_is_help=True,
        help="Manage Strands Box Linux containment configs, diagnostics, and runs.",
    )
    sub_app.command("init")(_cmd_box_init)
    sub_app.command("doctor")(_cmd_box_doctor)
    sub_app.command(
        "run",
        context_settings={
            "allow_extra_args": True,
            "ignore_unknown_options": True,
        },
    )(_cmd_box_run)
    return sub_app


box_app = build_box_app()
