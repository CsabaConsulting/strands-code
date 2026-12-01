"""``/memory`` & ``/init`` command handlers and section persistence helpers."""

from __future__ import annotations

from pathlib import Path

from strands_code_cli.memory.memory_file import (
    AGENT_MEMORY,
    MEMORY_FRONTMATTER_DEFAULTS,
    UPDATED_MARKER_RE,
    apply_init_proposal,
    diff_sections,
    dump_memory_file,
    fresh_marker,
    load_memory,
    parse_memory_file,
    scan_repo,
    section_span,
)
from strands_code_cli.memory.memory_modes import (
    MEMORY_EMPTY_QUEUE,
    MEMORY_MODE_USAGE,
    CurateQueue,
    InitState,
    MemoryModeState,
    Proposal,
    ReviseState,
    format_init_prompt,
    format_revise_prompt,
)
from strands_code_cli.ui.console import sanitize_display

_MEMORY_USAGE = "Usage: /memory [mode [curate|silent]|list|approve <id>|deny <id>|approve-all|deny-all|revise <section> <instruction>]"
_INIT_USAGE = "Usage: /init [deeper]"
_MEMORY_MODE_USAGE = MEMORY_MODE_USAGE


def _memory_mode_holder(memory_mode: MemoryModeState | None) -> MemoryModeState:
    """Loop-owned holder when present, else a throwaway curate default."""
    return memory_mode if memory_mode is not None else MemoryModeState()


def _first_body_line(body: str) -> str:
    """First non-empty body line for queue listings (``(empty)`` when blank)."""
    for line in body.splitlines():
        if line.strip():
            return line.strip()
    return "(empty)"


def apply_memory_proposal(proposal: Proposal) -> None:
    """Append one approved proposal to .agent/MEMORY.md (atomic dump path)."""
    if AGENT_MEMORY.exists():
        frontmatter, body = parse_memory_file(AGENT_MEMORY)
    else:
        frontmatter, body = dict(MEMORY_FRONTMATTER_DEFAULTS), ""
    heading = f"## {proposal.section}"
    block = proposal.body if proposal.body.endswith("\n") else proposal.body + "\n"
    lines = body.splitlines(keepends=True)
    head_idx, end = section_span(lines, proposal.section)
    marker = fresh_marker() + "\n"
    if head_idx is None:
        if lines and lines[-1].strip():
            lines.append("\n")
        lines.append(f"{marker}{heading}\n{block}")
    else:
        insert = [block]
        if end > head_idx + 1 and lines[end - 1].strip():
            insert.insert(0, "\n")
        lines[end:end] = insert
        if head_idx > 0 and UPDATED_MARKER_RE.search(lines[head_idx - 1]):
            lines[head_idx - 1] = marker
        else:
            lines.insert(head_idx, marker)
    dump_memory_file(AGENT_MEMORY, frontmatter, "".join(lines))


def read_memory_section(section: str) -> str | None:
    """Current text of one .agent/MEMORY.md section (None when missing)."""
    if not AGENT_MEMORY.exists():
        return None
    _frontmatter, body = parse_memory_file(AGENT_MEMORY)
    lines = body.splitlines(keepends=True)
    head_idx, end = section_span(lines, section)
    if head_idx is None:
        return None
    text = "".join(lines[head_idx + 1 : end])
    if not text.strip():
        return ""
    return text.rstrip("\n") + "\n"


def apply_memory_section(section: str, new_text: str) -> None:
    """Replace one .agent/MEMORY.md section verbatim (atomic dump path)."""
    if AGENT_MEMORY.exists():
        frontmatter, body = parse_memory_file(AGENT_MEMORY)
    else:
        frontmatter, body = dict(MEMORY_FRONTMATTER_DEFAULTS), ""
    lines = body.splitlines(keepends=True)
    head_idx, end = section_span(lines, section)
    block = new_text if new_text.endswith("\n") else new_text + "\n"
    marker = fresh_marker() + "\n"
    if head_idx is None:
        if lines and lines[-1].strip():
            lines.append("\n")
        lines.append(f"{marker}## {section}\n{block}")
    else:
        lines[head_idx + 1 : end] = [block]
        if head_idx > 0 and UPDATED_MARKER_RE.search(lines[head_idx - 1]):
            lines[head_idx - 1] = marker
        else:
            lines.insert(head_idx, marker)
    dump_memory_file(AGENT_MEMORY, frontmatter, "".join(lines))


def apply_approved_proposal(proposal: Proposal) -> None:
    """Route one approved proposal to its writer (init vs curate)."""
    if proposal.source in ("init-shallow", "init-deep"):
        apply_init_proposal(proposal, load_memory())
    else:
        apply_memory_proposal(proposal)


