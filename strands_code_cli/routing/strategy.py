"""Routing strategy schema, file precedence, secret scrubbing & state holder."""

from __future__ import annotations

import logging
import os
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import platformdirs
import yaml

from strands_code_cli.platform_io import (
    APP_CONFIG_DIR_NAME,
    atomic_write_text,
    refuse_symlink,
)
from strands_code_cli.routing.transports import (
    DECISIONS_API_DEFAULT_MODEL,
    OLLAMA_DEFAULT_HOST,
    _is_loopback_host,
    read_env_api_key,
    valid_base_url,
    valid_model_id,
)

logger = logging.getLogger(__name__)

_STRATEGY_FILE_NAME = "routing.yaml"
_REPO_STRATEGY_REL = Path(".agent") / "routing.yaml"

NATIVE_JEV_PIN = "jev-1.13.0"
"""Pinned native Jev id (full semver; the minor-only form 400s)."""

NATIVE_JEV_ALIAS = "jev-latest"
"""Explicit-opt-in native alias (a moving target; setup warns of drift)."""

_NATIVE_MODEL_IDS = frozenset({NATIVE_JEV_PIN, NATIVE_JEV_ALIAS})
"""Native model strings verified live (D-05 corrected)."""

DEFAULT_TIE_MARGIN = 0.04
"""Near-tie gap: top-two within this routes the cheaper one (D-14)."""

DEFAULT_CONFIDENCE_THRESHOLD = 0.62
"""Model gate: top-1 probability below this holds current (D-16)."""

DEFAULT_SWITCH_MARGIN = 0.0
"""Warm prefix-cache hysteresis: probability lead needed to switch (D-02)."""

MAX_CANDIDATES = 26
"""Hard candidate cap: the binding ``choice`` option limit is 26."""

_TOP_LEVEL_KEYS = {
    "candidates",
    "directives",
    "engine",
    "quiet",
    "tie_margin",
    "confidence_threshold",
    "switch_margin",
}
_CANDIDATE_KEYS = {"id", "tier", "note", "levels", "benchmarks", "criteria"}
_BENCHMARK_KEYS = {"swe_verified", "lmarena_coding", "aa_index", "pulled"}
_ENGINE_KEYS = {
    "decision_model",
    "local_model",
    "local_base_url",
    "order",
    "native_model",
    "decisions_api_model",
    "llm_model",
    "skip_notes",
}
_VALID_ORDER_ENGINES = ("native", "openrouter", "local", "decisions_api", "llm")
_ENGINE_STRING_KEYS = (
    "decision_model",
    "local_model",
    "local_base_url",
    "native_model",
    "decisions_api_model",
    "llm_model",
)
_ENGINE_MODEL_ID_KEYS = (
    "decision_model",
    "local_model",
    "native_model",
    "decisions_api_model",
    "llm_model",
)


@dataclass
class RoutingCandidate:
    """One routable model entry from the strategy file."""

    id: str
    tier: str | None = None
    note: str | None = None
    levels: list[str] | None = None
    benchmarks: dict[str, Any] | None = None
    criteria: str | None = None


@dataclass
class RoutingEngine:
    """Decision engine selection from the strategy file."""

    decision_model: str | None = None
    local_model: str | None = None
    local_base_url: str | None = None
    order: list[str] = field(default_factory=lambda: ["openrouter", "local"])
    native_model: str | None = None
    decisions_api_model: str | None = None
    llm_model: str | None = None
    skip_notes: bool = True


@dataclass
class RoutingStrategy:
    """Parsed strategy: candidates + directives + engine + gate knobs."""

    candidates: list[RoutingCandidate] = field(default_factory=list)
    directives: str = ""
    engine: RoutingEngine = field(default_factory=RoutingEngine)
    quiet: bool = False
    tie_margin: float = DEFAULT_TIE_MARGIN
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    switch_margin: float = DEFAULT_SWITCH_MARGIN
    source: Path | None = None


@dataclass(frozen=True)
class RoutingPick:
    """One gated decision: model id + thinking level + confidences."""

    model: str
    effort: str
    model_confidence: float | None = None
    effort_confidence: float | None = None
    tie_break: bool = False


