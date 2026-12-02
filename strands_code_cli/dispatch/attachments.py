"""Inline @file resolution, gitignore-aware discovery, /file picker, and media attachments (TOOL-05)."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strands_code_cli.model.model_switch import supports_documents, supports_images
from strands_code_cli.platform_io import has_unsafe_chars, refuse_symlink_under_roots
from strands_code_cli.policy.core import (
    Allow,
    PolicyConfig,
    _is_sensitive_read_path,
    decide,
)
from strands_code_cli.policy.scope import confine, effective_roots, resolve
from strands_code_cli.policy.tool_use_guard import validate_content_blocks
from strands_code_cli.ui.console import sanitize_display

ATTACHMENT_MAX_FILE_BYTES = 4 * 1024 * 1024
"""Maximum bytes read from a single @file attachment (4 MiB, CODEACT parity)."""

ATTACHMENT_MAX_TOTAL_BYTES = 16 * 1024 * 1024
"""Maximum cumulative bytes across all @file attachments in one turn (16 MiB)."""

ATTACHMENT_MAX_COUNT = 8
"""Maximum distinct file attachments permitted in a single turn."""


@dataclass(frozen=True)
class TurnAttachmentSignals:
    """Zero-file-read pre-routing attachment modality and size signals (ROUTE-07)."""

    has_images: bool = False
    has_documents: bool = False
    estimated_text_tokens: int = 0


IMAGE_EXT_FORMATS: dict[str, str] = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".gif": "gif",
    ".webp": "webp",
}

BINARY_DOC_EXT_FORMATS: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".doc": "doc",
    ".xls": "xls",
}

_SKIP_WALK_DIRS = frozenset(
    {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", ".ruff_cache"}
)
_AT_TOKEN_RE = re.compile(r'(?<![\w/\\])@(?:(?:"([^"\r\n]+)")|([^\s"\'`]+))')
_ATTACHED_CLOSE_RE = re.compile(r"</\s*attached_file\b", re.IGNORECASE)
_DOC_NAME_UNSAFE_RE = re.compile(r"[^A-Za-z0-9 \-()\[\]]+")
_TRAILING_PUNCT = ",.;:!?)]}"


def _has_unsafe_filename_chars(name: str) -> bool:
    """True when filename contains quotes or control/format chars (Cc/Cf)."""
    return has_unsafe_chars(
        name, allow_whitespace=True, allow_newlines=False, forbid_chars='"'
    )


def _load_read_policy(real_base: Path) -> tuple[PolicyConfig | None, str | None]:
    """Load active home + repo PolicyConfig fail-closed."""
    try:
        return (PolicyConfig.load(repo_path=real_base / ".agent" / "policy.toml"), None)
    except ValueError as exc:
        return (None, f"Refused attachment read by policy: {exc}")


def _is_candidate_safe(
    candidate: Path,
    *,
    real_base: Path,
    extra_roots: tuple[Path, ...],
    policy: PolicyConfig,
) -> bool:
    """Return True if candidate is a non-symlink regular file allowed under policy."""
    if _has_unsafe_filename_chars(str(candidate)) or candidate.is_symlink():
        return False
    roots = (real_base, *extra_roots)
    try:
        rel_cand = (
            candidate.relative_to(real_base)
            if real_base in candidate.parents
            else candidate
        )
        _refuse_token_symlinks(rel_cand, real_base, roots)
        resolved = confine(candidate, real_base, extra_roots=extra_roots)
        refuse_symlink_under_roots(resolved, roots, "attachment")
    except ValueError:
        return False
    if _is_sensitive_read_path(str(candidate), real_base) or _is_sensitive_read_path(
        str(resolved), real_base
    ):
        return False
    if not isinstance(
        decide("read", {"path": str(resolved)}, policy, cwd=real_base), Allow
    ):
        return False
    return candidate.is_file()


def _git_ls_files(root: Path, limit: int) -> list[Path] | None:
    """List gitignore-filtered workspace files via git ls-files when inside a repo."""
    try:
        top = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "rev-parse", "--show-toplevel"],
            cwd=root,
            shell=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if top.returncode != 0:
            return None
        proc = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            cwd=root,
            shell=False,
            capture_output=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    items: list[Path] = []
    for raw_rel in proc.stdout.split(b"\x00"):
        if not raw_rel:
            continue
        rel = raw_rel.decode("utf-8", errors="surrogateescape")
        try:
            items.append(root / rel)
        except ValueError:
            continue
        if len(items) >= limit:
            break
    return items


def _walk_files(root: Path, limit: int) -> list[Path]:
    """Bounded os.walk fallback for directories outside a git repository."""
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in _SKIP_WALK_DIRS and not (Path(dirpath) / d).is_symlink()
        )
        for name in sorted(filenames):
            found.append(Path(dirpath) / name)
            if len(found) >= limit:
                return found
    return found


def _gather_workspace_candidates(
    real_base: Path, extra_roots: tuple[Path, ...], limit: int
) -> list[Path]:
    candidates = _git_ls_files(real_base, limit)
    if candidates is None:
        candidates = _walk_files(real_base, limit)
    for extra in extra_roots:
        if extra.is_dir() and len(candidates) < limit:
            candidates.extend(_walk_files(extra, limit - len(candidates)))
    return candidates


def _collect_unique_labels(
    candidates: list[Path],
    real_base: Path,
    extra_roots: tuple[Path, ...],
    policy: PolicyConfig,
    limit: int,
) -> list[str]:
    """Filter safe workspace candidates and deduplicate display labels."""
    results: list[str] = []
    seen: set[str] = set()
    for cand in candidates:
        if not _is_candidate_safe(
            cand, real_base=real_base, extra_roots=extra_roots, policy=policy
        ):
            continue
        rel = _display_label(cand, real_base)
        if rel not in seen:
            seen.add(rel)
            results.append(rel)
        if len(results) >= limit:
            break
    return sorted(results)


def discover_workspace_files(
    cwd: str | Path | None = None, *, limit: int = 5000
) -> list[str]:
    """Return sorted gitignore-filtered workspace files safe to reference via @file."""
    base = Path(cwd) if cwd is not None else Path.cwd()
    real_base = Path(os.path.realpath(base))
    policy, err = _load_read_policy(real_base)
    if err is not None or policy is None:
        return []
    roots = effective_roots(real_base, policy, tool_name="read")
    real_tmp = Path(os.path.realpath("/tmp"))
    extra_roots = tuple(r for r in roots if r != real_base and r != real_tmp)
    candidates = _gather_workspace_candidates(real_base, extra_roots, limit)
    return _collect_unique_labels(candidates, real_base, extra_roots, policy, limit)


def _fuzzy_filter_files(files: list[str], query: str) -> list[str]:
    """Filter workspace files by substring then fuzzy subsequence."""
    q = query.strip().lower()
    if not q:
        return files
    exact = [f for f in files if q in f.lower()]
    if exact:
        return exact
    fuzzy: list[str] = []
    for item in files:
        pos = 0
        lowered = item.lower()
        for ch in lowered:
            if pos < len(q) and ch == q[pos]:
                pos += 1
        if pos == len(q):
            fuzzy.append(item)
    return fuzzy


def format_at_reference(rel_or_abs: str) -> str:
    """Format a selected path as `@path` or `@"path with spaces"`."""
    if any(ch.isspace() for ch in rel_or_abs):
        return f'@"{rel_or_abs}" '
    return f"@{rel_or_abs} "


def pick_file_for_prompt(
    query: str = "", *, cwd: str | Path | None = None
) -> tuple[str | None, str | None]:
    """Open TTY picker over safe workspace files and return prompt-buffer pre-fill."""
    from strands_code_cli.ui.choice import radio_choice

    files = discover_workspace_files(cwd=cwd)
    matches = _fuzzy_filter_files(files, query)
    if not matches:
        safe_q = sanitize_display(query.strip())
        note = (
            f"No workspace files matching {safe_q!r}."
            if safe_q
            else "No workspace files found."
        )
        return (None, note)
    shown = matches[:50]
    options: list[tuple[str, str]] = [(item, sanitize_display(item)) for item in shown]
    title = "Attach workspace file (@file)"
    if len(matches) > len(shown):
        title = f"Attach workspace file (showing {len(shown)} of {len(matches)})"
    try:
        picked = radio_choice(title, options, default=0)
    except RuntimeError:
        return (
            None,
            "Interactive TTY required for /file picker; reference files inline with @<path>.",
        )
    except KeyboardInterrupt:
        return (None, "File picker cancelled.")
    if picked is None:
        return (None, "File picker cancelled.")
    return (format_at_reference(picked), None)


def extract_at_tokens(text: str) -> list[str]:
    """Extract raw `@path` / `@"path with spaces"` tokens from user-typed text."""
    tokens: list[str] = []
    for match in _AT_TOKEN_RE.finditer(text):
        quoted, bare = match.group(1), match.group(2)
        tok = quoted if quoted is not None else bare
        if tok:
            tokens.append(tok)
    return tokens


def sanitize_document_name(path: Path) -> str:
    """Sanitize filename to Bedrock/provider-safe `[A-Za-z0-9 -()[]]` label."""
    cleaned = _DOC_NAME_UNSAFE_RE.sub(" ", path.stem)
    collapsed = " ".join(cleaned.split()).strip()
    if not collapsed:
        return "document"
    return collapsed[:64]


def _walk_root_pairs(
    real_base: Path, roots: tuple[Path, ...], raw_cwd: Path | None
) -> list[tuple[Path, Path]]:
    """Return ``(match_root, start_root)`` pairs for raw/canonical root matching."""
    pairs: list[tuple[Path, Path]] = []
    if raw_cwd is not None:
        pairs.append((raw_cwd, real_base))
    pairs.append((Path("/tmp"), Path(os.path.realpath("/tmp"))))
    for root in roots:
        pairs.append((root, root))
        pairs.append((Path(os.path.normpath(str(root))), root))
    return pairs


def _initial_symlink_walk_cursor(
    expanded: Path,
    real_base: Path,
    roots: tuple[Path, ...],
    *,
    raw_cwd: Path | None = None,
) -> tuple[Path, tuple[str, ...]]:
    if not expanded.is_absolute():
        return real_base, expanded.parts
    for match_root, start_root in _walk_root_pairs(real_base, roots, raw_cwd):
        if expanded == match_root or match_root in expanded.parents:
            return start_root, expanded.parts[len(match_root.parts) :]
    return Path(expanded.anchor), expanded.parts[1:]


def _refuse_token_symlinks(
    expanded: Path,
    real_base: Path,
    roots: tuple[Path, ...],
    *,
    raw_cwd: Path | None = None,
) -> None:
    """Walk un-collapsed segments of ``expanded`` and reject symlinks before confine."""
    cur, parts = _initial_symlink_walk_cursor(
        expanded, real_base, roots, raw_cwd=raw_cwd
    )
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            cur = cur.parent
            continue
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink in @file attachment: {cur}")


def _token_looks_explicit_path_or_secret(raw_token: str, real_base: Path) -> bool:
    """True if token attempts path traversal, home/abs path, or secret names."""
    if raw_token.startswith(("~", "/", "./", "../")) or ".." in Path(raw_token).parts:
        return True
    if "/" in raw_token or os.sep in raw_token:
        return True
    return _is_sensitive_read_path(raw_token, real_base)


def _trim_sentence_punct(raw_token: str, real_base: Path) -> str:
    """Trim trailing sentence punctuation only if literal doesn't exist and trimmed does."""
    if (
        "\x00" in raw_token
        or raw_token.startswith("~")
        or (real_base / raw_token).exists()
    ):
        return raw_token
    trimmed = raw_token.rstrip(_TRAILING_PUNCT)
    if trimmed and trimmed != raw_token and (real_base / trimmed).exists():
        return trimmed
    return raw_token


