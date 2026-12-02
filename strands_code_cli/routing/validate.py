"""Strategy schema/endpoint validation and engine readiness preflights."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from strands_code_cli.model.model_switch import normalize_model_ref
from strands_code_cli.model.provider_id import KNOWN_PROVIDERS, provider_of
from strands_code_cli.platform_io import refuse_symlink
from strands_code_cli.routing import strategy as _strategy
from strands_code_cli.routing.strategy import (
    _ENGINE_KEYS,
    _ENGINE_MODEL_ID_KEYS,
    _NATIVE_MODEL_IDS,
    _TOP_LEVEL_KEYS,
    _VALID_ORDER_ENGINES,
    DEFAULT_CONFIDENCE_THRESHOLD,
    DEFAULT_SWITCH_MARGIN,
    DEFAULT_TIE_MARGIN,
    MAX_CANDIDATES,
    NATIVE_JEV_PIN,
    RoutingEngine,
    _candidate_skip_reason,
    _effective_order,
    _parse_engine,
)
from strands_code_cli.routing.transports import (
    DECISIONS_API_DEFAULT_MODEL,
    ollama_base,
    ollama_headers,
    preflight_get,
    read_env_api_key,
    valid_base_url,
    valid_model_id,
)
from strands_code_cli.ui.console import sanitize_display


@dataclass
class ValidationReport:
    """One strategy validity judgment for ``/route validate``."""

    valid: bool
    source: Path | None
    lines: list[str] = field(default_factory=list)
    """Detail lines in display order: candidates, knobs, engine, directives."""

    def format(self) -> str:
        """Render the full report as the ``/route validate`` reply."""
        head = "Routing strategy VALID" if self.valid else "Routing strategy INVALID"
        source = str(self.source) if self.source is not None else "(no file)"
        return "\n".join([f"{head} — {source}"] + self.lines)


def _read_strategy_data(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Raw YAML mapping plus failure reason (None reason when absent-or-ok)."""
    if not path.exists():
        return (None, None)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return (None, f"unreadable: {exc}")
    if data is None:
        return (None, None)
    if not isinstance(data, dict):
        return (None, "not a mapping")
    return (data, None)


_SIMPLE_CANDIDATE_FIXES: dict[str, str] = {
    "not a mapping": "make candidates[{pos}] a mapping like {{id: provider/model}}",
    "missing id": "add id: <provider/model> to candidates[{pos}]",
    "invalid id (whitespace or control characters)": (
        "remove whitespace or control characters from candidates[{pos}].id"
    ),
    "'tier' not a string": "make candidates[{pos}].tier a string",
    "'note' not a string": "make candidates[{pos}].note a string",
    "'levels' not a string list": "make candidates[{pos}].levels a list like [low, high]",
    "'benchmarks' not a mapping": "make candidates[{pos}].benchmarks a mapping",
    "'criteria' not a string": "make candidates[{pos}].criteria a string",
}


def _candidate_fix(reason: str, pos: int) -> str:
    """Manual-edit fix line for one loader skip reason."""
    template = _SIMPLE_CANDIDATE_FIXES.get(reason)
    if template is not None:
        return template.format(pos=pos)
    if reason.startswith("unknown keys:"):
        return (
            f"remove the unknown keys from candidates[{pos}] "
            "(allowed: id, tier, note, levels, benchmarks, criteria)"
        )
    if reason.startswith("unknown benchmark keys:"):
        return (
            f"remove the unknown keys from candidates[{pos}].benchmarks "
            "(allowed: swe_verified, lmarena_coding, aa_index, pulled)"
        )
    return f"repair candidates[{pos}] ({reason})"


def _cached_decision_ids() -> set[str] | None:
    """Decisions-catalog ids from the disk cache only (None when absent)."""
    from strands_code_cli.cost.live_pricing import cached_tables

    try:
        tables = cached_tables()
    except Exception:
        return None
    decisions = tables.get("decisions")
    if not isinstance(decisions, dict):
        return None
    models = decisions.get("models")
    if not isinstance(models, dict):
        return None
    return {key for key in models if isinstance(key, str)}


def _bare_catalog_id(model_id: str) -> str:
    """Strip an aggregator prefix for the cached-catalog membership check."""
    lowered = model_id.lower()
    for prefix in ("litellm/openrouter/", "openrouter/"):
        if lowered.startswith(prefix):
            return model_id[len(prefix) :]
    return model_id