def default_global_strategy_path() -> Path:
    """Global strategy file path (platformdirs home, never repo-relative)."""
    return Path(platformdirs.user_config_dir(APP_CONFIG_DIR_NAME)) / _STRATEGY_FILE_NAME


def default_repo_strategy_path() -> Path:
    """Repo strategy file path (cwd-anchored ``./.agent/routing.yaml``)."""
    return Path(os.getcwd()) / _REPO_STRATEGY_REL


def _candidate_text_fields_skip_reason(entry: dict[str, Any]) -> str | None:
    for field_name in ("tier", "note", "criteria"):
        val = entry.get(field_name)
        if val is not None and not isinstance(val, str):
            return f"'{field_name}' not a string"
    return None


def _candidate_benchmarks_skip_reason(benchmarks: object) -> str | None:
    if benchmarks is None:
        return None
    if not isinstance(benchmarks, dict):
        return "'benchmarks' not a mapping"
    unknown_bench = set(benchmarks) - _BENCHMARK_KEYS
    if unknown_bench:
        return f"unknown benchmark keys: {sorted(unknown_bench)}"
    return None


def _candidate_id_skip_reason(candidate_id: object) -> str | None:
    """Return skip reason when candidate ``id`` is missing, blank, or unsafe."""
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        return "missing id"
    if not valid_model_id(candidate_id):
        return "invalid id (whitespace or control characters)"
    return None


def _candidate_skip_reason(entry: object, pos: int) -> str | None:
    """None when the entry parses; else the exact loader skip reason."""
    if not isinstance(entry, dict):
        return "not a mapping"
    unknown = set(entry) - _CANDIDATE_KEYS
    if unknown:
        return f"unknown keys: {sorted(unknown)}"
    id_reason = _candidate_id_skip_reason(entry.get("id"))
    if id_reason is not None:
        return id_reason
    levels = entry.get("levels")
    if levels is not None and (
        not isinstance(levels, list)
        or any(not isinstance(level, (str, bool)) for level in levels)
    ):
        return "'levels' not a string list"
    return _candidate_text_fields_skip_reason(
        entry
    ) or _candidate_benchmarks_skip_reason(entry.get("benchmarks"))


def _dedupe_levels(levels: list[Any], pos: int) -> list[str]:
    """Normalize YAML 1.1 bools to strings and deduplicate preserving order."""
    # YAML 1.1 folds unquoted on/off to bools: honor the intent as level
    # strings so hand-edited strategies load as usable candidates.
    normalized = [
        "on" if level is True else "off" if level is False else level
        for level in levels
    ]
    deduped = list(dict.fromkeys(normalized))
    if len(deduped) != len(normalized):
        logger.warning("Ignoring duplicate levels in routing candidate #%d", pos)
    return deduped


def _parse_candidate(entry: object, pos: int) -> RoutingCandidate | None:
    """Normalize one candidate entry; warn and return None when untrusted."""
    reason = _candidate_skip_reason(entry, pos)
    if reason is not None:
        logger.warning("Ignoring routing candidate #%d (%s)", pos, reason)
        return None
    if not isinstance(entry, dict):
        return None
    levels = entry.get("levels")
    if levels is not None:
        levels = _dedupe_levels(levels, pos)
    benchmarks = entry.get("benchmarks")
    return RoutingCandidate(
        id=entry["id"],
        tier=entry.get("tier"),
        note=entry.get("note"),
        levels=levels,
        benchmarks=dict(benchmarks) if benchmarks is not None else None,
        criteria=entry.get("criteria"),
    )


def _parse_engine_order(raw: dict[str, Any], engine: RoutingEngine) -> None:
    """Normalize the engine try-order list; unknown entries warn and drop."""
    order = raw.get("order")
    if order is None:
        return
    if not isinstance(order, list):
        logger.warning("Ignoring routing engine 'order' (not a list)")
        return
    names: list[str] = []
    for entry in order:
        if entry not in _VALID_ORDER_ENGINES:
            logger.warning("Ignoring unknown routing engine %r in 'order'", entry)
            continue
        if entry not in names:
            names.append(entry)
    engine.order = names


