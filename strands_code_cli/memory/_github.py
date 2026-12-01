"""Pure-HTTPS GitHub spec parsing, commit resolution, and bounded tarball download."""

from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from strands_code_cli.platform_io import has_unsafe_chars, reject_json_constant

MAX_TARBALL_BYTES = 25 * 1024 * 1024
MAX_API_JSON_BYTES = 2 * 1024 * 1024
HTTP_TIMEOUT_SECONDS = 20.0

_ALLOWED_TARBALL_HOSTS = frozenset(
    {"codeload.github.com", "objects.githubusercontent.com"}
)
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_ALIAS_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_SKILL_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_GITHUB_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_RESERVED_NAMESPACES = frozenset({"local", "all"})


def read_github_token() -> str | None:
    """Read optional GitHub API token from environment without persistence or logging."""
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        raw = os.environ.get(var)
        if not isinstance(raw, str):
            continue
        stripped = raw.strip()
        if not stripped or has_unsafe_chars(stripped):
            continue
        return stripped
    return None


def valid_namespace(name: str) -> bool:
    """Return True when name is a legal non-reserved marketplace namespace slug."""
    if not isinstance(name, str) or name in _RESERVED_NAMESPACES:
        return False
    return bool(_ALIAS_RE.match(name))


def validate_namespace(name: str) -> str:
    """Validate and return a marketplace alias/namespace or raise ValueError."""
    if not valid_namespace(name):
        raise ValueError(
            f"Invalid marketplace namespace {name!r}: expected 1-64 lowercase "
            "alphanumeric/hyphen chars, not 'local' or 'all'."
        )
    return name


def valid_skill_name(name: str) -> bool:
    """Return True when name satisfies the strict AgentSkills slug grammar."""
    return (
        isinstance(name, str) and "--" not in name and bool(_SKILL_SLUG_RE.match(name))
    )


def validate_skill_name(name: str) -> str:
    """Validate and return a strict skill directory/slug name or raise ValueError."""
    if not valid_skill_name(name):
        raise ValueError(
            f"Invalid skill name {name!r}: expected 1-64 lowercase alphanumeric/single-hyphen chars."
        )
    return name


def github_repo_slug(owner: str, repo: str) -> str:
    """Derive a flat, single-segment filesystem namespace ``owner--repo`` (D-02)."""
    o = re.sub(r"[^a-z0-9]+", "-", owner.lower()).strip("-") or "org"
    r = re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-") or "repo"
    combined = f"{o}--{r}"
    if len(combined) > 64:
        combined = combined[:64].rstrip("-")
    if not valid_namespace(combined):
        raise ValueError(f"Cannot derive safe namespace slug from {owner!r}/{repo!r}")
    return combined


def _validate_github_segment(segment: str, kind: str) -> str:
    if (
        not segment
        or segment in (".", "..")
        or ".." in segment
        or not _GITHUB_SEGMENT_RE.match(segment)
    ):
        raise ValueError(f"Invalid GitHub {kind}: {segment!r}")
    return segment


def _has_invalid_git_ref_chars(ref: str) -> bool:
    return (
        has_unsafe_chars(ref)
        or ".." in ref
        or any(ch in ref for ch in ("\\", "?", "#", "@{"))
        or ref.startswith("/")
        or ref.endswith("/")
        or "//" in ref
    )


def _validate_git_ref(ref: str | None) -> str | None:
    if ref is None:
        return None
    if not ref or _has_invalid_git_ref_chars(ref):
        raise ValueError(f"Invalid git ref: {ref!r}")
    return ref


def _parse_owner_repo(repo_spec: str) -> tuple[str, str]:
    parts = repo_spec.split("/")
    if len(parts) != 2:
        raise ValueError(f"Expected owner/repo[@ref], got: {repo_spec!r}")
    owner = _validate_github_segment(parts[0], "owner")
    repo = _validate_github_segment(parts[1].removesuffix(".git"), "repo")
    return owner, repo


def _clean_repo_and_ref(rel: str) -> tuple[str, str, str | None]:
    repo_spec, has_at, ref_part = rel.partition("@")
    ref = _validate_git_ref(ref_part) if has_at else None
    cleaned_repo = repo_spec if has_at else repo_spec.rstrip("/")
    owner, repo = _parse_owner_repo(cleaned_repo)
    return owner, repo, ref


def _extract_https_github_rel(spec: str) -> str:
    parsed = urlsplit(spec)
    if (
        parsed.scheme.lower() != "https"
        or (parsed.hostname or "").lower() != "github.com"
    ):
        raise ValueError(f"Only https://github.com URLs are allowed: {spec!r}")
    if (
        parsed.port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(f"Unsupported URL fields in GitHub spec: {spec!r}")
    return parsed.path.lstrip("/") if "@" in parsed.path else parsed.path.strip("/")


def parse_github_spec(spec: str) -> tuple[str, str, str | None]:
    """Parse ``owner/repo[@ref]`` or ``https://github.com/owner/repo[.git][@ref]``."""
    if not isinstance(spec, str) or not spec or spec != spec.strip():
        raise ValueError(f"Invalid GitHub spec: {spec!r}")
    if has_unsafe_chars(spec) or "\\" in spec:
        raise ValueError(f"Invalid GitHub spec: {spec!r}")

    rel = _extract_https_github_rel(spec) if "://" in spec else spec.lstrip("/")
    return _clean_repo_and_ref(rel)


def canonical_github_repo_url(owner: str, repo: str) -> str:
    return f"https://github.com/{owner}/{repo}"


def make_marketplace_client(timeout: float = HTTP_TIMEOUT_SECONDS) -> httpx.Client:
    """Create the single HTTPS httpx seam with redirects explicitly disabled."""
    return httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False)


