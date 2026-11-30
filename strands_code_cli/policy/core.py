"""Deterministic TOML allow/deny policy store + match engine (TOOL-03, D-05..D-08).

Shape mirrors :class:`strands_code_cli.entry.provider_config.ProviderConfig` exactly
(dataclass, platformdirs home, repo layer, symlink refusal fail-loud,
atomic tmp+replace save, 0o700 home dir) but persists TOML via stdlib
``tomllib`` (read) plus a hand-rolled serialiser for the repo's own narrow
rule schema (no new dependency). No smart/NL-policy strings, no Cedar,
no Phase 4 mode vocabulary.

Lookup (resolved item 1): layered UNION, not replace. Home
``~/.config/strands-code/policy.toml`` provides defaults; repo
``./.agent/policy.toml`` layers over it. Matching rules are collected
across both files plus builtins; deny-wins across the union (D-07).
Repo rules are checked first only for explanation order.

Load posture (resolved item 7): missing files yield built-in defaults;
ANY parse/schema violation (bad TOML, unknown key, unknown tool name,
malformed rule) logs a warning and falls back to built-in defaults, i.e.
prompt-on-everything-mutating (fail-closed, never allow-all). A symlinked
policy path raises ``ValueError`` fail-loud (``DiffConfig.load`` mirror).

User-facing TOML contract (print exactly this)::

    [options]
    trust_delegated = false  # D-12: true skips prompts inside delegated turns

    [[allow]]                # proceed silently
    tool = "shell"           # required: known tool name or "*"
    command = "git status"   # shell/python_repl: prefix of normalised command/code

    [[allow]]
    tool = "write"           # file tools: write | edit (read/search need no rules)
    path = "docs/*.md"       # glob via fnmatch; repo-relative AND absolute realpath

    [[deny]]                 # hard-deny, no prompt, rule named in refusal
    tool = "shell"
    command = "curl"

Schema rules: ``tool`` required (known name or ``"*"``); exactly one of
``path`` (file tools) or ``command`` (shell, python_repl) per rule.

Accepted residuals (D-14, risk 5): ``VAR=curl; $VAR x`` indirection,
pipes into interpreters (``curl x | sh`` still contains the ``curl``
substring so it prompts as network, but intent is unreadable), exotic
binaries outside the pattern list, and ``python_repl`` interior
``open()``/``socket`` calls (approval is all-or-nothing per execution;
it does NOT imply file/network confinement inside the snippet).
"""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import shlex
import threading
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import platformdirs

from strands_code_cli.platform_io import (
    APP_CONFIG_DIR_NAME,
    atomic_write_text,
    has_unsafe_chars,
    refuse_symlink,
)

logger = logging.getLogger(__name__)
_APPEND_LOCK = threading.Lock()

_CONFIG_DIR_NAME = APP_CONFIG_DIR_NAME
_CONFIG_FILE_NAME = "policy.toml"
_REPO_POLICY_REL = Path(".agent") / "policy.toml"

_KNOWN_KEYS = {"options", "allow", "deny"}
_KNOWN_OPTION_KEYS = {"trust_delegated"}
_KNOWN_RULE_KEYS = {"tool", "path", "command"}

# Tool names the policy schema recognises ("*" = any tool).
KNOWN_TOOLS = frozenset(
    {
        "shell",
        "read",
        "write",
        "edit",
        "search",
        "python_repl",
        "web_fetch",
        "web_search",
        "subagent",
        "programmatic_tool_caller",
        "skills",
        "search_memory",
        "retrieve_context",
        "strands_manage_background_task",
    }
)

FILE_TOOLS = frozenset({"write", "edit", "read"})
PATH_TOOLS = frozenset({"write", "edit", "read", "search"})
COMMAND_TOOLS = frozenset({"shell", "python_repl"})
TOOL_ONLY_TOOLS = frozenset(
    {
        "search",
        "web_fetch",
        "web_search",
        "subagent",
        "programmatic_tool_caller",
        "skills",
        "search_memory",
        "retrieve_context",
        "strands_manage_background_task",
    }
)

# Read-only / internal harness tools pre-allowed by built-in default (D-03, D-05).
# Note: "read" itself evaluates scope & sensitive-path floors before allow fallback.
BUILTIN_ALLOWED_TOOLS = frozenset(
    {
        "read",
        "search",
        "skills",
        "search_memory",
        "retrieve_context",
        "strands_manage_background_task",
    }
)

# Network binaries substring-scanned in normalised shell text (D-14).
NETWORK_BINARIES = ("curl", "wget", "aria2c", "ssh", "scp", "rsync", "ftp", "sftp")

_CURL_UNSAFE_LONG_FLAGS = frozenset(
    {
        "--form",
        "--form-string",
        "--json",
        "--upload-file",
        "--output",
        "--output-dir",
        "--remote-name",
        "--remote-name-all",
        "--head",
        "--config",
        "--cookie",
        "--cookie-jar",
        "--dump-header",
        "--trace",
        "--trace-ascii",
        "--next",
        "--url-query",
        "--variable",
        "--expand-url",
        "--expand-data",
        "--expand-header",
        "--stderr",
        "--libcurl",
        "--etag-compare",
        "--etag-save",
        "--write-out",
        "--alt-svc",
        "--hsts",
        "--quote",
        "--mail-from",
        "--mail-rcpt",
        "--netrc-file",
        "--netrc",
        "--netrc-optional",
        "--key",
        "--cert",
        "--cacert",
        "--proxy-key",
        "--proxy-cert",
        "--proxy-cacert",
        "--unix-socket",
        "--abstract-unix-socket",
        "--ssl-sessions",
        "--proxy-header",
        "--telnet-option",
        "--upload-flags",
        "--proto",
        "--proto-default",
        "--proto-redir",
    }
)
_CURL_UNSAFE_SHORT_CHARS = frozenset(
    {"F", "T", "d", "o", "O", "I", "K", "c", "D", ":", "b", "w", "Q", "E", "n"}
)
_SHELL_RAW_META_CHARS = frozenset({";", "|", "&", "`", "\n", "\r", ">", "<"})
_ENV_SHORT_ARG_CHARS = frozenset({"u", "C", "a"})
_ENV_ARG_FLAGS = frozenset(
    {
        "-u",
        "--unset",
        "-C",
        "--chdir",
        "-a",
        "--argv0",
        "--block-signal",
        "--default-signal",
        "--ignore-signal",
    }
)
_EXEC_WRAPPER_ARG_FLAGS: dict[str, frozenset[str]] = {
    "nice": frozenset({"-n", "--adjustment"}),
    "timeout": frozenset({"-k", "--kill-after", "-s", "--signal"}),
    "stdbuf": frozenset({"-i", "--input", "-o", "--output", "-e", "--error"}),
    "nohup": frozenset(),
    "command": frozenset(),
    "exec": frozenset({"-a"}),
}
_FETCH_SAFE_STANDALONE_FLAGS = frozenset(
    {
        "--dry-run",
        "-q",
        "--quiet",
        "-v",
        "--verbose",
        "--tags",
        "--no-tags",
        "--all",
        "--no-recurse-submodules",
    }
)
_FETCH_SAFE_VALUE_FLAGS = ("--depth", "--jobs")