def _resolve_attachment_target(
    raw_token: str,
    *,
    real_base: Path,
    roots: tuple[Path, ...],
    extra_roots: tuple[Path, ...],
    policy: PolicyConfig,
    raw_cwd: Path | None = None,
) -> tuple[Path | None, str | None]:
    """Resolve one `@token` to `(target_path, None)` or `(None, error)`."""
    if "\x00" in raw_token:
        return (None, "Refused @file attachment: invalid NUL byte in path.")
    token = _trim_sentence_punct(raw_token, real_base)
    expanded = Path(os.path.expanduser(token))
    un_symlinked_cand = expanded if expanded.is_absolute() else (real_base / expanded)
    exists_or_symlink = os.path.lexists(un_symlinked_cand)
    explicit_path = _token_looks_explicit_path_or_secret(token, real_base)
    if not exists_or_symlink and not explicit_path:
        return (None, None)

    try:
        _refuse_token_symlinks(expanded, real_base, roots, raw_cwd=raw_cwd)
        target = confine(
            resolve(expanded, real_base), real_base, extra_roots=extra_roots
        )
        refuse_symlink_under_roots(target, roots, "attachment")
    except ValueError as exc:
        return (None, str(exc))

    if _is_sensitive_read_path(token, real_base) or _is_sensitive_read_path(
        str(target), real_base
    ):
        return (None, f"Refused @file attachment: sensitive path {token!r}")

    verdict = decide("read", {"path": str(target)}, policy, cwd=real_base)
    if not isinstance(verdict, Allow):
        return (None, verdict.reason)

    if not target.exists():
        return (None, None)
    return (target, None)