def _catalog_known(model_id: str, catalog: set[str]) -> bool:
    """True when the id is catalog-known verbatim or prefix-stripped."""
    return model_id in catalog or _bare_catalog_id(model_id) in catalog


def _openrouter_catalog_lines(decision_model: str) -> tuple[bool, list[str]]:
    """Catalog verdict lines for one OpenRouter decision model."""
    catalog = _cached_decision_ids()
    if catalog is None:
        return True, [
            f"engine: decision model {decision_model} — unchecked "
            "(no cached decisions catalog; run /cost refresh, then re-validate)"
        ]
    if _catalog_known(decision_model, catalog):
        return True, [
            f"engine: decision model {decision_model} — "
            "known in the cached decisions catalog"
        ]
    return False, [
        f"engine: INVALID — decision model {decision_model} "
        "not in the cached decisions catalog",
        "fix: pick a live id from the decisions listing "
        "(re-run /route setup), then /cost refresh and re-validate",
    ]


def _validate_openrouter_engine(engine: RoutingEngine, lines: list[str]) -> bool:
    if not engine.decision_model:
        lines.append("engine: INVALID — order lists openrouter with no decision_model")
        lines.append(
            "fix: set engine.decision_model to a decisions-catalog id, "
            "or re-run /route setup"
        )
        return False
    passed, extra = _openrouter_catalog_lines(engine.decision_model)
    lines.extend(extra)
    return passed


def _validate_local_engine(engine: RoutingEngine, lines: list[str]) -> bool:
    if not engine.local_model:
        lines.append("engine: INVALID — order lists local with no local_model")
        lines.append(
            "fix: set engine.local_model to your Ollama tag, "
            "or drop local from engine.order"
        )
        return False
    lines.append(f"engine: local model {engine.local_model} — ok")
    return True


def _validate_native_engine(engine: RoutingEngine, lines: list[str]) -> bool:
    if not engine.native_model:
        lines.append("engine: INVALID — order lists native with no native_model")
        lines.append(
            f"fix: set engine.native_model to {NATIVE_JEV_PIN}, or re-run /route setup"
        )
        return False
    if engine.native_model not in _NATIVE_MODEL_IDS:
        lines.append(
            "engine: INVALID — native model "
            f"{engine.native_model!r} is not a verified native id"
        )
        lines.append(
            f"fix: set engine.native_model to {NATIVE_JEV_PIN} "
            "(full semver pin; minor-only and prefixed forms are rejected)"
        )
        return False
    lines.append(f"engine: native model {engine.native_model} — ok")
    return True


def _validate_decisions_api_engine(engine: RoutingEngine, lines: list[str]) -> bool:
    model_id = engine.decisions_api_model or DECISIONS_API_DEFAULT_MODEL
    lines.append(f"engine: decisions_api model {model_id} — ok")
    return True


def _validate_llm_engine(engine: RoutingEngine, lines: list[str]) -> bool:
    if not engine.llm_model:
        lines.append("engine: INVALID — order lists llm with no llm_model")
        lines.append(
            "fix: set engine.llm_model to a provider/model id (e.g. openai/gpt-4o-mini)"
        )
        return False
    lines.append(f"engine: llm model {engine.llm_model} — ok")
    return True


_ENGINE_VALIDATORS = {
    "openrouter": _validate_openrouter_engine,
    "local": _validate_local_engine,
    "native": _validate_native_engine,
    "decisions_api": _validate_decisions_api_engine,
    "llm": _validate_llm_engine,
}


def _validate_single_order_engine(
    name: str, engine: RoutingEngine, lines: list[str]
) -> bool:
    """Validate one engine entry in ``engine.order`` without network I/O."""
    validator = _ENGINE_VALIDATORS.get(name)
    return True if validator is None else validator(engine, lines)


def _validate_engine_order_chain(
    raw_engine: object,
    engine: RoutingEngine,
    lines: list[str],
) -> bool:
    """Judge the engine.order chain shape plus each named engine (strict)."""
    ok = True
    if isinstance(raw_engine, dict) and "order" in raw_engine:
        raw_order = raw_engine.get("order")
        if not isinstance(raw_order, list):
            ok = False
            lines.append(
                "engine: INVALID — engine.order is not a list (the loader ignores it)"
            )
            lines.append("fix: set engine.order to a list like [native, openrouter]")
        else:
            for entry in raw_order:
                if entry not in _VALID_ORDER_ENGINES:
                    ok = False
                    lines.append(
                        f"engine: INVALID — unknown engine {entry!r} in engine.order"
                    )
                    lines.append(
                        f"fix: remove {entry!r} from engine.order "
                        "(expected native|openrouter|local|decisions_api|llm)"
                    )
    order = _effective_order(engine)
    if not order:
        lines.append("engine: order empty — routing disabled by config")
    else:
        for name in order:
            if not _validate_single_order_engine(name, engine, lines):
                ok = False
    return ok