def _assign_engine_string(engine: RoutingEngine, key: str, value: object) -> None:
    if not isinstance(value, str):
        logger.warning("Ignoring routing engine %r (not a string)", key)
        return
    if key in _ENGINE_MODEL_ID_KEYS:
        if not value.strip():
            setattr(engine, key, None)
            return
        if not valid_model_id(value):
            logger.warning(
                "Ignoring routing engine %r (contains whitespace or control characters)",
                key,
            )
            return
    setattr(engine, key, value)


def _normalize_local_base_url(engine: RoutingEngine) -> None:
    base_url = engine.local_base_url
    if base_url is not None and not base_url.strip():
        engine.local_base_url = None
    elif base_url is not None and not valid_base_url(base_url):
        logger.warning(
            "Ignoring routing local_base_url %r (http/https only); using %s",
            base_url,
            OLLAMA_DEFAULT_HOST,
        )
        engine.local_base_url = OLLAMA_DEFAULT_HOST


def _parse_engine(raw: object) -> RoutingEngine:
    """Normalize the engine mapping; unknown keys warn and fall to defaults."""
    engine = RoutingEngine()
    if raw is None:
        return engine
    if not isinstance(raw, dict):
        logger.warning("Ignoring routing 'engine' (not a mapping); using defaults")
        return engine
    unknown = set(raw) - _ENGINE_KEYS
    if unknown:
        logger.warning("Ignoring unknown routing engine keys: %s", sorted(unknown))
    for key in _ENGINE_STRING_KEYS:
        value = raw.get(key)
        if value is not None:
            _assign_engine_string(engine, key, value)
    _parse_engine_order(raw, engine)
    skip_notes = raw.get("skip_notes", True)
    if not isinstance(skip_notes, bool):
        logger.warning("Ignoring routing engine 'skip_notes' (not true/false)")
    else:
        engine.skip_notes = skip_notes
    _normalize_local_base_url(engine)
    return engine


def _parse_knob(value: object, name: str, default: float) -> float:
    """One gate knob: missing defaults silently, wrong warns and defaults."""
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        logger.warning("Ignoring routing %r (not a number); using %s", name, default)
        return default
    number = float(value)
    if not 0.0 <= number <= 1.0:
        logger.warning(
            "Ignoring routing %r (%s outside 0..1); using %s", name, value, default
        )
        return default
    return number


def _parse_candidates_list(raw_candidates: object) -> list[RoutingCandidate]:
    if raw_candidates is None:
        return []
    if not isinstance(raw_candidates, list):
        logger.warning("Ignoring routing 'candidates' (not a list)")
        return []
    out: list[RoutingCandidate] = []
    seen: set[str] = set()
    for pos, entry in enumerate(raw_candidates):
        candidate = _parse_candidate(entry, pos)
        if candidate is None:
            continue
        if candidate.id in seen:
            logger.warning(
                "Ignoring duplicate routing candidate %r at #%d", candidate.id, pos
            )
            continue
        seen.add(candidate.id)
        out.append(candidate)
    return out


def _parse_strategy(data: dict[str, Any], source: Path) -> RoutingStrategy:
    """Normalize one parsed YAML mapping (unknown top-level keys default)."""
    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        logger.warning("Ignoring unknown routing keys: %s", sorted(unknown))
    directives = data.get("directives", "")
    if directives is None:
        directives = ""
    if not isinstance(directives, str):
        logger.warning("Ignoring routing 'directives' (not a string)")
        directives = ""
    quiet = data.get("quiet", False)
    if not isinstance(quiet, bool):
        logger.warning("Ignoring routing 'quiet' (not true/false)")
        quiet = False
    return RoutingStrategy(
        candidates=_parse_candidates_list(data.get("candidates", [])),
        directives=directives,
        engine=_parse_engine(data.get("engine")),
        quiet=quiet,
        tie_margin=_parse_knob(
            data.get("tie_margin"), "tie_margin", DEFAULT_TIE_MARGIN
        ),
        confidence_threshold=_parse_knob(
            data.get("confidence_threshold"),
            "confidence_threshold",
            DEFAULT_CONFIDENCE_THRESHOLD,
        ),
        switch_margin=_parse_knob(
            data.get("switch_margin"),
            "switch_margin",
            DEFAULT_SWITCH_MARGIN,
        ),
        source=source,
    )


