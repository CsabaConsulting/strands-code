"""strands-code conversational CLI (Phase 1 tracer slice)."""

from __future__ import annotations

from strands_code_cli.platform_io import disable_cwd_dotenv

disable_cwd_dotenv()

__all__ = ["main"]


def __getattr__(name: str):
    if name == "main":
        from strands_code_cli.entry.main import main

        return main
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