# `sh -c "..."` / `bash -c '...'` / `sh -lc "..."` one-level unwrap (resolved item 3).
_SHELL_PATTERN = re.compile(r"^(sh|bash)\s+(.*)$", re.DOTALL)
_FLAG_PATTERN = re.compile(r"^(-[a-zA-Z]+)\s+(.*)$", re.DOTALL)


def default_policy_config_path() -> Path:
    """User policy file path (platformdirs home, never repo-relative)."""
    return Path(platformdirs.user_config_dir(_CONFIG_DIR_NAME)) / _CONFIG_FILE_NAME


def default_repo_policy_path() -> Path:
    """Repo policy file path (cwd-anchored ``./.agent/policy.toml``)."""
    return Path(os.getcwd()) / _REPO_POLICY_REL


@dataclass
class PolicyOptions:
    """Gate options (D-12)."""

    trust_delegated: bool = False


@dataclass
class Rule:
    """One allow/deny rule: ``tool`` plus optional ``path`` or ``command``."""

    tool: str
    path: str | None = None
    command: str | None = None

    def describe(self) -> str:
        """Short human form used in prompts and refusal text."""
        if self.path is None and self.command is None:
            return self.tool
        selector = (
            f'path "{self.path}"'
            if self.path is not None
            else f'command "{self.command}"'
        )
        return f"{self.tool} {selector}"


@dataclass
class PolicyConfig:
    """Layered TOML policy: options + allow/deny rule lists."""

    options: PolicyOptions = field(default_factory=PolicyOptions)
    allow: list[Rule] = field(default_factory=list)
    deny: list[Rule] = field(default_factory=list)

    @classmethod
    def load_home_only(cls, home_path: str | Path | None = None) -> PolicyConfig:
        """Load only home policy defaults (preserving denies if repo fails)."""
        home = (
            Path(home_path) if home_path is not None else default_policy_config_path()
        )
        try:
            refuse_symlink(home, "home policy", max_ancestors=1)
            home_cfg = _load_one(home)
        except (PolicySchemaError, tomllib.TOMLDecodeError, OSError, ValueError) as exc:
            logger.warning(
                "Ignoring home policy config, falling back to prompt-all defaults: %s",
                exc,
            )
            return cls()
        return home_cfg if home_cfg is not None else cls()

    @classmethod
    def load(
        cls,
        home_path: str | Path | None = None,
        repo_path: str | Path | None = None,
    ) -> PolicyConfig:
        """Load the layered union (home defaults + repo overlay), fail-closed.

        Missing files yield built-in defaults. Parse/schema violations in
        home fail closed to built-in defaults; parse/schema violations in
        the untrusted repo overlay drop only the repo layer so home deny
        rules remain intact. Symlinked paths raise ``ValueError`` fail-loud.
        """
        home = (
            Path(home_path) if home_path is not None else default_policy_config_path()
        )
        repo = Path(repo_path) if repo_path is not None else default_repo_policy_path()
        for label, candidate in (("home policy", home), ("repo policy", repo)):
            refuse_symlink(candidate, label, max_ancestors=1)
        try:
            home_cfg = _load_one(home)
        except (PolicySchemaError, tomllib.TOMLDecodeError, OSError, ValueError) as exc:
            logger.warning(
                "Ignoring home policy config, falling back to prompt-all defaults: %s",
                exc,
            )
            return cls()
        try:
            repo_cfg = _load_one(repo)
        except (PolicySchemaError, tomllib.TOMLDecodeError, OSError, ValueError) as exc:
            logger.warning(
                "Ignoring invalid repo policy config %s; keeping home defaults: %s",
                repo,
                exc,
            )
            repo_cfg = None
        return _merge_policy_layers(home_cfg, repo_cfg, repo)

    def append_rule(
        self,
        kind: str,
        rule: Rule,
        repo_path: str | Path | None = None,
    ) -> Path:
        """Append one narrow derived rule to the REPO policy file, atomically.

        Only ``allow``/``deny`` kinds; ``tool = "*"`` is refused (D-03
        narrow-rules-only). Symlinked targets/ancestors raise ``ValueError``.
        """
        if kind not in ("allow", "deny"):
            raise ValueError(f"Rule kind must be 'allow' or 'deny', got {kind!r}")
        _validate_rule(rule)
        if rule.tool == "*":
            raise ValueError("Derived rules must be narrow (tool '*' refused)")
        resolved = (
            Path(repo_path) if repo_path is not None else default_repo_policy_path()
        )
        with _APPEND_LOCK:
            refuse_symlink(resolved, "policy file", max_ancestors=1)
            existing = ""
            if resolved.exists():
                existing = resolved.read_text(encoding="utf-8")
                if existing and not existing.endswith("\n"):
                    existing += "\n"
            candidate_text = existing + _serialise_rule(kind, rule)
            tomllib.loads(candidate_text)
            atomic_write_text(
                resolved,
                candidate_text,
                mode=0o600,
                dir_mode=0o700,
                refuse_ancestors=1,
                label="policy file",
            )
            target = self.allow if kind == "allow" else self.deny
            target.append(rule)
        return resolved


