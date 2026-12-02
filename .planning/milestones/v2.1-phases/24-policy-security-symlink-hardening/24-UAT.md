---
status: complete
phase: 24-policy-security-symlink-hardening
source:
  - 24-01-SUMMARY.md
  - 24-02-SUMMARY.md
started: 2026-11-29T22:55:00-08:00
updated: 2026-11-29T23:03:00-08:00
head: f0f5483
---

## Current Test

[testing complete]

## Tests

### 1. SEC-01 — Exact-File Allow Rule Scope Isolation & Attachment Parity
expected: Adding an exact-file allow rule (`read("~/notes.txt")` or `write("/opt/granted/notes.md")`) admits only that target file; reading sibling/subdirectory files (`~/.kube/config`, `~/other.txt`) prompts, writing siblings denies, and `@file` / `/file` attachments under a `*.md` allow rule reject non-matching siblings (`secret.txt`).
result: pass
evidence: Passed live & automated checks on HEAD f0f5483 (tests/policy/test_policy.py, test_tool_surface.py, test_diff_gate.py, tests/ui/test_attachments.py). Adversarial pre-check caught & closed Prompt pass-through in attachments.py (_resolve_attachment_target, _is_candidate_safe); re-verified with /tmp masking disabled that @outside/notes.md allows while @outside/secret.txt refuses ("outside the allowed roots"), read("~/notes.txt") prompts on ~/.kube/config, and exact-file write confines decide/confine/diff_gate.

### 2. SEC-02 — Strict `git fetch` Read-Only Flag & Positional Allowlist
expected: `is_fetch_get` / `decide("shell", ...)` auto-allows safe read-only fetches (`git fetch origin`, `git fetch --dry-run -q origin main`) while requiring confirmation (`Prompt`) for abbreviated flags (`--upload=`, `--for`), mutating/bundled flags (`-p`, `-P`, `-af`, `-pf`, `-fu`), URL/local transports (`attacker@evil.com:repo.git`, `https://...`, `file:///...`, `/etc/repo`), and `:`/`+` refspecs (`main:refs/heads/pwn`, `+main:main`).
result: pass
evidence: Passed live & automated checks on HEAD f0f5483 (tests/policy/test_policy.py). Adversarial pre-check caught & closed SCP/colon-refspec/local-path positionals in _is_safe_git_fetch_positional(); re-verified on f0f5483 that --upload=id, -qv, -p, -P, -af, -pf, -fu, --depth=+1, attacker@evil.com:repo.git, host:path/repo.git, /etc/repo, and main:refs/heads/pwn all return False (Prompt) while git fetch origin and git fetch --dry-run -q origin main return True (Allow).

### 3. SEC-03 — `env -S` & POSIX Assignment Deny Unwrapping Without Widening `[[allow]]`
expected: Under `[[deny]] tool = "shell", command = "curl"`, both `codeact_shell` and standard `shell` deny `env -S "FOO=1 curl ..."`, glued `env -Scurl ...`, nested `env -S "-i -u PATH FOO=1 nice -n 5 curl ..."`, `sh -c "FOO=1 curl ..."`, and bare `FOO=1 curl ...`, while `[[allow]]` on `curl` still prompts on wrapped or `FOO=1`-prefixed commands.
result: pass
evidence: Passed live & automated checks on HEAD f0f5483 (tests/policy/test_policy.py, tests/policy/test_codeact.py). Adversarial pre-check caught & closed bare POSIX assignment prefix bypass (`FOO=1 curl ...`) in policy/core.py (_unwrap_shell_step + _is_posix_env_assignment); re-verified on f0f5483 that codeact_shell and decide("shell", ...) both return Deny across spaced/glued env -S, -i/-u/-C, nice/timeout, sh -c, and FOO=1 prefixes while [[allow]] returns Prompt.

### 4. SEC-04 — Symlink-Boundary Parity Across `platform_io`, `@file` Attachments, and `scan_repo()`
expected: Direct children of a trusted symlinked workspace root (`sym_root/README.md`) pass `refuse_symlink_under_roots`, `@<sym_ws>/hello.txt`, macOS symlinked `@/tmp/file`, and `scan_repo(sym_repo)`, while leaf symlinks, nested `sub_link`/`dlink/..` traversals, and symlinked `.agent/policy.toml` during `scan_repo()` are blocked/skipped (`load_memory()` continues failing loud).
result: pass
evidence: Passed live & automated checks on HEAD f0f5483 (tests/test_platform_io.py, tests/ui/test_attachments.py, tests/memory/test_memory_curate.py). Adversarial pre-check verified refuse_symlink_under_roots allows sym_ws/README.md while rejecting leaf_link.txt; with /tmp masking disabled, @{sym_ws}/hello.txt attaches while leaf_link.txt, @dlink/../hello.txt, and @{sym_ws}/../outside/secret.txt refuse; mocked macOS symlinked /tmp admits @/tmp/note.txt and refuses bad_link.txt; scan_repo(sym_ws) reads README.md while excluding symlinked .agent/policy.toml; load_memory(sym_ws) raises ValueError.

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0

## Gaps

- Resolved pre-UAT via `f0f5483` (`dispatch/attachments.py:99,410`, `policy/core.py:776-810,947-952`) after Adversarial Pre-Check Loop detected `Prompt` pass-through in `_resolve_attachment_target`/`_is_candidate_safe`, SCP/colon/local path positionals in `_is_safe_git_fetch_positional`, and bare POSIX `FOO=1 cmd` prefixes in `shell_deny_candidates`.