def _validate_candidate_levels(
    entry: dict[str, Any], pos: int, cid: str, lines: list[str]
) -> bool:
    """Reject missing/empty or duplicate levels on one candidate entry."""
    safe_cid = sanitize_display(cid)
    levels = entry.get("levels")
    if not levels:
        lines.append(f"candidate #{pos} {safe_cid}: INVALID — missing or empty levels")
        lines.append(f"fix: add levels like [low, high] or [off] to candidates[{pos}]")
        return False
    norm_levels = [
        "on" if lvl is True else "off" if lvl is False else lvl for lvl in levels
    ]
    if len(dict.fromkeys(norm_levels)) != len(norm_levels):
        safe_levels = [sanitize_display(str(lvl)) for lvl in norm_levels]
        lines.append(
            f"candidate #{pos} {safe_cid}: INVALID — duplicate levels {safe_levels}"
        )
        lines.append(f"fix: remove duplicate entries from candidates[{pos}].levels")
        return False
    return True


def _has_empty_model_tail(norm_id: str) -> bool:
    """True when any slash-delimited segment after the provider prefix is empty."""
    if "/" not in norm_id:
        return False
    segments = norm_id.split("/")
    return any(not seg.strip() for seg in segments[1:])


def _validate_candidate_provider_and_dup(
    cid: str, pos: int, seen_ids: set[str], lines: list[str]
) -> bool:
    """Reject duplicate candidate ids and unresolvable provider prefixes."""
    safe_cid = sanitize_display(cid)
    ok = True
    if cid in seen_ids:
        ok = False
        lines.append(f"candidate #{pos} {safe_cid}: INVALID — duplicate candidate id")
        lines.append(f"fix: remove duplicate candidates[{pos}] entry for {safe_cid}")
    else:
        seen_ids.add(cid)
    norm_id = normalize_model_ref(cid)
    prov = provider_of(norm_id)
    if prov not in KNOWN_PROVIDERS:
        ok = False
        lines.append(
            f"candidate #{pos} {safe_cid}: INVALID — unknown provider {prov!r}"
        )
        lines.append(
            f"fix: prefix with 'litellm/openrouter/{safe_cid}' for OpenRouter "
            "or use a supported provider"
        )
    elif _has_empty_model_tail(norm_id):
        ok = False
        lines.append(
            f"candidate #{pos} {safe_cid}: INVALID — missing model name after provider prefix"
        )
        lines.append(f"fix: specify a full model id in candidates[{pos}].id")
    return ok


def _validate_candidate_entry_extra(
    entry: dict[str, Any], pos: int, seen_ids: set[str], lines: list[str]
) -> bool:
    """Strict candidate checks beyond loader syntax: levels, dups, provider."""
    cid = str(entry["id"])
    levels_ok = _validate_candidate_levels(entry, pos, cid, lines)
    prov_ok = _validate_candidate_provider_and_dup(cid, pos, seen_ids, lines)
    return levels_ok and prov_ok


def _validate_candidates(data: dict[str, Any], lines: list[str]) -> bool:
    """Judge the candidates list: one line per entry plus the 26-cap."""
    ok = True
    raw_candidates: object = data.get("candidates", [])
    if raw_candidates is None:
        raw_candidates = []
    if not isinstance(raw_candidates, list):
        lines.append("candidates: INVALID — not a list (the loader ignores it)")
        lines.append("fix: make candidates: a list of {id: ...} entries")
        return False
    usable = 0
    seen_ids: set[str] = set()
    for pos, entry in enumerate(raw_candidates):
        reason = _candidate_skip_reason(entry, pos)
        if reason is not None:
            ok = False
            lines.append(f"candidate #{pos}: SKIP — {reason}")
            lines.append(f"fix: {_candidate_fix(reason, pos)}")
            continue
        usable += 1
        if _validate_candidate_entry_extra(entry, pos, seen_ids, lines):
            lines.append(f"candidate #{pos} {sanitize_display(entry['id'])}: ok")
        else:
            ok = False
    if len(raw_candidates) > MAX_CANDIDATES:
        ok = False
        lines.append(
            f"candidates: INVALID — {len(raw_candidates)} entries "
            f"exceeds the {MAX_CANDIDATES}-candidate cap"
        )
        lines.append(
            f"fix: keep at most {MAX_CANDIDATES} candidates "
            "(the choice call caps at 26 options)"
        )
    if usable == 0:
        ok = False
        lines.append("no usable candidates — routing stays off")
        lines.append(
            "fix: add at least one candidates entry with a model id, "
            "or re-run /route setup"
        )
    return ok


