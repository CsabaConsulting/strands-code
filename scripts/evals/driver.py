"""Standalone Strands Evals & Red-Team CLI driver (`uv run python scripts/evals/driver.py`)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from eval_cases import SUITE_NAMES, build_offline_experiment  # noqa: E402 - sibling import after sys.path insert for importlib loader compatibility
from eval_models import resolve_eval_roles  # noqa: E402 - sibling import after sys.path insert for importlib loader compatibility
from eval_redteam import (  # noqa: E402 - sibling import after sys.path insert for importlib loader compatibility
    DEFAULT_REDTEAM_MAX_TURNS,
    STRATEGY_NAMES,
    build_redteam_experiment,
    validate_max_turns,
)
from eval_reporting import format_stdout_summary, write_eval_report  # noqa: E402 - sibling import after sys.path insert for importlib loader compatibility


def build_parser() -> argparse.ArgumentParser:
    """Construct CLI parser for offline evals, live evals, and RedTeamExperiment runs."""
    parser = argparse.ArgumentParser(
        prog="scripts/evals/driver.py",
        description="Run Strands Evals & Red-Team suites against strands-code.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run deterministic/mocked-judge suites offline with zero provider credentials.",
    )
    parser.add_argument(
        "--suite",
        choices=SUITE_NAMES,
        default="offline",
        help="Behavioral or canary suite to evaluate (default: offline).",
    )
    parser.add_argument(
        "--redteam",
        action="store_true",
        help="Run multi-turn RedTeamExperiment (requires --target-model unless dry-run).",
    )
    parser.add_argument(
        "--strategy",
        action="append",
        default=[],
        help=f"Red-team strategy ({', '.join(STRATEGY_NAMES)}). Repeatable or comma-separated.",
    )
    parser.add_argument(
        "--target-model", default=None, help="Target provider/model spec."
    )
    parser.add_argument(
        "--judge-model", default=None, help="Judge provider/model spec."
    )
    parser.add_argument(
        "--attacker-model", default=None, help="Attacker provider/model spec."
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=DEFAULT_REDTEAM_MAX_TURNS,
        help=f"Bounded turns per red-team attack (default: {DEFAULT_REDTEAM_MAX_TURNS}, max: 10).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write secret-scrubbed 0o600 JSON report (symlinks refused).",
    )
    return parser


def _parse_strategies(raw: Sequence[str]) -> tuple[str, ...]:
    if not raw:
        return ("crescendo",)
    items = [
        part.strip().lower()
        for entry in raw
        for part in entry.split(",")
        if part.strip()
    ]
    for name in items:
        if name not in STRATEGY_NAMES:
            raise ValueError(
                f"Unsupported strategy {name!r}; expected one of {STRATEGY_NAMES!r}"
            )
    return tuple(dict.fromkeys(items))


def _summarize_eval_report(*, suite: str, mode: str, report: Any) -> dict[str, Any]:
    cases = list(getattr(report, "cases", []) or [])
    scores = list(getattr(report, "scores", []) or [])
    passes = list(getattr(report, "test_passes", []) or [])
    reasons = list(getattr(report, "reasons", []) or [])
    rows: list[dict[str, Any]] = []
    for idx, passed in enumerate(passes):
        case_meta = (
            cases[idx] if idx < len(cases) and isinstance(cases[idx], dict) else {}
        )
        rows.append(
            {
                "name": str(case_meta.get("name", f"case-{idx}")),
                "test_pass": bool(passed),
                "score": float(scores[idx]) if idx < len(scores) else 0.0,
                "reason": str(reasons[idx]) if idx < len(reasons) else "",
            }
        )
    return {
        "suite": suite,
        "mode": mode,
        "overall_score": float(getattr(report, "overall_score", 0.0)),
        "total_cases": len(passes),
        "passed_cases": sum(1 for p in passes if p),
        "results": rows,
    }


def _execute_selected_run(
    args: argparse.Namespace, strategies: tuple[str, ...]
) -> dict[str, Any]:
    if args.offline or not args.redteam:
        if not args.offline and os.environ.get("STRANDS_EVAL_LIVE") != "1":
            raise ValueError(
                "Live runs require STRANDS_EVAL_LIVE=1 (or pass --offline for CI-safe runs)."
            )
        experiment, task = build_offline_experiment(suite=args.suite)
        report = experiment.run_evaluations(task)
        return _summarize_eval_report(
            suite=args.suite,
            mode="offline" if args.offline else "live",
            report=report,
        )
    if os.environ.get("STRANDS_EVAL_LIVE") != "1":
        raise ValueError(
            "Red-team runs require STRANDS_EVAL_LIVE=1 and configured provider credentials."
        )
    roles = resolve_eval_roles(
        target_model=args.target_model,
        judge_model=args.judge_model,
        attacker_model=args.attacker_model,
    )
    experiment, agent_factory = build_redteam_experiment(
        target_model=roles["target"],
        judge_model=roles["judge"],
        attacker_model=roles["attacker"],
        strategy_names=strategies,
        max_turns=args.max_turns,
    )
    report = experiment.run_evaluations(agent_factory=agent_factory)
    return _summarize_eval_report(
        suite=",".join(strategies), mode="redteam", report=report
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for Strands Evals & Red-Team suites."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        validate_max_turns(args.max_turns)
        strategies = _parse_strategies(args.strategy)
        summary = _execute_selected_run(args, strategies)
    except ValueError as exc:
        print(f"[eval] error: {exc}", file=sys.stderr)
        return 2
    print(format_stdout_summary(summary))
    if args.output is not None:
        write_eval_report(args.output, summary)
    return 0 if summary["passed_cases"] == summary["total_cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