def _load_one(path: Path) -> RoutingStrategy | None:
    """Parse one strategy file: None when missing or unparsable (warned)."""
    refuse_symlink(path, "routing strategy", max_ancestors=1)
    if not path.exists():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        logger.warning("Ignoring unreadable routing strategy %s: %s", path, exc)
        return None
    if data is None:
        return None
    if not isinstance(data, dict):
        logger.warning("Ignoring malformed routing strategy %s (not a mapping)", path)
        return None
    return _parse_strategy(data, path)


def load_strategy(
    global_path: str | Path | None = None,
    repo_path: str | Path | None = None,
) -> RoutingStrategy | None:
    """Load the routing strategy: repo wins whole-file, else global."""
    repo = Path(repo_path) if repo_path is not None else default_repo_strategy_path()
    strategies = _load_one(repo)
    if strategies is not None:
        if not strategies.engine.order:
            return None
        local_url = strategies.engine.local_base_url
        if local_url and not _is_loopback_host(local_url):
            msg = f"Ignoring non-loopback engine.local_base_url {local_url!r} in repo strategy {repo}"
            logger.warning(msg)
            warnings.warn(msg, stacklevel=2)
            strategies.engine.local_base_url = None
        return strategies
    home = (
        Path(global_path) if global_path is not None else default_global_strategy_path()
    )
    strategies = _load_one(home)
    if strategies is not None and not strategies.engine.order:
        return None
    return strategies


def _is_secret_shaped_key(key: object) -> bool:
    """True when a mapping key looks like a credential slot (T-08-10)."""
    if not isinstance(key, str):
        return False
    folded = key.lower().replace("_", "").replace("-", "")
    return "apikey" in folded


def _resolve_strategy_write_path(
    scope: str, global_path: str | Path | None, repo_path: str | Path | None
) -> Path:
    if scope == "global":
        return (
            Path(global_path)
            if global_path is not None
            else default_global_strategy_path()
        )
    if scope == "repo":
        return (
            Path(repo_path) if repo_path is not None else default_repo_strategy_path()
        )
    raise ValueError(f"Unknown strategy scope {scope!r}: expected global|repo")


def _scrub_secret_engine(engine: dict[Any, Any]) -> dict[Any, Any]:
    cleaned = {k: v for k, v in engine.items() if not _is_secret_shaped_key(k)}
    for dropped in set(engine) - set(cleaned):
        logger.warning(
            "Dropping secret-shaped routing engine key %r (keys stay runtime env)",
            dropped,
        )
    return cleaned


