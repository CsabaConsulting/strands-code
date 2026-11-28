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

_MAX_SCRUB_DEPTH = 32


def scrub_eval_payload(
    obj: Any, *, _depth: int = 0, _seen: set[int] | None = None
) -> Any:
    """Recursively scrub credentials from containers with cycle and depth guards."""
    if _depth > _MAX_SCRUB_DEPTH:
        return "[truncated]"
    if isinstance(obj, str):
        return scrub_credentials(obj)
    if obj is None or isinstance(obj, (bool, int)):
        return obj
    if isinstance(obj, float):
        return None if not math.isfinite(obj) else obj
    if not isinstance(obj, (Mapping, list, tuple)):
        return scrub_credentials(str(obj))
    active = _seen if _seen is not None else set()
    obj_id = id(obj)
    if obj_id in active:
        return "[truncated]"
    active.add(obj_id)
    try:
        return _scrub_container(obj, _depth=_depth, _seen=active)
    finally:
        active.discard(obj_id)


def _scrub_container(
    obj: Mapping[Any, Any] | list[Any] | tuple[Any, ...],
    *,
    _depth: int,
    _seen: set[int],
) -> Any:
    if isinstance(obj, Mapping):
        return {
            scrub_credentials(str(k)): scrub_eval_payload(
                v, _depth=_depth + 1, _seen=_seen
            )
            for k, v in obj.items()
        }
    return [scrub_eval_payload(item, _depth=_depth + 1, _seen=_seen) for item in obj]


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def format_stdout_summary(report: Mapping[str, Any]) -> str:
    """Render a terminal-safe, credential-scrubbed multi-line summary."""
    cleaned = scrub_eval_payload(report)
    if not isinstance(cleaned, Mapping):
        cleaned = {}
    suite = sanitize_display(cleaned.get("suite", "eval"), max_len=80)
    mode = sanitize_display(cleaned.get("mode", "offline"), max_len=40)
    total = _safe_int(cleaned.get("total_cases"), 0)
    passed = _safe_int(cleaned.get("passed_cases"), 0)
    lines = [f"[eval] suite={suite} mode={mode} passed={passed}/{total}"]
    results = cleaned.get("results", [])
    if isinstance(results, list):
        for item in results:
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
    target = Path(output_path)
    atomic_write_text(
        target,
        serialized,
        mode=0o600,
        refuse_ancestors=max(2, len(target.parents)),
        label="eval report",
    )
    return target