def _api_headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "strands-code",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_get_json(client: httpx.Client, url: str) -> dict[str, Any]:
    try:
        with client.stream(
            "GET", url, headers=_api_headers(read_github_token())
        ) as resp:
            if 300 <= resp.status_code < 400:
                raise ValueError(f"Unexpected GitHub API redirect ({resp.status_code})")
            if resp.status_code >= 400:
                raise ValueError(
                    f"GitHub API request failed ({resp.status_code}) for {url}"
                )
            raw_bytes = _read_bounded_response(resp, MAX_API_JSON_BYTES)
    except httpx.HTTPError:
        raise ValueError("GitHub network error (offline or unreachable)") from None
    data = json.loads(raw_bytes.decode("utf-8"), parse_constant=reject_json_constant)
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected JSON payload from GitHub API: {url}")
    return data


def resolve_github_commit(
    owner: str,
    repo: str,
    ref: str | None = None,
    *,
    client: httpx.Client | None = None,
) -> tuple[str, str]:
    """Resolve ref (or repo default branch) to immutable 40-char lowercase hex SHA."""
    _validate_github_segment(owner, "owner")
    _validate_github_segment(repo, "repo")
    own_client = client is None
    active = client if client is not None else make_marketplace_client()
    try:
        resolved_ref = _validate_git_ref(ref)
        if resolved_ref is None:
            repo_meta = _github_get_json(
                active, f"https://api.github.com/repos/{owner}/{repo}"
            )
            default_branch = repo_meta.get("default_branch")
            if not isinstance(default_branch, str) or not default_branch:
                raise ValueError(f"Missing default_branch for {owner}/{repo}")
            resolved_ref = _validate_git_ref(default_branch)
        assert resolved_ref is not None
        encoded_ref = quote(resolved_ref, safe="/._-")
        commit_meta = _github_get_json(
            active,
            f"https://api.github.com/repos/{owner}/{repo}/commits/{encoded_ref}",
        )
        sha = commit_meta.get("sha")
        if not isinstance(sha, str) or not _SHA_RE.match(sha):
            raise ValueError(
                f"Invalid commit SHA resolved for {owner}/{repo}@{resolved_ref}"
            )
        return sha, resolved_ref
    finally:
        if own_client:
            active.close()


def _validate_tarball_redirect_url(location: str) -> str:
    if not location or has_unsafe_chars(location):
        raise ValueError("Invalid redirect Location header")
    parsed = urlsplit(location)
    host = (parsed.hostname or "").lower()
    invalid = (
        parsed.scheme.lower() != "https"
        or parsed.port is not None
        or host not in _ALLOWED_TARBALL_HOSTS
        or parsed.username is not None
        or parsed.password is not None
    )
    if invalid:
        raise ValueError(f"Disallowed tarball redirect host: {host or location!r}")
    return location


def _read_bounded_response(resp: httpx.Response, max_bytes: int) -> bytes:
    if resp.status_code >= 400:
        raise ValueError(f"Tarball download failed ({resp.status_code})")
    raw_len = resp.headers.get("content-length")
    if raw_len and raw_len.isdigit() and int(raw_len) > max_bytes:
        raise ValueError(f"Tarball exceeds size limit ({max_bytes} bytes)")
    buf = bytearray()
    for chunk in resp.iter_bytes():
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ValueError(f"Tarball exceeds size limit ({max_bytes} bytes)")
    return bytes(buf)


def download_github_tarball(
    owner: str,
    repo: str,
    commit_sha: str,
    *,
    client: httpx.Client | None = None,
    max_bytes: int = MAX_TARBALL_BYTES,
) -> bytes:
    """Download pinned tarball with single-hop redirect guard & no auth forwarding."""
    _validate_github_segment(owner, "owner")
    _validate_github_segment(repo, "repo")
    if not _SHA_RE.match(commit_sha):
        raise ValueError(f"Invalid commit SHA: {commit_sha!r}")
    url = f"https://api.github.com/repos/{owner}/{repo}/tarball/{commit_sha}"
    own_client = client is None
    active = client if client is not None else make_marketplace_client()
    try:
        with active.stream(
            "GET", url, headers=_api_headers(read_github_token())
        ) as resp:
            if 300 <= resp.status_code < 400:
                redirect_url = _validate_tarball_redirect_url(
                    resp.headers.get("location", "")
                )
            else:
                return _read_bounded_response(resp, max_bytes)
        with active.stream(
            "GET", redirect_url, headers={"User-Agent": "strands-code"}
        ) as r2:
            if 300 <= r2.status_code < 400:
                raise ValueError("Nested redirects are rejected on tarball download")
            return _read_bounded_response(r2, max_bytes)
    except httpx.HTTPError:
        raise ValueError("GitHub network error (offline or unreachable)") from None
    finally:
        if own_client:
            active.close()
