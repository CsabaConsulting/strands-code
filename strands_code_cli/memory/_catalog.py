"""Marketplace registry, catalog caching, and manifest/tree discovery."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
import platformdirs
import yaml
from strands.vended_plugins.skills import Skill

import strands_code_cli.memory._archive as _archive
from strands_code_cli.memory._archive import (
    _normalize_rel_posix,
    _resolve_confined_no_symlinks,
    _validate_tarball_stream,
)
from strands_code_cli.memory._github import (
    _SHA_RE,
    _validate_git_ref,
    canonical_github_repo_url,
    download_github_tarball,
    github_repo_slug,
    parse_github_spec,
    resolve_github_commit,
    valid_namespace,
    valid_skill_name,
    validate_namespace,
    validate_skill_name,
)
from strands_code_cli.platform_io import (
    APP_CONFIG_DIR_NAME,
    atomic_write_text,
    refuse_symlink,
    reject_json_constant,
)
from strands_code_cli.ui.console import sanitize_display

MARKETPLACES_FILENAME = "marketplaces.yaml"
MAX_CATALOG_SCAN_BYTES = 20 * 1024 * 1024
MAX_CATALOG_SCAN_FILES = 1024

_MANIFEST_CANDIDATES = (
    PurePosixPath(".agent-plugin/marketplace.json"),
    PurePosixPath(".claude-plugin/marketplace.json"),
)


@dataclass
class MarketplaceEntry:
    """Registered marketplace catalog source persisted in marketplaces.yaml."""

    name: str
    source: str
    kind: str  # "github" | "local"
    ref: str | None = None
    added_at: str = ""


@dataclass
class CatalogSkill:
    """One skill advertised by a marketplace catalog or repository."""

    name: str
    description: str
    marketplace: str
    source: str
    repo_url: str
    subdir: str
    ref: str | None = None
    commit_sha: str | None = None


def default_marketplaces_path() -> Path:
    """Return ~/.config/strands-code/marketplaces.yaml path."""
    return (
        Path(platformdirs.user_config_dir(APP_CONFIG_DIR_NAME)) / MARKETPLACES_FILENAME
    )


def default_cache_dir() -> Path:
    """Return ~/.cache/strands-code/marketplaces directory path."""
    return Path(platformdirs.user_cache_dir(APP_CONFIG_DIR_NAME)) / "marketplaces"


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _parse_marketplace_entry(alias: Any, entry: Any) -> MarketplaceEntry | None:
    """Normalize one entry from marketplaces.yaml, returning None when invalid."""
    if not isinstance(entry, dict) or not valid_namespace(str(alias)):
        return None
    kind = str(entry.get("kind", "")).strip()
    source = str(entry.get("source", "")).strip()
    if kind not in ("github", "local") or not source:
        return None
    ref_val = entry.get("ref")
    return MarketplaceEntry(
        name=str(alias),
        source=source,
        kind=kind,
        ref=str(ref_val) if ref_val is not None else None,
        added_at=str(entry.get("added_at", "")),
    )


def load_marketplaces(path: Path | None = None) -> dict[str, MarketplaceEntry]:
    """Load registered marketplaces from YAML; ships empty by default (D-02)."""
    target = path if path is not None else default_marketplaces_path()
    refuse_symlink(target, "marketplaces registry", max_ancestors=1)
    if not target.exists():
        return {}
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed marketplaces registry: {target}") from exc
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"Malformed marketplaces registry: {target}")
    items = raw.get("marketplaces", {})
    if not isinstance(items, dict):
        raise ValueError(f"Malformed 'marketplaces' mapping: {target}")
    out: dict[str, MarketplaceEntry] = {}
    for alias, entry in items.items():
        parsed = _parse_marketplace_entry(alias, entry)
        if parsed is not None:
            out[parsed.name] = parsed
    return out


def save_marketplaces(
    entries: dict[str, MarketplaceEntry], path: Path | None = None
) -> Path:
    """Persist registered marketplaces atomically (0o700 dir / 0o600 file)."""
    target = path if path is not None else default_marketplaces_path()
    serialized = {
        "version": 1,
        "marketplaces": {
            key: {
                "source": val.source,
                "kind": val.kind,
                "ref": val.ref,
                "added_at": val.added_at,
            }
            for key, val in sorted(entries.items())
        },
    }
    return atomic_write_text(
        target,
        yaml.safe_dump(serialized, sort_keys=True),
        dir_mode=0o700,
        mode=0o600,
        refuse_ancestors=1,
        label=str(target),
    )


def _cache_file(name: str, cache_dir: Path | None = None) -> Path:
    validate_namespace(name)
    root = cache_dir if cache_dir is not None else default_cache_dir()
    return root / f"{name}.json"


def _parse_cached_skill(item: Any, fallback_marketplace: str) -> CatalogSkill | None:
    """Deserialize one cached catalog item, returning None when invalid."""
    if not isinstance(item, dict):
        return None
    sname = item.get("name")
    mname = str(item.get("marketplace", fallback_marketplace))
    if (
        not isinstance(sname, str)
        or not valid_skill_name(sname)
        or not valid_namespace(mname)
    ):
        return None
    return CatalogSkill(
        name=sname,
        description=sanitize_display(item.get("description", "")),
        marketplace=mname,
        source=str(item.get("source", "")),
        repo_url=str(item.get("repo_url", "")),
        subdir=str(item.get("subdir", ".")),
        ref=str(item["ref"]) if item.get("ref") else None,
        commit_sha=str(item["commit_sha"]) if item.get("commit_sha") else None,
    )


def load_cached_catalog(name: str, cache_dir: Path | None = None) -> list[CatalogSkill]:
    """Load cached catalog JSON for one marketplace namespace cleanly."""
    path = _cache_file(name, cache_dir)
    refuse_symlink(path, "marketplace cache", max_ancestors=1)
    if not path.exists():
        return []
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"), parse_constant=reject_json_constant
        )
    except (OSError, ValueError):
        return []
    skills_raw = raw.get("skills", []) if isinstance(raw, dict) else []
    if not isinstance(skills_raw, list):
        return []
    out: list[CatalogSkill] = []
    for item in skills_raw:
        parsed = _parse_cached_skill(item, name)
        if parsed is not None:
            out.append(parsed)
    return out


def save_cached_catalog(
    name: str, skills: list[CatalogSkill], cache_dir: Path | None = None
) -> Path:
    """Persist discovered catalog skills to ~/.cache/strands-code/marketplaces/<name>.json."""
    path = _cache_file(name, cache_dir)
    payload = {
        "marketplace": name,
        "updated_at": _utc_now_iso(),
        "skills": [
            {
                "name": s.name,
                "description": s.description,
                "marketplace": s.marketplace,
                "source": s.source,
                "repo_url": s.repo_url,
                "subdir": s.subdir,
                "ref": s.ref,
                "commit_sha": s.commit_sha,
            }
            for s in skills
        ],
    }
    return atomic_write_text(
        path,
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        dir_mode=0o700,
        mode=0o600,
        refuse_ancestors=1,
        label=str(path),
    )


def _join_rel_posix(base: str, child: str) -> str:
    norm_base = "" if base in ("", ".", "./") else str(_normalize_rel_posix(base))
    norm_child = "" if child in ("", ".", "./") else str(_normalize_rel_posix(child))
    joined = (
        PurePosixPath(norm_base) / norm_child
        if norm_child
        else PurePosixPath(norm_base or ".")
    )
    norm = _normalize_rel_posix(str(joined))
    return "." if str(norm) in ("", ".") else str(norm)


def _find_skill_md_in_dir(root: Path) -> Path | None:
    for fname in ("SKILL.md", "skill.md"):
        cand = root / fname
        if not cand.is_symlink() and cand.is_file():
            return cand
    return None


def _skill_meta_from_dir(
    skill_dir: Path,
    *,
    fallback_name: str,
    fallback_desc: str,
    allow_root_name: bool = False,
) -> tuple[str, str]:
    md = _find_skill_md_in_dir(skill_dir)
    if md is None:
        return fallback_name, sanitize_display(fallback_desc)
    try:
        if allow_root_name:
            loaded = Skill.from_content(md.read_text(encoding="utf-8"), strict=True)
        else:
            loaded = Skill.from_file(skill_dir, strict=True)
        return loaded.name, sanitize_display(loaded.description)
    except Exception:
        return fallback_name, sanitize_display(fallback_desc)


def _external_commit_sha(raw: Any) -> str | None:
    """Return 40-char lowercase hex commit SHA if valid, else None."""
    return raw if isinstance(raw, str) and _SHA_RE.match(raw) else None


def _resolve_external_source_dict(
    src_obj: dict[str, Any],
    *,
    fallback_name: str,
    fallback_desc: str,
    marketplace: str,
    default_ref: str | None,
) -> CatalogSkill | None:
    kind = str(src_obj.get("source", "")).strip()
    repo_raw = src_obj.get("repo") or src_obj.get("url")
    if (
        kind not in ("github", "git-subdir")
        or not isinstance(repo_raw, str)
        or not repo_raw
    ):
        return None
    owner, repo, url_ref = parse_github_spec(repo_raw)
    subdir = _join_rel_posix(".", str(src_obj.get("path", ".")).strip() or ".")
    ref = _validate_git_ref(src_obj.get("ref") or url_ref or default_ref)
    sname = validate_skill_name(
        PurePosixPath(subdir).name if subdir != "." else fallback_name
    )
    return CatalogSkill(
        name=sname,
        description=sanitize_display(fallback_desc),
        marketplace=marketplace,
        source=f"{owner}/{repo}",
        repo_url=canonical_github_repo_url(owner, repo),
        subdir=subdir,
        ref=ref,
        commit_sha=_external_commit_sha(src_obj.get("sha")),
    )


def _expand_plugin_subpath(
    root: Path,
    rel_subdir: str,
    *,
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None,
    commit_sha: str | None,
    fallback_desc: str,
) -> list[CatalogSkill]:
    rel_norm = (
        PurePosixPath(".") if rel_subdir == "." else _normalize_rel_posix(rel_subdir)
    )
    try:
        target = _resolve_confined_no_symlinks(root, rel_norm)
    except ValueError:
        return []
    if not target.is_dir():
        return []
    if _find_skill_md_in_dir(target) is not None:
        fallback = target.name if rel_subdir != "." else marketplace
        sname, sdesc = _skill_meta_from_dir(
            target,
            fallback_name=fallback,
            fallback_desc=fallback_desc,
            allow_root_name=(rel_subdir == "."),
        )
        return [
            CatalogSkill(
                name=sname,
                description=sdesc,
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                subdir=rel_subdir,
                ref=ref,
                commit_sha=commit_sha,
            )
        ]
    return _scan_skill_dirs(
        target,
        base_rel=rel_subdir,
        marketplace=marketplace,
        source=source,
        repo_url=repo_url,
        ref=ref,
        commit_sha=commit_sha,
    )


def _plugin_sub_paths(entry: dict[str, Any], base_sub: str) -> list[str]:
    """Compute normalized relative skill subpaths declared inside one plugin entry."""
    raw_skills = entry.get("skills")
    if not isinstance(raw_skills, list) or not raw_skills:
        return [base_sub]
    return [
        _join_rel_posix(
            base_sub,
            str(item.get("path", ".") if isinstance(item, dict) else item),
        )
        for item in raw_skills
    ]


def _discover_from_plugins_list(
    root: Path,
    plugins: list[Any],
    *,
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None,
    commit_sha: str | None,
) -> list[CatalogSkill]:
    found: list[CatalogSkill] = []
    for entry in plugins:
        if not isinstance(entry, dict):
            continue
        p_name = str(entry.get("name", ""))
        p_desc = str(entry.get("description", ""))
        raw_src = entry.get("source", ".")
        if isinstance(raw_src, dict):
            ext = _resolve_external_source_dict(
                raw_src,
                fallback_name=p_name,
                fallback_desc=p_desc,
                marketplace=marketplace,
                default_ref=ref,
            )
            if ext is not None:
                found.append(ext)
            continue
        base_sub = _join_rel_posix(".", str(raw_src or "."))
        for sub_path in _plugin_sub_paths(entry, base_sub):
            found.extend(
                _expand_plugin_subpath(
                    root,
                    sub_path,
                    marketplace=marketplace,
                    source=source,
                    repo_url=repo_url,
                    ref=ref,
                    commit_sha=commit_sha,
                    fallback_desc=p_desc,
                )
            )
    return found


def _discover_from_flat_skills(
    root: Path,
    items: list[Any],
    *,
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None,
    commit_sha: str | None,
) -> list[CatalogSkill]:
    found: list[CatalogSkill] = []
    for item in items:
        if isinstance(item, str):
            raw_path: Any = item
            fallback_name, fallback_desc = "", ""
        elif isinstance(item, dict):
            raw_path = item.get("path") or item.get("subdir") or item.get("source")
            fallback_name = str(item.get("name", ""))
            fallback_desc = str(item.get("description", ""))
        else:
            continue
        if isinstance(raw_path, dict):
            ext = _resolve_external_source_dict(
                raw_path,
                fallback_name=fallback_name,
                fallback_desc=fallback_desc,
                marketplace=marketplace,
                default_ref=ref,
            )
            if ext is not None:
                found.append(ext)
        elif isinstance(raw_path, str) and raw_path:
            found.extend(
                _expand_plugin_subpath(
                    root,
                    _join_rel_posix(".", raw_path),
                    marketplace=marketplace,
                    source=source,
                    repo_url=repo_url,
                    ref=ref,
                    commit_sha=commit_sha,
                    fallback_desc=fallback_desc,
                )
            )
    return found


def _scan_search_root(
    search_root: Path,
    *,
    prefix: str,
    seen_subdirs: set[str],
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None,
    commit_sha: str | None,
) -> list[CatalogSkill]:
    """Scan child subdirectories under one non-symlink root for SKILL.md entries."""
    if search_root.is_symlink() or not search_root.is_dir():
        return []
    items: list[CatalogSkill] = []
    for child in sorted(search_root.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir():
            continue
        if _find_skill_md_in_dir(child) is None:
            continue
        sub_rel = _join_rel_posix(prefix, child.name)
        if sub_rel in seen_subdirs:
            continue
        seen_subdirs.add(sub_rel)
        sname, sdesc = _skill_meta_from_dir(
            child, fallback_name=child.name, fallback_desc=""
        )
        items.append(
            CatalogSkill(
                name=sname,
                description=sdesc,
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                subdir=sub_rel,
                ref=ref,
                commit_sha=commit_sha,
            )
        )
    return items


def _scan_skill_dirs(
    base_dir: Path,
    *,
    base_rel: str,
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None,
    commit_sha: str | None,
) -> list[CatalogSkill]:
    found: list[CatalogSkill] = []
    seen_subdirs: set[str] = set()
    for search_root, prefix in (
        (base_dir / "skills", _join_rel_posix(base_rel, "skills")),
        (base_dir, base_rel),
    ):
        found.extend(
            _scan_search_root(
                search_root,
                prefix=prefix,
                seen_subdirs=seen_subdirs,
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                ref=ref,
                commit_sha=commit_sha,
            )
        )
    if not found and (root_md := _find_skill_md_in_dir(base_dir)) is not None:
        loaded = Skill.from_content(root_md.read_text(encoding="utf-8"), strict=True)
        found.append(
            CatalogSkill(
                name=loaded.name,
                description=sanitize_display(loaded.description),
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                subdir=base_rel,
                ref=ref,
                commit_sha=commit_sha,
            )
        )
    return found


def discover_catalog_from_tree(
    root: Path,
    *,
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None = None,
    commit_sha: str | None = None,
) -> list[CatalogSkill]:
    """Discover installable skills from manifest or SKILL.md directory tree."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Catalog root is missing or a symlink: {root}")
    for rel_manifest in _MANIFEST_CANDIDATES:
        try:
            mpath = _resolve_confined_no_symlinks(root, rel_manifest)
        except ValueError:
            continue
        if not mpath.is_file():
            continue
        data = json.loads(
            mpath.read_text(encoding="utf-8"),
            parse_constant=reject_json_constant,
        )
        if not isinstance(data, dict):
            raise ValueError(f"Malformed marketplace manifest: {mpath}")
        if isinstance(data.get("plugins"), list):
            return _discover_from_plugins_list(
                root,
                data["plugins"],
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                ref=ref,
                commit_sha=commit_sha,
            )
        if isinstance(data.get("skills"), list):
            return _discover_from_flat_skills(
                root,
                data["skills"],
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                ref=ref,
                commit_sha=commit_sha,
            )
    return _scan_skill_dirs(
        root,
        base_rel=".",
        marketplace=marketplace,
        source=source,
        repo_url=repo_url,
        ref=ref,
        commit_sha=commit_sha,
    )


