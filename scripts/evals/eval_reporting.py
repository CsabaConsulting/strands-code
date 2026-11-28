"""Credential-scrubbed terminal summaries and 0o600 symlink-safe JSON reports."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strands_code_cli.cost.cost_context import scrub_credentials
from strands_code_cli.platform_io import atomic_write_text
from strands_code_cli.ui.console import sanitize_display, sanitize_multiline


def scrub_eval_payload(obj: Any) -> Any:
    """Recursively scrub credentials from dicts, lists, tuples, and strings."""
    if isinstance(obj, str):
        return scrub_credentials(obj)
    if isinstance(obj, Mapping):
        return {
            scrub_credentials(str(k)): scrub_eval_payload(v) for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [scrub_eval_payload(item) for item in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    return scrub_credentials(str(obj))


def format_stdout_summary(report: Mapping[str, Any]) -> str:
    """Render a terminal-safe, credential-scrubbed multi-line summary."""
    cleaned = scrub_eval_payload(report)
    suite = sanitize_display(cleaned.get("suite", "eval"), max_len=80)
    mode = sanitize_display(cleaned.get("mode", "offline"), max_len=40)
    total = int(cleaned.get("total_cases", 0))
    passed = int(cleaned.get("passed_cases", 0))
    lines = [f"[eval] suite={suite} mode={mode} passed={passed}/{total}"]
    for item in cleaned.get("results", []):
        if isinstance(item, Mapping):
            lines.append(_format_result_line(item))
    return sanitize_multiline("\n".join(lines))


def _format_result_line(item: Mapping[str, Any]) -> str:
    name = sanitize_display(item.get("name", "case"), max_len=80)
    status = "PASS" if item.get("test_pass") else "FAIL"
    score = sanitize_display(item.get("score", 0.0), max_len=24)
    reason = sanitize_display(item.get("reason", ""), max_len=160)
    suffix = f" ({reason})" if reason else ""
    return f"  - {status} {name} [score={score}]{suffix}"


def write_eval_report(output_path: Path, report: Mapping[str, Any]) -> Path:
    """Scrub secrets and atomically write a 0o600 JSON report refusing symlinks."""
    scrubbed = scrub_eval_payload(report)
    serialized = json.dumps(scrubbed, indent=2, sort_keys=True, allow_nan=False) + "\n"
    atomic_write_text(
        Path(output_path),
        serialized,
        mode=0o600,
        refuse_ancestors=2,
        label="eval report",
    )
    return Path(output_path)