def _read_bounded_bytes(
    target: Path, label: str, max_bytes: int
) -> tuple[bytes | None, str | None]:
    """Read regular file bytes safely via O_NOFOLLOW | O_NONBLOCK with byte cap."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(target, flags)
    except OSError as exc:
        return (None, f"Could not read @{label}: {exc}")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return (None, f"Refused @{label}: not a regular file")
        if st.st_size > max_bytes:
            return (None, f"Refused @{label}: exceeds {max_bytes} byte limit")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return (None, f"Refused @{label}: exceeds {max_bytes} byte limit")
            chunks.append(chunk)
        return (b"".join(chunks), None)
    except OSError as exc:
        return (None, f"Could not read @{label}: {exc}")
    finally:
        os.close(fd)


def _classify_attachment(
    target: Path,
    raw_bytes: bytes,
    label: str,
) -> tuple[str | None, dict[str, Any] | None, str | None]:
    """Return `(inline_text_block, binary_block, error)` for one attachment."""
    suffix = target.suffix.lower()
    if suffix in IMAGE_EXT_FORMATS:
        return (
            None,
            {
                "image": {
                    "format": IMAGE_EXT_FORMATS[suffix],
                    "source": {"bytes": raw_bytes},
                }
            },
            None,
        )
    if suffix in BINARY_DOC_EXT_FORMATS:
        return (
            None,
            {
                "document": {
                    "format": BINARY_DOC_EXT_FORMATS[suffix],
                    "name": sanitize_document_name(target),
                    "source": {"bytes": raw_bytes},
                }
            },
            None,
        )
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return (
            None,
            None,
            f"Unsupported binary file @{label}; supported binary attachments are images ({', '.join(sorted(IMAGE_EXT_FORMATS))}) and docs ({', '.join(sorted(BINARY_DOC_EXT_FORMATS))}).",
        )
    safe_path = sanitize_display(label).replace('"', "'")
    safe_body = _ATTACHED_CLOSE_RE.sub(r"<\/attached_file", text)
    return (
        f'<attached_file path="{safe_path}">\n{safe_body}\n</attached_file>',
        None,
        None,
    )


def _display_label(target: Path, real_base: Path) -> str:
    try:
        return target.relative_to(real_base).as_posix()
    except ValueError:
        return target.as_posix()


def _read_and_classify_target(
    target: Path,
    real_base: Path,
    total_bytes: int,
) -> tuple[int, str | None, dict[str, Any] | None, str | None, str | None]:
    label = _display_label(target, real_base)
    raw_bytes, read_err = _read_bounded_bytes(target, label, ATTACHMENT_MAX_FILE_BYTES)
    if read_err is not None or raw_bytes is None:
        return total_bytes, None, None, label, read_err or f"Could not read @{label}"
    new_total = total_bytes + len(raw_bytes)
    if new_total > ATTACHMENT_MAX_TOTAL_BYTES:
        return (
            new_total,
            None,
            None,
            label,
            f"Total @file attachment size exceeds {ATTACHMENT_MAX_TOTAL_BYTES} byte limit.",
        )
    inline, binary, cls_err = _classify_attachment(target, raw_bytes, label)
    return new_total, inline, binary, label, cls_err


def _append_attachment(
    target: Path,
    real_base: Path,
    total_bytes: int,
    text_blocks: list[str],
    binary_blocks: list[dict[str, Any]],
    binary_names: list[str],
) -> tuple[int, str | None]:
    """Read and append one validated attachment target to the prompt buckets."""
    new_total, inline, binary, label, item_err = _read_and_classify_target(
        target, real_base, total_bytes
    )
    if item_err is not None:
        return new_total, item_err
    if inline is not None:
        text_blocks.append(inline)
    elif binary is not None:
        binary_blocks.append(binary)
        binary_names.append(label)
    return new_total, None


def _collect_attachments(
    tokens: list[str],
    real_base: Path,
    policy: PolicyConfig,
    *,
    raw_cwd: Path | None = None,
) -> tuple[list[str], list[dict[str, Any]], list[str], str | None]:
    """Resolve, validate, read, and classify all attachment tokens for one turn."""
    roots = tuple(effective_roots(real_base, policy, tool_name="read"))
    extra_roots = tuple(r for r in roots if r != real_base)
    seen_targets: set[Path] = set()
    text_blocks: list[str] = []
    binary_blocks: list[dict[str, Any]] = []
    binary_names: list[str] = []
    total_bytes = 0

    for tok in tokens:
        target, err = _resolve_attachment_target(
            tok,
            real_base=real_base,
            roots=roots,
            extra_roots=extra_roots,
            policy=policy,
            raw_cwd=raw_cwd,
        )
        if err is not None:
            return ([], [], [], err)
        if target is None or target in seen_targets:
            continue
        seen_targets.add(target)
        if len(seen_targets) > ATTACHMENT_MAX_COUNT:
            msg = (
                f"Too many @file attachments (maximum {ATTACHMENT_MAX_COUNT} per turn)."
            )
            return ([], [], [], msg)
        total_bytes, item_err = _append_attachment(
            target, real_base, total_bytes, text_blocks, binary_blocks, binary_names
        )
        if item_err is not None:
            return ([], [], [], item_err)
    return (text_blocks, binary_blocks, binary_names, None)


def _format_attached_prompt(
    agent_text: str,
    text_blocks: list[str],
    binary_blocks: list[dict[str, Any]],
) -> str | list[dict[str, Any]]:
    combined_text = (
        f"{agent_text}\n\n" + "\n\n".join(text_blocks) if text_blocks else agent_text
    )
    if not binary_blocks:
        return combined_text
    return validate_content_blocks([{"text": combined_text}, *binary_blocks])


def _media_rejection_message(current_model: str, binary_names: list[str]) -> str:
    """Format an actionable refusal when the active model cannot accept binaries."""
    model_label = sanitize_display(current_model)
    files_label = ", ".join(sanitize_display(name) for name in binary_names)
    return (
        f"Model '{model_label}' does not support binary image/document attachments "
        f"({files_label}). Switch models with /model or remove the binary attachment."
    )


def _unsupported_binary_names(
    current_model: str,
    binary_blocks: list[dict[str, Any]],
    binary_names: list[str],
) -> list[str]:
    """Return binary attachment names unsupported by the target model."""
    if not binary_blocks:
        return []
    img_ok = supports_images(current_model)
    doc_ok = supports_documents(current_model)
    return [
        name
        for block, name in zip(binary_blocks, binary_names)
        if ("image" in block and not img_ok) or ("document" in block and not doc_ok)
    ]


def prepare_turn_prompt(
    raw_ask: str,
    agent_text: str,
    *,
    current_model: str,
    cwd: str | Path | None = None,
    scan_attachments: bool = True,
) -> tuple[str | list[dict[str, Any]] | None, str | None]:
    """Resolve real `@file` tokens in ``raw_ask`` after routing; return `(prompt, abort_msg)`."""
    tokens = extract_at_tokens(raw_ask) if scan_attachments else []
    if not tokens:
        return (agent_text, None)

    raw_cwd = Path(cwd or Path.cwd())
    real_base = Path(os.path.realpath(raw_cwd))
    policy, pol_err = _load_read_policy(real_base)
    if pol_err is not None or policy is None:
        return (None, pol_err or "Refused by policy")

    text_blocks, binary_blocks, binary_names, col_err = _collect_attachments(
        tokens, real_base, policy, raw_cwd=raw_cwd
    )
    if col_err is not None:
        return (None, col_err)
    rejected = _unsupported_binary_names(current_model, binary_blocks, binary_names)
    if rejected:
        return (None, _media_rejection_message(current_model, rejected))
    return (_format_attached_prompt(agent_text, text_blocks, binary_blocks), None)


def _stat_regular_within_bounds(
    target: Path, total_bytes: int
) -> tuple[int, int] | None:
    """Return `(file_size, new_total)` for regular files within attachment byte caps."""
    try:
        st = os.lstat(target)
    except OSError:
        return None
    if (
        not stat.S_ISREG(st.st_mode)
        or st.st_size < 0
        or st.st_size > ATTACHMENT_MAX_FILE_BYTES
    ):
        return None
    new_total = total_bytes + st.st_size
    if new_total > ATTACHMENT_MAX_TOTAL_BYTES:
        return None
    return (st.st_size, new_total)


def _classify_inspected_target(
    target: Path, total_bytes: int
) -> tuple[bool, bool, int, int] | None:
    """Classify one resolved attachment via stat + suffix without opening file bytes."""
    bounded = _stat_regular_within_bounds(target, total_bytes)
    if bounded is None:
        return None
    file_size, new_total = bounded
    suffix = target.suffix.lower()
    if suffix in IMAGE_EXT_FORMATS:
        return (True, False, new_total, 0)
    if suffix in BINARY_DOC_EXT_FORMATS:
        return (False, True, new_total, 0)
    return (False, False, new_total, file_size // 4)


def _collect_inspected_signals(
    tokens: list[str],
    real_base: Path,
    policy: PolicyConfig,
    raw_cwd: Path,
) -> TurnAttachmentSignals:
    """Accumulate attachment modality and size signals across resolved tokens."""
    roots = tuple(effective_roots(real_base, policy, tool_name="read"))
    extra_roots = tuple(r for r in roots if r != real_base)
    seen: set[Path] = set()
    has_images = False
    has_documents = False
    total_bytes = 0
    text_tokens = 0
    for tok in tokens:
        if len(seen) >= ATTACHMENT_MAX_COUNT:
            break
        target, err = _resolve_attachment_target(
            tok,
            real_base=real_base,
            roots=roots,
            extra_roots=extra_roots,
            policy=policy,
            raw_cwd=raw_cwd,
        )
        if err is not None or target is None or target in seen:
            continue
        classified = _classify_inspected_target(target, total_bytes)
        if classified is None:
            continue
        seen.add(target)
        is_img, is_doc, total_bytes, tok_est = classified
        has_images |= is_img
        has_documents |= is_doc
        text_tokens += tok_est
    return TurnAttachmentSignals(
        has_images=has_images,
        has_documents=has_documents,
        estimated_text_tokens=text_tokens,
    )


def inspect_turn_attachments(
    raw_ask: str,
    *,
    cwd: str | Path | None = None,
    scan_attachments: bool = True,
) -> TurnAttachmentSignals:
    """Inspect `@file` tokens pre-routing via stat and policy checks with zero file reads."""
    tokens = extract_at_tokens(raw_ask) if scan_attachments else []
    if not tokens:
        return TurnAttachmentSignals()

    raw_cwd = Path(cwd or Path.cwd())
    real_base = Path(os.path.realpath(raw_cwd))
    policy, pol_err = _load_read_policy(real_base)
    if pol_err is not None or policy is None:
        return TurnAttachmentSignals()

    return _collect_inspected_signals(tokens, real_base, policy, raw_cwd)