def _extract_catalog_metadata_files(
    tf: Any, members: list[tuple[Any, PurePosixPath]], root: Path
) -> None:
    """Copy manifest and SKILL.md entries from ``members`` into ``root`` with limits."""
    scan_files = 0
    scan_bytes = 0
    for member, rel in members:
        if (
            not member.isreg()
            or rel == PurePosixPath(".")
            or rel.name not in ("marketplace.json", "SKILL.md", "skill.md")
        ):
            continue
        scan_files += 1
        if scan_files > MAX_CATALOG_SCAN_FILES:
            raise ValueError(
                f"Catalog archive exceeds metadata file limit ({MAX_CATALOG_SCAN_FILES})"
            )
        handle = tf.extractfile(member)
        if handle is None:
            continue
        data = handle.read(_archive.MAX_SKILL_BYTES + 1)
        if len(data) > _archive.MAX_SKILL_BYTES:
            raise ValueError(f"Catalog metadata file exceeds limit: {rel}")
        scan_bytes += len(data)
        if scan_bytes > MAX_CATALOG_SCAN_BYTES:
            raise ValueError(
                f"Catalog archive exceeds metadata byte limit ({MAX_CATALOG_SCAN_BYTES} bytes)"
            )
        dest = root / Path(*rel.parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def discover_catalog_from_tarball(
    tar_bytes: bytes,
    *,
    marketplace: str,
    source: str,
    repo_url: str,
    ref: str | None = None,
    commit_sha: str | None = None,
) -> list[CatalogSkill]:
    """Inspect manifests and SKILL.md metadata inside tar_bytes safely without symlinks."""
    tf, members = _validate_tarball_stream(tar_bytes)
    try:
        with tempfile.TemporaryDirectory(prefix="sc_cat_") as tmp:
            root = Path(tmp)
            _extract_catalog_metadata_files(tf, members, root)
            return discover_catalog_from_tree(
                root,
                marketplace=marketplace,
                source=source,
                repo_url=repo_url,
                ref=ref,
                commit_sha=commit_sha,
            )
    finally:
        tf.close()


def _fetch_marketplace_catalog(
    entry: MarketplaceEntry, *, client: httpx.Client | None = None
) -> list[CatalogSkill]:
    if entry.kind == "local":
        root = Path(entry.source)
        return discover_catalog_from_tree(
            root,
            marketplace=entry.name,
            source=entry.source,
            repo_url=str(root.resolve()),
            ref=entry.ref or "local",
        )
    owner, repo, spec_ref = parse_github_spec(entry.source)
    sha, resolved_ref = resolve_github_commit(
        owner, repo, entry.ref or spec_ref, client=client
    )
    tar_bytes = download_github_tarball(owner, repo, sha, client=client)
    return discover_catalog_from_tarball(
        tar_bytes,
        marketplace=entry.name,
        source=f"{owner}/{repo}",
        repo_url=canonical_github_repo_url(owner, repo),
        ref=resolved_ref,
        commit_sha=sha,
    )


def add_marketplace(
    source: str,
    *,
    name: str | None = None,
    ref: str | None = None,
    marketplaces_path: Path | None = None,
    cache_dir: Path | None = None,
    client: httpx.Client | None = None,
) -> tuple[MarketplaceEntry, list[CatalogSkill]]:
    """Register a GitHub or local-path marketplace and cache its catalog."""
    existing = load_marketplaces(marketplaces_path)
    local_cand = Path(source).expanduser()
    if local_cand.exists() and "://" not in source:
        if local_cand.is_symlink() or not local_cand.is_dir():
            raise ValueError(
                f"Local catalog path must be a non-symlink dir: {source!r}"
            )
        resolved_dir = local_cand.resolve()
        alias = validate_namespace(
            name or github_repo_slug("localcat", resolved_dir.name)
        )
        entry = MarketplaceEntry(
            name=alias,
            source=str(resolved_dir),
            kind="local",
            ref=_validate_git_ref(ref),
            added_at=_utc_now_iso(),
        )
    else:
        owner, repo, spec_ref = parse_github_spec(source)
        alias = validate_namespace(name or github_repo_slug(owner, repo))
        entry = MarketplaceEntry(
            name=alias,
            source=f"{owner}/{repo}",
            kind="github",
            ref=_validate_git_ref(ref or spec_ref),
            added_at=_utc_now_iso(),
        )
    skills = _fetch_marketplace_catalog(entry, client=client)
    existing[alias] = entry
    save_marketplaces(existing, marketplaces_path)
    save_cached_catalog(alias, skills, cache_dir)
    return entry, skills


def list_marketplaces(
    *, marketplaces_path: Path | None = None
) -> list[MarketplaceEntry]:
    """List registered marketplaces sorted by alias (zero network calls)."""
    entries = load_marketplaces(marketplaces_path)
    return [entries[k] for k in sorted(entries)]


def update_marketplace(
    name: str | None = None,
    *,
    marketplaces_path: Path | None = None,
    cache_dir: Path | None = None,
    client: httpx.Client | None = None,
) -> dict[str, list[CatalogSkill]]:
    """Refresh one or all registered marketplace catalogs into cache."""
    entries = load_marketplaces(marketplaces_path)
    if name is not None:
        alias = validate_namespace(name)
        if alias not in entries:
            raise ValueError(f"Unknown marketplace: {name!r}")
        targets = [entries[alias]]
    else:
        targets = list(entries.values())
    refreshed: dict[str, list[CatalogSkill]] = {}
    for entry in targets:
        skills = _fetch_marketplace_catalog(entry, client=client)
        save_cached_catalog(entry.name, skills, cache_dir)
        refreshed[entry.name] = skills
    return refreshed


def remove_marketplace(
    name: str,
    *,
    marketplaces_path: Path | None = None,
    cache_dir: Path | None = None,
) -> bool:
    """Remove a registered marketplace alias and its cached catalog."""
    alias = validate_namespace(name)
    entries = load_marketplaces(marketplaces_path)
    if alias not in entries:
        return False
    entries.pop(alias)
    save_marketplaces(entries, marketplaces_path)
    cpath = _cache_file(alias, cache_dir)
    if not cpath.parent.is_symlink() and not cpath.is_symlink():
        cpath.unlink(missing_ok=True)
    return True


def browse_marketplaces(
    marketplace_name: str | None = None,
    *,
    refresh: bool = False,
    marketplaces_path: Path | None = None,
    cache_dir: Path | None = None,
    client: httpx.Client | None = None,
) -> list[CatalogSkill]:
    """List cached catalog skills locally (zero auto-network unless refresh=True)."""
    entries = load_marketplaces(marketplaces_path)
    if marketplace_name is not None:
        alias = validate_namespace(marketplace_name)
        if alias not in entries:
            raise ValueError(f"Unknown marketplace: {marketplace_name!r}")
        if refresh:
            return update_marketplace(
                alias,
                marketplaces_path=marketplaces_path,
                cache_dir=cache_dir,
                client=client,
            )[alias]
        return load_cached_catalog(alias, cache_dir)
    if refresh and entries:
        refreshed = update_marketplace(
            None,
            marketplaces_path=marketplaces_path,
            cache_dir=cache_dir,
            client=client,
        )
        return [s for ns in sorted(refreshed) for s in refreshed[ns]]
    out: list[CatalogSkill] = []
    for alias in sorted(entries):
        out.extend(load_cached_catalog(alias, cache_dir))
    return out