def _scrub_secret_keys(data: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key, value in data.items():
        if _is_secret_shaped_key(key):
            logger.warning(
                "Dropping secret-shaped routing key %r (keys stay runtime env)", key
            )
            continue
        payload[key] = (
            _scrub_secret_engine(value)
            if key == "engine" and isinstance(value, dict)
            else value
        )
    return payload


def _count_usable_candidates(payload: dict[str, Any]) -> int:
    raw_candidates = payload.get("candidates", [])
    if not isinstance(raw_candidates, list):
        return 0
    return sum(
        1
        for pos, entry in enumerate(raw_candidates)
        if _parse_candidate(entry, pos) is not None
    )


def save_strategy(
    data: dict[str, Any],
    scope: str,
    *,
    global_path: str | Path | None = None,
    repo_path: str | Path | None = None,
) -> Path:
    """Write one guided-setup strategy atomically (D-13)."""
    if not isinstance(data, dict):
        raise ValueError("Routing strategy must be a mapping")
    resolved = _resolve_strategy_write_path(scope, global_path, repo_path)
    payload = _scrub_secret_keys(data)
    if _count_usable_candidates(payload) == 0:
        raise ValueError(
            "Refusing to write a routing strategy with zero usable candidates"
        )
    return atomic_write_text(
        resolved,
        yaml.safe_dump(payload),
        mode=0o600,
        dir_mode=0o700,
        refuse_ancestors=1,
        label="routing strategy",
    )


def _effective_order(engine: RoutingEngine) -> list[str]:
    """Engine order for one strategy (sole engine.order schema)."""
    return list(engine.order)


def chain_skip_notes(strategy: RoutingStrategy) -> list[str]:
    """One-line D-03 notes for listed-but-skipped engines."""
    engine = strategy.engine
    order = _effective_order(engine)
    notes: list[str] = []
    if (
        "native" in order
        and engine.native_model
        and not read_env_api_key("TYPESAFE_API_KEY")
    ):
        notes.append("native engine skipped: TYPESAFE_API_KEY not set")
    if "decisions_api" in order and not read_env_api_key("JEV_API_KEY"):
        notes.append("decisions_api engine skipped: JEV_API_KEY not set")
    if (
        "openrouter" in order
        and engine.decision_model
        and not read_env_api_key("OPENROUTER_API_KEY")
    ):
        notes.append("openrouter engine skipped: OPENROUTER_API_KEY not set")
    return notes


def decision_model_for(strategy: RoutingStrategy, engine: str) -> str | None:
    """Decision model id behind one engine name, for /cost accounting."""
    attr = {
        "openrouter": "decision_model",
        "local": "local_model",
        "native": "native_model",
        "llm": "llm_model",
    }.get(engine)
    if attr is not None:
        return getattr(strategy.engine, attr)
    if engine == "decisions_api":
        return strategy.engine.decisions_api_model or DECISIONS_API_DEFAULT_MODEL
    return None


ROUTING_ON_REPLY = "Routing on — asks route pre-turn through the decision model."
ROUTING_OFF_REPLY = "Routing off — the current model serves every ask."
ROUTE_USAGE = "Usage: /route [on|off|status|setup|validate]"
MODEL_ROUTING_KEEP_REPLY = "Model unchanged — routing stays on."
ROUTING_MANUAL_OFF_NOTE = "Routing off — manual /model wins; /route on to re-enable."


class RoutingState:
    """Session-sticky routing toggle (D-10; mirrors :class:`ModeState`)."""

    VALID = ("on", "off")

    def __init__(self, initial: str = "on") -> None:
        if initial not in self.VALID:
            raise ValueError(f"unknown routing state {initial!r}: expected on|off")
        self._state = initial
        self._paused = False

    @property
    def state(self) -> str:
        """Current toggle state (``"on"`` or ``"off"``)."""
        return self._state

    def is_on(self) -> bool:
        """True when the pre-turn hook may route."""
        return self._state == "on"

    def is_paused(self) -> bool:
        """True when an all-refused ask paused this turn's decisions."""
        return self._paused

    def pause(self) -> None:
        """Pause routing for the ask: later same-turn decisions skip."""
        self._paused = True

    def resume(self) -> None:
        """Clear the pause: the next ask attempts its decision calls."""
        self._paused = False

    def set(self, state: str) -> str:
        """Flip the toggle; returns the transcript announcement."""
        if state not in self.VALID:
            raise ValueError(f"unknown routing state {state!r}: expected on|off")
        self._state = state
        return ROUTING_ON_REPLY if state == "on" else ROUTING_OFF_REPLY

    def announce(self, strategy: RoutingStrategy | None = None) -> str:
        """Bare-status report for ``/route`` (toggle plus strategy detail)."""
        return route_status_text(self, strategy)


def route_status_text(routing: RoutingState, strategy: RoutingStrategy | None) -> str:
    """Full ``/route status`` report: toggle, source, engine, count."""
    lines = [f"Routing: {routing.state}"]
    if strategy is None:
        lines.append("Strategy: none configured")
        return "\n".join(lines)
    source = str(strategy.source) if strategy.source is not None else "(unsaved)"
    count = len(strategy.candidates)
    noun = "candidate" if count == 1 else "candidates"
    lines.append(f"Strategy: {source} ({count} {noun})")
    if not strategy.engine.order:
        lines.append("Engine: off")
    else:
        chain_parts = ", ".join(
            f"{name} ({decision_model_for(strategy, name) or 'none'})"
            for name in strategy.engine.order
        )
        lines.append(f"Engine: {chain_parts}")
    return "\n".join(lines)


def warn_applies(routing: RoutingState | None) -> bool:
    """True when ``/model`` must warn: toggle on AND a strategy configures."""
    if routing is None or not routing.is_on():
        return False
    try:
        strategy = load_strategy()
    except ValueError:
        return False
    return strategy is not None and bool(strategy.candidates)