def _memory_list(queue: CurateQueue) -> str:
    """Render the pending curate queue, one line per proposal."""
    pending = queue.list_pending()
    if not pending:
        return MEMORY_EMPTY_QUEUE
    return "\n".join(
        f"{p.id} [{p.source}] {p.section} — {_first_body_line(p.body)}" for p in pending
    )


def _memory_mode_verb(
    arg: str,
    memory_mode: MemoryModeState | None,
) -> str:
    """Handle /memory mode: announce, session-sticky switch, or usage."""
    holder = _memory_mode_holder(memory_mode)
    pick = arg.strip().lower()
    if not pick:
        return holder.announce()
    if pick in ("curate", "silent"):
        return holder.set(pick)
    return _MEMORY_MODE_USAGE


def _memory_approve_all(queue: CurateQueue) -> str:
    """Approve every pending proposal; first write failure stops the batch."""
    pending = queue.list_pending()
    if not pending:
        return MEMORY_EMPTY_QUEUE
    for proposal in pending:
        try:
            queue.approve(proposal.id, apply_approved_proposal)
        except (OSError, ValueError) as exc:
            return f"Memory write failed — proposal {proposal.id} kept pending: {exc}"
    return f"Approved {len(pending)} proposal{'s' if len(pending) != 1 else ''}."


def _memory_deny_all(queue: CurateQueue) -> str:
    """Deny every pending proposal (never re-asked this session)."""
    pending = queue.list_pending()
    if not pending:
        return MEMORY_EMPTY_QUEUE
    for proposal in pending:
        queue.deny(proposal.id)
    return f"Denied {len(pending)} proposal{'s' if len(pending) != 1 else ''} — will not re-ask this session."


def _memory_approve_one(queue: CurateQueue, arg: str) -> str:
    target = arg.strip()
    if not target:
        return _MEMORY_USAGE
    try:
        return queue.approve(target, apply_approved_proposal)
    except (OSError, ValueError) as exc:
        return f"Memory write failed — proposal {target} kept pending: {exc}"


def _memory_deny_one(queue: CurateQueue, arg: str) -> str:
    target = arg.strip()
    return queue.deny(target) if target else _MEMORY_USAGE


def _memory_message(
    rest: str,
    memory_mode: MemoryModeState | None,
    curate: CurateQueue | None = None,
) -> str:
    """Handle /memory: mode, list, approve, deny, batch verbs — replies only."""
    queue = curate if curate is not None else CurateQueue()
    verb, _, arg = rest.partition(" ")
    verb = verb.strip().lower()
    if verb in ("", "list"):
        return _memory_list(queue)
    handlers = {
        "mode": lambda: _memory_mode_verb(arg, memory_mode),
        "approve": lambda: _memory_approve_one(queue, arg),
        "deny": lambda: _memory_deny_one(queue, arg),
        "approve-all": lambda: _memory_approve_all(queue),
        "deny-all": lambda: _memory_deny_all(queue),
    }
    handler = handlers.get(verb)
    return handler() if handler is not None else _MEMORY_USAGE


def _revise_action(rest: str, revise: ReviseState | None) -> tuple:
    """Handle /memory revise: arm a revise round and start its agent turn."""
    _verb, _, arg = rest.partition(" ")
    section, _, instruction = arg.strip().partition(" ")
    section, instruction = section.strip(), instruction.strip()
    if not section or not instruction:
        return ("reply", _MEMORY_USAGE)
    try:
        current = read_memory_section(section)
    except ValueError as exc:
        return ("reply", sanitize_display(exc))
    if current is None:
        return ("reply", f"Unknown memory section {section!r}.")
    holder = revise if revise is not None else ReviseState()
    holder.arm(section, current, instruction)
    return ("agent", format_revise_prompt(section, current, instruction))


def _init_action(rest: str, root: str | Path, init: InitState | None) -> tuple:
    """Handle /init: scan the repo and draft stale sections through curate."""
    word = rest.strip().lower()
    if word and word != "deeper":
        return ("reply", _INIT_USAGE)
    depth = "deep" if word == "deeper" else "shallow"
    base = Path(root)
    try:
        report = scan_repo(base, depth)
        snapshot = load_memory(base / "STRANDS.md", base / ".agent" / "MEMORY.md")
    except ValueError as exc:
        return ("reply", sanitize_display(exc))
    stale = diff_sections(snapshot)
    if not stale:
        return ("reply", "Memory is fresh — no sections to draft.")
    holder = init if init is not None else InitState()
    holder.arm(depth, report, stale)
    return ("agent", format_init_prompt(report, stale))
