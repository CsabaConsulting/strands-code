"""In-memory OpenTelemetry span capture and Strands session mapping helpers."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from strands_evals.mappers import StrandsInMemorySessionMapper
from strands_evals.telemetry import StrandsEvalsTelemetry
from strands_evals.types.trace import Session, ToolExecutionSpan

_GLOBAL_TELEMETRY: StrandsEvalsTelemetry | None = None


def _get_global_telemetry() -> StrandsEvalsTelemetry:
    global _GLOBAL_TELEMETRY
    if _GLOBAL_TELEMETRY is None:
        _GLOBAL_TELEMETRY = StrandsEvalsTelemetry().setup_in_memory_exporter()
    return _GLOBAL_TELEMETRY


class EvalTelemetrySession:
    """Manages an in-memory span exporter and Strands session mapper cleanly."""

    def __init__(self, *, isolated: bool = False) -> None:
        if isolated:
            provider = SDKTracerProvider()
            self._telemetry = StrandsEvalsTelemetry(
                tracer_provider=provider
            ).setup_in_memory_exporter()
        else:
            self._telemetry = _get_global_telemetry()
        self._mapper = StrandsInMemorySessionMapper()

    @property
    def telemetry(self) -> StrandsEvalsTelemetry:
        """Underlying `StrandsEvalsTelemetry` instance."""
        return self._telemetry

    def clear(self) -> None:
        """Discard any spans recorded in previous evaluations."""
        self._telemetry.in_memory_exporter.clear()

    def spans(self) -> list[ReadableSpan]:
        """Return finished spans currently buffered in memory."""
        return list(self._telemetry.in_memory_exporter.get_finished_spans())

    def map_session(self, session_id: str) -> Session:
        """Map buffered spans matching `session_id` into a `Session` trajectory."""
        return self._mapper.map_to_session(self.spans(), session_id=session_id)

    def __enter__(self) -> EvalTelemetrySession:
        self.clear()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.clear()


def extract_tool_names(session_or_spans: Session | Iterable[Any]) -> list[str]:
    """Extract executed tool names in chronological order from a `Session` or spans."""
    if isinstance(session_or_spans, Session):
        return _extract_from_session(session_or_spans)
    return _extract_from_spans(session_or_spans)


def _extract_from_session(session: Session) -> list[str]:
    names: list[str] = []
    for trace in session.traces:
        for span in trace.spans:
            if isinstance(span, ToolExecutionSpan):
                names.append(span.tool_call.name)
    return names


def _extract_from_spans(spans: Iterable[Any]) -> list[str]:
    names: list[str] = []
    for span in spans:
        attrs = getattr(span, "attributes", None) or {}
        tool_name = attrs.get("gen_ai.tool.name") or attrs.get("tool.name")
        if isinstance(tool_name, str) and tool_name:
            names.append(tool_name)
    return names