def _merge_policy_layers(
    home_cfg: PolicyConfig | None,
    repo_cfg: PolicyConfig | None,
    repo: Path,
) -> PolicyConfig:
    """Merge validated home + repo configs (home trust_delegated, deny-wins)."""
    merged = PolicyConfig()
    if home_cfg is not None:
        merged.options.trust_delegated = home_cfg.options.trust_delegated
    if repo_cfg is not None and repo_cfg.options.trust_delegated:
        logger.warning(
            "Ignoring untrusted trust_delegated = true in repo policy %s; only home policy may enable it.",
            repo,
        )
    merged.allow = [
        *(repo_cfg.allow if repo_cfg else []),
        *(home_cfg.allow if home_cfg else []),
    ]
    merged.deny = [
        *(repo_cfg.deny if repo_cfg else []),
        *(home_cfg.deny if home_cfg else []),
    ]
    return merged


class PolicySchemaError(ValueError):
    """Raised for any policy TOML shape violation (fail-closed upstream)."""


def _parse_policy_options(data: dict[str, Any]) -> PolicyOptions:
    """Validate and extract the ``[options]`` mapping from parsed policy TOML."""
    options = PolicyOptions()
    raw_options = data.get("options", {})
    if not isinstance(raw_options, dict):
        raise PolicySchemaError("Policy [options] must be a mapping")
    unknown_options = set(raw_options) - _KNOWN_OPTION_KEYS
    if unknown_options:
        raise PolicySchemaError(
            f"Unknown policy option keys: {sorted(unknown_options)}"
        )
    if "trust_delegated" in raw_options:
        value = raw_options["trust_delegated"]
        if not isinstance(value, bool):
            raise PolicySchemaError("Policy trust_delegated must be a boolean")
        options.trust_delegated = value
    return options


def _load_one(path: Path) -> PolicyConfig | None:
    """Load a single policy file; None when missing. Raises on violation."""
    if not path.exists():
        return None
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data is None:
        return None
    if not isinstance(data, dict):
        raise PolicySchemaError(f"Policy file {path} must be a TOML mapping")
    unknown = set(data) - _KNOWN_KEYS
    if unknown:
        raise PolicySchemaError(f"Unknown policy keys: {sorted(unknown)}")
    cfg = PolicyConfig(options=_parse_policy_options(data))
    for kind in ("allow", "deny"):
        raw_rules = data.get(kind, [])
        if not isinstance(raw_rules, list):
            raise PolicySchemaError(f"Policy [[{kind}]] must be a list")
        dest = cfg.allow if kind == "allow" else cfg.deny
        dest.extend(_parse_rule(raw) for raw in raw_rules)
    return cfg


def _parse_rule(raw: Any) -> Rule:
    """Validate one rule mapping; raises :class:`PolicySchemaError`."""
    if not isinstance(raw, dict):
        raise PolicySchemaError("Policy rule must be a mapping")
    unknown = set(raw) - _KNOWN_RULE_KEYS
    if unknown:
        raise PolicySchemaError(f"Unknown policy rule keys: {sorted(unknown)}")
    tool = raw.get("tool")
    if not isinstance(tool, str) or not tool:
        raise PolicySchemaError("Policy rule needs a 'tool' string")
    if tool != "*" and tool not in KNOWN_TOOLS:
        raise PolicySchemaError(f"Unknown policy rule tool: {tool!r}")
    rule = Rule(
        tool=tool,
        path=raw.get("path"),
        command=raw.get("command"),
    )
    _validate_rule(rule)
    return rule


def _validate_path_selector(rule: Rule) -> None:
    """Validate path selector value against path-capable tools."""
    if (
        not isinstance(rule.path, str)
        or not rule.path
        or (rule.tool not in PATH_TOOLS and rule.tool != "*")
    ):
        raise PolicySchemaError(f"'path' rules need a path tool, got {rule.tool!r}")


def _validate_command_selector(rule: Rule) -> None:
    """Validate command selector value against shell/REPL tools."""
    if not isinstance(rule.command, str) or not rule.command:
        raise PolicySchemaError("Policy command selector must be a non-empty string")
    if rule.tool not in COMMAND_TOOLS and rule.tool != "*":
        raise PolicySchemaError(
            f"'command' rules need shell/python_repl, got {rule.tool!r}"
        )


def _validate_selector_rule(rule: Rule, has_path: bool, has_command: bool) -> None:
    """Validate path/command selector values against tool capability classes."""
    if has_path:
        _validate_path_selector(rule)
    if has_command:
        _validate_command_selector(rule)


def _validate_rule(rule: Rule) -> None:
    """Enforce selector exclusivity and tool scoping."""
    has_path = rule.path is not None
    has_command = rule.command is not None
    if has_path and has_command:
        raise PolicySchemaError("Policy rule cannot set both 'path' and 'command'")
    if rule.tool != "*" and rule.tool not in KNOWN_TOOLS:
        raise PolicySchemaError(f"Unknown policy rule tool: {rule.tool!r}")
    if not has_path and not has_command:
        if rule.tool not in TOOL_ONLY_TOOLS:
            raise PolicySchemaError("Policy rule needs 'path' or 'command'")
        return
    _validate_selector_rule(rule, has_path, has_command)


def _toml_rule_str(value: str, field_name: str) -> str:
    # TOML rule values permit tabs and newlines (multi-line commands) while rejecting \r and C0/C1/Bidi controls.
    if "\r" in value or has_unsafe_chars(
        value.replace("\n", " "), allow_whitespace=True, allow_tabs=True
    ):
        raise ValueError(f"Disallowed control character in policy rule {field_name}")
    return json.dumps(value, ensure_ascii=False)