def _validate_knobs(data: dict[str, Any], lines: list[str]) -> bool:
    """Judge the gate knobs: explicit in-range numbers or noted defaults."""
    ok = True
    for knob, default in (
        ("tie_margin", DEFAULT_TIE_MARGIN),
        ("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD),
        ("switch_margin", DEFAULT_SWITCH_MARGIN),
    ):
        raw_knob = data.get(knob)
        if raw_knob is None:
            lines.append(f"{knob}: {default} (default)")
        elif isinstance(raw_knob, bool) or not isinstance(raw_knob, (int, float)):
            ok = False
            lines.append(f"{knob}: INVALID — {raw_knob!r} is not a number")
            lines.append(f"fix: set {knob} to a number between 0 and 1")
        elif not 0.0 <= float(raw_knob) <= 1.0:
            ok = False
            lines.append(f"{knob}: INVALID — {raw_knob} is outside 0..1")
            lines.append(f"fix: set {knob} to a number between 0 and 1")
        else:
            lines.append(f"{knob}: {float(raw_knob)}")
    return ok


def _validate_directives(data: dict[str, Any], lines: list[str]) -> None:
    """Note the directives presence (advisory only; never fails validation)."""
    directives = data.get("directives", "")
    if directives is None:
        directives = ""
    if not isinstance(directives, str):
        lines.append("note: directives is not a string (the loader ignores it)")
    elif directives.strip():
        lines.append(f"directives: present ({len(directives)} chars)")
        if len(directives) > 4096:
            lines.append(
                "warning: directives exceed ~4K chars — they ride every "
                "decision call twice, so trim for cost and accuracy"
            )
    else:
        lines.append("note: no directives — the decider picks without guidance")


def _select_strategy_source(
    repo: Path, home: Path
) -> ValidationReport | tuple[dict[str, Any], Path, str | None]:
    """Pick the winning strategy file (repo wins whole-file, else global)."""
    for path in (repo, home):
        try:
            refuse_symlink(path, "routing strategy", max_ancestors=1)
        except ValueError as exc:
            return ValidationReport(
                valid=False,
                source=None,
                lines=[
                    f"strategy path is a symlink: {exc}",
                    "fix: replace the symlink with a real file",
                ],
            )
    repo_data, repo_reason = _read_strategy_data(repo)
    home_data, home_reason = _read_strategy_data(home)
    if repo_data is not None:
        return repo_data, repo, None
    if home_data is not None:
        fallback = (
            f"note: repo strategy {repo} is {repo_reason} "
            "(using the global file instead) — fix the repo file or delete it"
            if repo_reason is not None
            else None
        )
        return home_data, home, fallback
    lines = []
    if repo_reason is not None:
        lines.append(f"repo strategy {repo} is {repo_reason}")
        lines.append("fix: repair the YAML or delete the file and re-run /route setup")
    if home_reason is not None:
        lines.append(f"global strategy {home} is {home_reason}")
        lines.append("fix: repair the YAML or delete the file and re-run /route setup")
    if not lines:
        lines.append("no strategy file found")
        lines.append("fix: run /route setup to create one")
    return ValidationReport(valid=False, source=None, lines=lines)


def _validate_engine_model_ids(raw_engine: object, lines: list[str]) -> bool:
    if not isinstance(raw_engine, dict):
        return True
    ok = True
    for key in _ENGINE_MODEL_ID_KEYS:
        raw_val = raw_engine.get(key)
        if isinstance(raw_val, str) and raw_val.strip() and not valid_model_id(raw_val):
            ok = False
            lines.append(
                f"engine: INVALID — {key} contains whitespace or control characters"
            )
            lines.append(
                f"fix: remove whitespace and control characters from engine.{key}"
            )
    return ok


def _validate_engine_head(raw_engine: object, lines: list[str]) -> bool:
    """Judge the engine model ids plus the local base URL (strict)."""
    if isinstance(raw_engine, dict):
        unknown_eng = sorted(set(raw_engine) - _ENGINE_KEYS)
        if unknown_eng:
            hint = (
                " (legacy 'primary' was retired — use engine.order)"
                if "primary" in unknown_eng
                else " (the loader warns and continues)"
            )
            lines.append(f"note: unknown engine keys ignored: {unknown_eng}{hint}")
    ok = _validate_engine_model_ids(raw_engine, lines)
    raw_base_url = (
        raw_engine.get("local_base_url") if isinstance(raw_engine, dict) else None
    )
    if (
        isinstance(raw_base_url, str)
        and raw_base_url.strip()
        and not valid_base_url(raw_base_url)
    ):
        ok = False
        lines.append(
            f"engine: INVALID — local_base_url {raw_base_url!r} "
            "is not an http/https URL"
        )
        lines.append("fix: set engine.local_base_url to an http(s) URL or remove it")
    return ok


def validate_strategy(
    global_path: str | Path | None = None,
    repo_path: str | Path | None = None,
) -> ValidationReport:
    """Judge the winning strategy file without network, writes, or engines."""
    repo = (
        Path(repo_path)
        if repo_path is not None
        else _strategy.default_repo_strategy_path()
    )
    home = (
        Path(global_path)
        if global_path is not None
        else _strategy.default_global_strategy_path()
    )
    selected = _select_strategy_source(repo, home)
    if isinstance(selected, ValidationReport):
        return selected
    data, source, fallback = selected
    lines = [fallback] if fallback is not None else []
    valid = True
    unknown_top = set(data) - _TOP_LEVEL_KEYS
    if unknown_top:
        lines.append(
            f"note: unknown top-level keys ignored: {sorted(unknown_top)} "
            "(the loader warns and continues)"
        )
    if not _validate_candidates(data, lines):
        valid = False
    if not _validate_knobs(data, lines):
        valid = False
    engine = _parse_engine(data.get("engine"))
    raw_engine = data.get("engine")
    if not _validate_engine_head(raw_engine, lines):
        valid = False
    if not _validate_engine_order_chain(raw_engine, engine, lines):
        valid = False
    _validate_directives(data, lines)
    return ValidationReport(valid=valid, source=source, lines=lines)


def _preflight_get(url: str, headers: dict[str, str]) -> dict[str, Any] | None:
    """One daemon preflight GET: parsed mapping or None on any failure."""
    return preflight_get(url, headers)


def _version_tuple(text: object) -> tuple[int, ...] | None:
    """Dotted version to ints; None when unparseable (fail closed)."""
    if not isinstance(text, str) or not text:
        return None
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        return None


def native_engine_ready() -> bool:
    """True when a native call is worth attempting: key present (D-06)."""
    return read_env_api_key("TYPESAFE_API_KEY") is not None


def decisions_api_engine_ready() -> bool:
    """True when a decisionapi.net call is worth attempting: JEV_API_KEY present."""
    return read_env_api_key("JEV_API_KEY") is not None


def _daemon_version_ok(root: str, headers: dict[str, str], tag: str) -> bool:
    version = _preflight_get(f"{root}/api/version", headers)
    if version is None:
        return False
    parsed = _version_tuple(version.get("version"))
    if parsed is None:
        return False
    floor = (0, 35, 1) if tag.startswith("clef") else (0, 35)
    return parsed >= floor


def _daemon_has_tag(root: str, headers: dict[str, str], tag: str) -> bool:
    tags = _preflight_get(f"{root}/api/tags", headers)
    models = tags.get("models") if tags is not None else None
    if not isinstance(models, list):
        return False
    names = {
        model["name"]
        for model in models
        if isinstance(model, dict) and isinstance(model.get("name"), str)
    }
    if tag in names:
        return True
    bare = {
        name[: -len(":latest")] if name.endswith(":latest") else name for name in names
    }
    return tag in bare


def local_engine_ready(base: str | None, tag: str) -> bool:
    """True when the Ollama daemon meets the floor and has the tag pulled."""
    resolved = ollama_base(None) if base is None else base
    if not resolved or not tag or not valid_base_url(resolved):
        return False
    root = resolved.rstrip("/")
    headers = ollama_headers(resolved)
    if not _daemon_version_ok(root, headers, tag):
        return False
    return _daemon_has_tag(root, headers, tag)