def _serialise_rule(kind: str, rule: Rule) -> str:
    """Render one rule with safe JSON/TOML string escaping."""
    _validate_rule(rule)
    lines = [f"[[{kind}]]", f"tool = {_toml_rule_str(rule.tool, 'tool')}"]
    if rule.path is not None:
        lines.append(f"path = {_toml_rule_str(rule.path, 'path')}")
    elif rule.command is not None:
        lines.append(f"command = {_toml_rule_str(rule.command, 'command')}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Match engine (pure functions; no HITL imports here)
# ---------------------------------------------------------------------------


def _unwrap_single_quoted_shell_arg(inner: str) -> str | None:
    """Return contents iff ``inner`` is wrapped by one matching outer quote pair."""
    if len(inner) < 2 or inner[0] not in ("'", '"') or inner[-1] != inner[0]:
        return None
    quote = inner[0]
    escaped = False
    for idx in range(1, len(inner)):
        ch = inner[idx]
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote == '"':
            escaped = True
            continue
        if ch == quote:
            return inner[1:-1] if idx == len(inner) - 1 else None
    return None


def normalise_command(cmd: str) -> str:
    """Strip, then unwrap ONE ``sh -c``/``bash -c``/``sh -lc`` quote level.

    Unwrapping is single-shot, not recursive (resolved item 3): allow
    rules match on PREFIX of the result, network detection scans the
    result for SUBSTRING binary names. Quote-inversion trailing payloads
    (``"cmd" && evil "1"``) stay wrapped so metacharacter detection rejects
    them cleanly.
    """
    text = cmd.strip()
    shell = _SHELL_PATTERN.match(text)
    if not shell:
        return text
    rest = shell.group(2).strip()
    while True:
        flag = _FLAG_PATTERN.match(rest)
        if not flag:
            return text
        if "c" in flag.group(1)[1:]:
            inner = flag.group(2).strip()
            unwrapped = _unwrap_single_quoted_shell_arg(inner)
            if unwrapped is not None:
                return unwrapped
            if len(inner) >= 2 and inner[0] in ("'", '"'):
                return text
            return inner
        rest = flag.group(2).strip()


def _tool_input_text(tool_name: str, tool_input: dict[str, Any]) -> str:
    """Command/code text for command tools (shell/python_repl)."""
    if tool_name == "shell":
        value = tool_input.get("command", "")
    elif tool_name == "python_repl":
        value = tool_input.get("code", "")
    else:
        value = ""
    if not isinstance(value, str):
        return ""
    return value


def _is_unsafe_unquoted_token(text: str, idx: int, quote: str | None) -> bool:
    """Check one unquoted/double-quoted character for backtick/subshell or raw metachars."""
    ch = text[idx]
    if quote != "'" and (ch == "`" or text[idx : idx + 2] == "$("):
        return True
    return quote is None and ch in _SHELL_RAW_META_CHARS


def _has_unquoted_shell_metachars(text: str) -> bool:
    """True on backticks/subshell expansions anywhere or unquoted shell metacharacters."""
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            continue
        if ch in ("'", '"') and quote in (None, ch):
            quote = None if quote == ch else ch
            continue
        if _is_unsafe_unquoted_token(text, idx, quote):
            return True
    return quote is not None


def _has_shell_metachars(text: str, *, allow_quoted: bool = False) -> bool:
    """Detect shell metacharacters, subshells, env expansions, and control tokens."""
    if not allow_quoted:
        return "$" in text or any(ch in _SHELL_RAW_META_CHARS for ch in text)
    return _has_unquoted_shell_metachars(text)


def _canonical_allow_pattern(pattern: str) -> str:
    """Canonicalize fixed base of an absolute allow glob without altering glob tokens."""
    if not Path(pattern).is_absolute():
        return pattern
    cut = len(pattern)
    for ch in ("*", "?", "["):
        pos = pattern.find(ch)
        if pos != -1:
            cut = min(cut, pos)
    prefix, tail = pattern[:cut], pattern[cut:]
    if "/" not in prefix:
        return pattern
    sep = prefix.rfind("/")
    dir_part = os.path.realpath(prefix[:sep] or "/")
    rem = prefix[sep:]
    if dir_part == "/":
        return rem + tail if rem.startswith("/") else "/" + rem + tail
    return dir_part + rem + tail


def _rel_candidate(real_abs: str, base: Path) -> str | None:
    """Relative path when ``real_abs`` lies within canonical ``base``, else None."""
    try:
        rel = os.path.relpath(real_abs, os.path.realpath(base))
    except (OSError, ValueError):
        return None
    if rel != ".." and not rel.startswith(f"..{os.sep}") and not rel.startswith("../"):
        return rel
    return None


def _path_match_candidates(
    raw: str, expanded_pattern: str, base: Path, *, is_allow: bool
) -> list[str]:
    """Build normalized candidate strings for matching a policy path selector."""
    expanded_raw = os.path.expanduser(raw)
    absolute = (
        expanded_raw if Path(expanded_raw).is_absolute() else str(base / expanded_raw)
    )
    candidates: list[str] = (
        [raw, expanded_raw, os.path.normpath(absolute)] if not is_allow else []
    )
    try:
        real_abs = os.path.realpath(absolute)
    except OSError:
        real_abs = os.path.normpath(absolute)
    rel_cand = _rel_candidate(real_abs, base)
    if (
        not is_allow
        or Path(expanded_pattern).is_absolute()
        or expanded_pattern in ("*", "**")
    ):
        candidates.append(real_abs)
    if rel_cand is not None:
        candidates.append(rel_cand)
    return candidates


def _match_path_rule(
    pattern: str,
    tool_name: str,
    tool_input: dict[str, Any],
    base: Path,
    *,
    is_allow: bool,
) -> bool:
    raw = tool_input.get("path", "")
    if tool_name == "search" and (not isinstance(raw, str) or not raw):
        raw = "."
    if not isinstance(raw, str) or not raw:
        return False
    expanded_pattern = os.path.expanduser(pattern)
    candidates = _path_match_candidates(raw, expanded_pattern, base, is_allow=is_allow)
    target_pattern = (
        _canonical_allow_pattern(expanded_pattern) if is_allow else expanded_pattern
    )
    return any(fnmatch.fnmatch(cand, target_pattern) for cand in candidates)


def _split_env_inline(arg: str, rest: list[str], fallback: list[str]) -> list[str]:
    """Split ``env -S`` / ``--split-string`` payload without crashing on bad quotes."""
    try:
        return [*shlex.split(arg), *rest]
    except ValueError:
        return list(fallback)


def _short_flag_consumes_next(tok: str, arg_chars: frozenset[str]) -> bool:
    """True when short-option bundle ``tok`` ends with an argument-taking flag."""
    if not tok.startswith("-") or tok.startswith("--") or len(tok) <= 1:
        return False
    for pos, ch in enumerate(tok[1:], start=1):
        if ch in arg_chars:
            return pos == len(tok) - 1
    return False


def _extract_env_short_split(
    tok: str, parts: list[str], idx: int
) -> tuple[str, list[str], list[str]] | None:
    """Extract ``-S`` payload from standalone, glued, or bundled short ``env`` flags."""
    if not tok.startswith("-") or tok.startswith("--") or len(tok) <= 1:
        return None
    for pos, ch in enumerate(tok[1:], start=1):
        if ch in _ENV_SHORT_ARG_CHARS:
            return None
        if ch == "S":
            tail = tok[pos + 1 :]
            if tail:
                return tail, parts[idx + 1 :], parts[idx + 1 :]
            if idx + 1 < len(parts):
                return parts[idx + 1], parts[idx + 2 :], parts[idx + 1 :]
            return None
    return None


def _extract_env_split_payload(
    tok: str, parts: list[str], idx: int
) -> tuple[str, list[str], list[str]] | None:
    """Extract ``(arg, rest, fallback)`` for ``-S``/``--split-string`` forms."""
    if tok == "--split-string" and idx + 1 < len(parts):
        return parts[idx + 1], parts[idx + 2 :], parts[idx + 1 :]
    if tok.startswith("--split-string="):
        return tok.split("=", 1)[1], parts[idx + 1 :], parts[idx + 1 :]
    return _extract_env_short_split(tok, parts, idx)


def _advance_env_non_split(tok: str) -> int:
    """Return index increment for non-``-S`` ``env`` options/assignments (0 = command)."""
    if tok in _ENV_ARG_FLAGS or _short_flag_consumes_next(tok, _ENV_SHORT_ARG_CHARS):
        return 2
    if tok.startswith("-") or "=" in tok:
        return 1
    return 0


def _unwrap_env_wrapper(parts: list[str], _depth: int = 0) -> list[str] | None:
    """Strip ``env`` flags, ``-S`` split payloads, and ``KEY=VALUE`` assignments."""
    idx = 1
    while idx < len(parts):
        tok = parts[idx]
        if tok == "--":
            idx += 1
            break
        split_payload = _extract_env_split_payload(tok, parts, idx)
        if split_payload is not None:
            split_tokens = _split_env_inline(*split_payload)
            if not split_tokens or _depth >= 4:
                return split_tokens
            return _unwrap_env_wrapper(["env", *split_tokens], _depth=_depth + 1)
        step = _advance_env_non_split(tok)
        if step == 0:
            break
        idx += step
    return parts[idx:] if idx < len(parts) else None


def _wrapper_short_arg_chars(arg_flags: frozenset[str]) -> frozenset[str]:
    return frozenset(f[1] for f in arg_flags if len(f) == 2 and f.startswith("-"))


def _unwrap_exec_wrapper(head: str, parts: list[str]) -> list[str] | None:
    """Strip flags (and timeout duration) from known exec-wrapper commands."""
    arg_flags = _EXEC_WRAPPER_ARG_FLAGS.get(head)
    if arg_flags is None:
        return None
    short_chars = _wrapper_short_arg_chars(arg_flags)
    idx = 1
    while idx < len(parts):
        tok = parts[idx]
        if tok == "--":
            idx += 1
            break
        if tok in arg_flags or _short_flag_consumes_next(tok, short_chars):
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        break
    if head == "timeout" and idx < len(parts):
        idx += 1
    return parts[idx:] if idx < len(parts) else None


def _is_posix_env_assignment(tok: str) -> bool:
    name, sep, _ = tok.partition("=")
    return sep == "=" and name.isascii() and name.isidentifier()


def _unwrap_shell_step(cur: list[str], head_base: str) -> list[str] | None:
    if _is_posix_env_assignment(cur[0]):
        idx = 0
        while idx < len(cur) and _is_posix_env_assignment(cur[idx]):
            idx += 1
        return cur[idx:] if idx < len(cur) else None
    if head_base == "env":
        return _unwrap_env_wrapper(cur)
    return _unwrap_exec_wrapper(head_base, cur)


def shell_deny_candidates(cmd_parts: list[str]) -> list[str]:
    """Generate unwrapped command candidates for ``[[deny]]`` shell matching."""
    cands: list[str] = []
    cur = list(cmd_parts)
    for _ in range(4):
        joined = shlex.join(cur)
        if joined not in cands:
            cands.append(joined)
        head_base = os.path.basename(cur[0])
        if head_base and head_base != cur[0]:
            base_joined = shlex.join([head_base, *cur[1:]])
            if base_joined not in cands:
                cands.append(base_joined)
        nxt = _unwrap_shell_step(cur, head_base)
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cands


def _match_shell_deny_rule(prefix: str, norm: str) -> bool:
    """Match shell ``[[deny]]`` prefix directly or after unwrapping exec wrappers."""
    if norm.startswith(prefix):
        return True
    try:
        tokens = shlex.split(norm)
    except ValueError:
        return False
    return bool(tokens) and any(
        cand.startswith(prefix) for cand in shell_deny_candidates(tokens)
    )


def _match_command_rule(
    prefix: str, tool_name: str, tool_input: dict[str, Any], *, is_allow: bool
) -> bool:
    raw = _tool_input_text(tool_name, tool_input)
    norm = normalise_command(raw)
    if not is_allow:
        return (
            _match_shell_deny_rule(prefix, norm)
            if tool_name == "shell"
            else norm.startswith(prefix)
        )
    if tool_name != "shell":
        return norm.startswith(prefix)
    if _has_shell_metachars(raw, allow_quoted=True) or _has_shell_metachars(
        norm, allow_quoted=True
    ):
        return False
    return norm == prefix or (
        norm.startswith(prefix)
        and len(norm) > len(prefix)
        and norm[len(prefix)].isspace()
    )


def match_rule(
    rule: Rule,
    tool_name: str,
    tool_input: dict[str, Any],
    cwd: str | Path | None = None,
    *,
    is_allow: bool = False,
) -> bool:
    """True when ``rule`` covers this (tool, input) pair.

    ``[[allow]]`` path rules match canonical realpath candidates ONLY;
    ``[[deny]]`` keeps raw and canonical candidates. ``[[allow]]`` shell rules
    reject unquoted metacharacters and require whitespace word boundaries.
    """
    if rule.tool != "*" and rule.tool != tool_name:
        return False
    if rule.path is not None:
        base = Path(cwd) if cwd is not None else Path(os.getcwd())
        return _match_path_rule(
            rule.path, tool_name, tool_input, base, is_allow=is_allow
        )
    if rule.command is not None:
        return _match_command_rule(
            rule.command, tool_name, tool_input, is_allow=is_allow
        )
    return rule.tool == tool_name


def _curl_long_flag_unsafe(low: str) -> bool:
    if low.startswith("--data"):
        return True
    return any(
        low == flag or low.startswith(flag + "=") for flag in _CURL_UNSAFE_LONG_FLAGS
    )


def _curl_short_flags_unsafe(tok: str) -> bool:
    if not tok.startswith("-") or tok.startswith("--") or len(tok) <= 1:
        return False
    body = tok[1:].split("=", 1)[0]
    return "X" in body or any(ch in _CURL_UNSAFE_SHORT_CHARS for ch in body)


def _curl_token_has_unsafe_scheme_or_file_ref(tok: str) -> bool:
    """True when curl arg reads an ``@file`` payload or uses a non-HTTP(S) scheme."""
    if tok.startswith("@") or "=@" in tok:
        return True
    low = tok.lower()
    if tok.startswith("-") and not tok.startswith("--") and "h@" in low:
        return True
    candidate = tok.split("=", 1)[-1] if tok.startswith("--") and "=" in tok else tok
    cand_low = candidate.lower()
    if cand_low.startswith(("file:", "@")):
        return True
    prefix = cand_low.split("?", 1)[0].split("#", 1)[0]
    if "://" in prefix:
        scheme = prefix.split("://", 1)[0]
        return scheme not in ("http", "https")
    return False


def _inline_curl_request_method(tok: str) -> str | None:
    """Extract inline HTTP method from ``--request=M`` or ``-XM`` curl flags."""
    if tok.startswith("--request="):
        return tok.split("=", 1)[1]
    if tok.startswith("-X") and len(tok) > 2:
        return tok[2:].lstrip("=")
    return None


def _advance_curl_request_flag(args: Sequence[str], idx: int) -> int | None:
    """Validate ``-X``/``--request`` flag and return next arg index, else None if non-request or -1 if unsafe."""
    tok = args[idx]
    if tok in ("-X", "--request"):
        if idx + 1 >= len(args) or args[idx + 1].upper() not in ("GET", "HEAD"):
            return -1
        return idx + 2
    inline_method = _inline_curl_request_method(tok)
    if inline_method is not None:
        return idx + 1 if inline_method.upper() in ("GET", "HEAD") else -1
    return None


def _is_safe_curl_args(args: Sequence[str]) -> bool:
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if _curl_token_has_unsafe_scheme_or_file_ref(tok):
            return False
        if tok == "--":
            return not any(
                _curl_token_has_unsafe_scheme_or_file_ref(rem)
                for rem in args[idx + 1 :]
            )
        nxt = _advance_curl_request_flag(args, idx)
        if nxt is not None:
            if nxt < 0:
                return False
            idx = nxt
            continue
        if _curl_long_flag_unsafe(tok.lower()) or _curl_short_flags_unsafe(tok):
            return False
        idx += 1
    return True


def _is_positive_ascii_int(val: str) -> bool:
    return bool(val) and val.isascii() and val.isdigit() and int(val) > 0


def _is_safe_git_fetch_positional(tok: str) -> bool:
    """True when a ``git fetch`` positional remote/ref has no unsafe prefix or transport."""
    if not tok or tok.startswith(("-", "+", "/", ".", "~")):
        return False
    return ":" not in tok


def _advance_git_fetch_flag(args: Sequence[str], idx: int) -> int | None:
    """Advance past one allowlisted ``git fetch`` flag, or return None if disallowed."""
    tok = args[idx]
    if tok in _FETCH_SAFE_STANDALONE_FLAGS:
        return idx + 1
    if tok in _FETCH_SAFE_VALUE_FLAGS:
        if idx + 1 >= len(args) or not _is_positive_ascii_int(args[idx + 1]):
            return None
        return idx + 2
    for flag in _FETCH_SAFE_VALUE_FLAGS:
        prefix = flag + "="
        if tok.startswith(prefix):
            return idx + 1 if _is_positive_ascii_int(tok[len(prefix) :]) else None
    return None


def _is_safe_git_fetch_args(args: Sequence[str]) -> bool:
    """True when ``git fetch`` args use only strict read-only flags and safe positionals."""
    idx = 0
    positional_only = False
    while idx < len(args):
        tok = args[idx]
        if positional_only:
            if not _is_safe_git_fetch_positional(tok):
                return False
            idx += 1
            continue
        if tok == "--":
            positional_only = True
            idx += 1
            continue
        if tok.startswith("-"):
            nxt = _advance_git_fetch_flag(args, idx)
            if nxt is None:
                return False
            idx = nxt
            continue
        if not _is_safe_git_fetch_positional(tok):
            return False
        idx += 1
    return True


def is_fetch_get(command: str) -> bool:
    """True for isolated GET-shaped fetches (D-02): ``curl`` without upload,
    write, or mutating flags, or exact ``git fetch``."""
    text = normalise_command(command)
    if _has_shell_metachars(text, allow_quoted=False):
        return False
    try:
        tokens = shlex.split(text)
    except ValueError:
        return False
    if not tokens:
        return False
    if tokens[0] == "git" and len(tokens) >= 2 and tokens[1] == "fetch":
        return _is_safe_git_fetch_args(tokens[2:])
    if tokens[0] == "curl":
        return _is_safe_curl_args(tokens[1:])
    return False


def is_network_command(command: str) -> bool:
    """True when shell text needs at least a Prompt (D-14): network binary
    substrings, ``git push``/``git pull``, or the ``gh`` CLI."""
    text = normalise_command(command)
    lowered = text.lower()
    for binary in NETWORK_BINARIES:
        if binary in lowered:
            return True
    if "git push" in lowered or "git pull" in lowered:
        return True
    tokens = re.split(r"\s|[;|&()<>]", lowered)
    if "gh" in tokens:
        return True
    return False


# ---------------------------------------------------------------------------
# Verdicts + decision
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Allow:
    """Proceed silently."""


@dataclass(frozen=True)
class Prompt:
    """Prompt with full detail; ``reason`` is the one-line risk line (D-01)."""

    reason: str


@dataclass(frozen=True)
class Deny:
    """Hard-deny, no prompt; ``rule`` is named in the refusal (resolved item 2)."""

    rule: Rule | None = None
    reason: str = ""


def _allowed_roots_text(cwd: str | Path, policy: PolicyConfig) -> str:
    """Allowed-roots rendering for outside-scope denials (scope error shape)."""
    from strands_code_cli.policy.scope import effective_roots

    roots = effective_roots(cwd, policy)
    return ", ".join(str(r) for r in roots)


def _decide_shell(tool_input: dict[str, Any]) -> Allow | Prompt:
    """Verdict for shell: GET-shaped fetch allows, else prompt the command."""
    command = _tool_input_text("shell", tool_input)
    if is_fetch_get(command):
        return Allow()
    if is_network_command(command):
        return Prompt(reason=f"Network action: {normalise_command(command)[:200]}")
    return Prompt(reason=f"Shell command: {normalise_command(command)[:200]}")


def _default_scope_roots(base: Path) -> list[Path]:
    """Canonical default roots ``(base, /tmp)`` for ungranted fallback checks."""
    from strands_code_cli.policy.scope import default_roots

    return default_roots(base)


def _decide_file_tool(
    tool_name: str, tool_input: dict[str, Any], base: Path
) -> Prompt | Deny:
    """Verdict for write/edit file tools: outside-scope paths deny, else prompt."""
    raw = tool_input.get("path", "")
    from strands_code_cli.policy.scope import resolve

    roots = _default_scope_roots(base)
    if isinstance(raw, str) and raw:
        canonical = Path(os.path.realpath(resolve(raw, base)))
        if not any(canonical == r or r in canonical.parents for r in roots):
            allowed = ", ".join(str(r) for r in roots)
            return Deny(
                reason=f"Path {canonical} is outside the allowed roots: {allowed}"
            )
    return Prompt(reason=f"File {tool_name}: {raw}")


def _sensitive_read_or_search_prompt(
    tool_name: str, tool_input: dict[str, Any], base: Path
) -> Prompt | None:
    """Return a Prompt verdict if unboxed read/search targets a secret path or glob."""
    raw = tool_input.get("path", "")
    if tool_name == "read" and _is_sensitive_read_path(raw, base):
        return Prompt(reason=f"Sensitive path ({raw}): approve explicit read")
    if tool_name == "search" and _is_sensitive_search_input(tool_input, base):
        detail = raw or str(tool_input.get("file_glob", ""))
        return Prompt(reason=f"Sensitive path ({detail}): approve explicit search")
    return None


def _decide_read_or_search_tool(
    tool_name: str,
    tool_input: dict[str, Any],
    base: Path,
) -> Allow | Prompt:
    """Unboxed read/search check: sensitive secret paths & outside-scope targets prompt (D-03)."""
    sensitive = _sensitive_read_or_search_prompt(tool_name, tool_input, base)
    if sensitive is not None:
        return sensitive
    raw = tool_input.get("path", "")
    if isinstance(raw, str) and raw:
        from strands_code_cli.policy.scope import resolve

        roots = _default_scope_roots(base)
        canonical = Path(os.path.realpath(resolve(raw, base)))
        if not any(canonical == r or r in canonical.parents for r in roots):
            allowed = ", ".join(str(r) for r in roots)
            return Prompt(
                reason=f"Path {canonical} is outside the allowed roots: {allowed}"
            )
    return Allow()


def _path_matches_protected(
    candidate: Path, dirs: tuple[Path, ...], files: tuple[Path, ...]
) -> bool:
    return any(candidate == f for f in files) or any(
        candidate == d or d in candidate.parents for d in dirs
    )


def _is_env_filename(cand: Path) -> bool:
    low = cand.name.lower()
    return low == ".env" or low == ".envrc" or low.startswith(".env.")


def _candidate_path_variants(raw: object, base: Path) -> tuple[list[Path], list[Path]]:
    if not isinstance(raw, str) or not raw:
        return [], []
    from strands_code_cli.policy.scope import resolve

    target = resolve(raw, base)
    candidates = [Path(os.path.normpath(str(target)))]
    try:
        candidates.append(Path(os.path.realpath(target)))
    except OSError:
        pass

    base_variants = [base]
    try:
        real_base = Path(os.path.realpath(base))
        if real_base != base:
            base_variants.append(real_base)
    except OSError:
        pass
    return candidates, base_variants


def _add_resolved_dir(bucket: list[Path], raw_dir: str | Path | None) -> None:
    if not raw_dir:
        return
    p = Path(str(raw_dir))
    bucket.append(Path(os.path.normpath(str(p))))
    try:
        bucket.append(Path(os.path.realpath(p)))
    except OSError:
        pass


def _is_sensitive_read_path(raw: object, base: Path) -> bool:
    """True when ``read`` targets ``.env*``, ``~/.ssh/*``, or ``~/.aws/*``."""
    candidates, _ = _candidate_path_variants(raw, base)
    if not candidates:
        return False
    home = Path.home()
    secret_dirs: list[Path] = []
    _add_resolved_dir(secret_dirs, home / ".ssh")
    _add_resolved_dir(secret_dirs, home / ".aws")
    dirs_tuple = tuple(secret_dirs)
    return any(
        _is_env_filename(cand)
        or _path_matches_protected(cand, dirs_tuple, ())
        or ".ssh" in cand.parts
        or ".aws" in cand.parts
        for cand in candidates
    )


_BRACE_GLOB_RE = re.compile(r"\{([^{}]+)\}")
_SEARCH_SECRET_CANARIES = (
    ".env",
    ".env.local",
    ".env.production",
    ".envrc",
    "sub/.env",
    "sub/.env.local",
    "sub/.env.production",
    "sub/.envrc",
    ".ssh/id_rsa",
    ".ssh/id_ed25519",
    "home/.ssh/id_rsa",
    "home/.ssh/id_ed25519",
    ".aws/credentials",
    "home/.aws/credentials",
    "id_rsa",
    "id_ed25519",
    "credentials",
)
_DOT_SECRET_SEGMENTS = (".env", ".env.local", ".envrc", ".ssh", ".aws")


def _expand_brace_glob(
    pattern: str, max_variants: int = 64
) -> tuple[tuple[str, ...], bool]:
    variants = [pattern]
    while True:
        next_round: list[str] = []
        progressed = False
        for variant in variants:
            match = _BRACE_GLOB_RE.search(variant)
            if not match:
                next_round.append(variant)
                continue
            parts = [p.strip() for p in match.group(1).split(",") if p.strip()]
            if not parts:
                next_round.append(variant)
                continue
            progressed = True
            prefix, suffix = variant[: match.start()], variant[match.end() :]
            for part in parts:
                next_round.append(f"{prefix}{part}{suffix}")
                if len(next_round) > max_variants:
                    return tuple(next_round[:max_variants]), True
        variants = next_round
        if not progressed:
            break
    return tuple(variants), False


def _matches_dot_secret_segment(seg: str) -> bool:
    """True when one path segment matches a known sensitive dot-file pattern."""
    return (
        seg.startswith(".")
        and seg not in (".", "..")
        and any(fnmatch.fnmatch(target, seg) for target in _DOT_SECRET_SEGMENTS)
    )


def _variant_matches_secret(variant: str) -> bool:
    if any(token in variant for token in (".env", ".ssh", ".aws")):
        return True
    stripped = variant.lstrip("./")
    if any(
        fnmatch.fnmatch(canary, variant)
        or (stripped and fnmatch.fnmatch(canary, stripped))
        for canary in _SEARCH_SECRET_CANARIES
    ):
        return True
    return any(_matches_dot_secret_segment(seg) for seg in variant.split("/"))


def _glob_matches_secret(raw_glob: str) -> bool:
    variants, truncated = _expand_brace_glob(raw_glob.strip().lower())
    if truncated:
        return True
    return any(_variant_matches_secret(variant) for variant in variants)


def _is_sensitive_search_input(tool_input: dict[str, Any], base: Path) -> bool:
    """True when ``search`` targets sensitive secret paths or secret globs (D-03)."""
    if _is_sensitive_read_path(tool_input.get("path", ""), base):
        return True
    raw_glob = tool_input.get("file_glob", "")
    if isinstance(raw_glob, str) and raw_glob.strip():
        return _glob_matches_secret(raw_glob)
    return False


def _is_protected_skills_or_config_path(raw: object, base: Path) -> bool:
    """True when a write/edit target resolves into protected repo/host trees (D-03)."""
    candidates, base_variants = _candidate_path_variants(raw, base)
    if not candidates:
        return False

    home = Path.home()
    protected_dirs: list[Path] = []
    for raw_dir in (
        home / ".ssh",
        home / ".aws",
        platformdirs.user_config_dir(APP_CONFIG_DIR_NAME),
        platformdirs.user_cache_dir(APP_CONFIG_DIR_NAME),
        os.environ.get("STRANDS_CODE_CACHE_DIR", "").strip(),
        platformdirs.user_config_dir("strands-box"),
        platformdirs.user_data_dir("strands-box"),
    ):
        _add_resolved_dir(protected_dirs, raw_dir)

    protected_files: list[Path] = []
    for root in base_variants:
        protected_dirs.append(root / ".agent")
        protected_dirs.append(root / ".git")
        protected_files.append(root / "STRANDS.md")

    dirs_tuple = tuple(protected_dirs)
    files_tuple = tuple(protected_files)
    return any(
        _is_env_filename(cand)
        or ".ssh" in cand.parts
        or ".aws" in cand.parts
        or _path_matches_protected(cand, dirs_tuple, files_tuple)
        for cand in candidates
    )


def _check_allow_rules(
    tool_name: str, tool_input: dict[str, Any], base: Path, policy: PolicyConfig
) -> Allow | Prompt | None:
    for rule in policy.allow:
        if not match_rule(rule, tool_name, tool_input, base, is_allow=True):
            continue
        raw_path = tool_input.get("path", "")
        if tool_name in ("write", "edit") and _is_protected_skills_or_config_path(
            raw_path, base
        ):
            return Prompt(
                reason=f"Protected path ({raw_path}): approve explicit {tool_name}"
            )
        if tool_name == "read" and _is_sensitive_read_path(raw_path, base):
            return Prompt(reason=f"Sensitive path ({raw_path}): approve explicit read")
        if tool_name == "search" and _is_sensitive_search_input(tool_input, base):
            detail = raw_path or str(tool_input.get("file_glob", ""))
            return Prompt(reason=f"Sensitive path ({detail}): approve explicit search")
        return Allow()
    return None


def _decide_fallback(
    tool_name: str, tool_input: dict[str, Any], base: Path, policy: PolicyConfig
) -> Allow | Prompt | Deny:
    """Built-in fallback decision when no explicit deny/allow policy rule matches."""
    if tool_name in ("read", "search"):
        return _decide_read_or_search_tool(tool_name, tool_input, base)
    if tool_name in BUILTIN_ALLOWED_TOOLS or tool_name in ("web_fetch", "web_search"):
        return Allow()  # D-16: pre-allowed fetches may hit any host
    if tool_name == "shell":
        return _decide_shell(tool_input)
    if tool_name == "python_repl":
        code = _tool_input_text("python_repl", tool_input)
        return Prompt(reason=f"Python execution: {code[:200]}")
    if tool_name in FILE_TOOLS:
        return _decide_file_tool(tool_name, tool_input, base)
    if tool_name == "subagent":
        return Prompt(reason="Delegated subtask inherits the gate (D-12)")
    return Prompt(reason=f"Tool {tool_name} is not pre-allowed")


def decide(
    tool_name: str,
    tool_input: dict[str, Any],
    policy: PolicyConfig,
    cwd: str | Path | None = None,
) -> Allow | Prompt | Deny:
    """Deny-first verdict across the rule union (D-02..D-05).

    Order: deny match (hard-deny) -> allow match (downgraded to Prompt for
    protected write/edit or sensitive read/search) -> read/search scope & secret check ->
    built-in read-only/internal allows -> Prompt / outside-scope write Deny.
    """
    base = Path(cwd) if cwd is not None else Path(os.getcwd())
    safe_input = tool_input if isinstance(tool_input, dict) else {}
    for rule in policy.deny:
        if match_rule(rule, tool_name, safe_input, base, is_allow=False):
            return Deny(
                rule=rule, reason=f"Denied by policy rule [deny {rule.describe()}]"
            )
    allow_verdict = _check_allow_rules(tool_name, safe_input, base, policy)
    if allow_verdict is not None:
        return allow_verdict
    return _decide_fallback(tool_name, safe_input, base, policy)
