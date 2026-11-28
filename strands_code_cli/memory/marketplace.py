"""Marketplace skill install, update, and lockfile sync orchestration (SKILL-03)."""

from __future__ import annotations

import errno
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import httpx

import strands_code_cli.memory._lock as _lock
from strands_code_cli.memory._archive import (
    _normalize_rel_posix,
    _refuse_symlink_chain,
    _resolve_confined_no_symlinks,
    compute_skill_dir_hash,
    copy_local_dir_safe,
    extract_tarball_subdir_safe,
)
from strands_code_cli.memory._catalog import (
    CatalogSkill,
    _utc_now_iso,
    browse_marketplaces,
    discover_catalog_from_tarball,
    discover_catalog_from_tree,
    load_marketplaces,
    update_marketplace,
)
from strands_code_cli.memory._github import (
    _SHA_RE,
    canonical_github_repo_url,
    download_github_tarball,
    github_repo_slug,
    parse_github_spec,
    resolve_github_commit,
    validate_namespace,
    validate_skill_name,
)
from strands_code_cli.memory._lock import (
    MARKETPLACES_SKILLS_REL,
    SKILLS_LOCK_REL,
    LockEntry,
    _script_file_digests,
    load_lockfile,
)
from strands_code_cli.ui.console import sanitize_display


@dataclass
class InstallOutcome:
    """Result returned by install_skill()."""

    installed: list[LockEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class SkillUpdateRecord:
    """Per-skill update diff including commit transition and bundled scripts."""

    entry: LockEntry
    old_sha: str
    new_sha: str
    added_scripts: list[str] = field(default_factory=list)
    changed_scripts: list[str] = field(default_factory=list)


@dataclass
class UpdateOutcome:
    """Result returned by update_installed_skills()."""

    updated: list[SkillUpdateRecord] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class SyncOutcome:
    """Result returned by sync_installed_skills()."""

    restored: list[LockEntry] = field(default_factory=list)
    verified: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _replace_dir(src: Path, dst: Path) -> None:
    try:
        os.replace(src, dst)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(str(src), str(dst))


@contextmanager
def _staged_swap_transaction(
    staged_dir: Path, dest_dir: Path, *, cwd: Path
) -> Iterator[None]:
    """Swap staged_dir into dest_dir, rolling back if post-swap commit fails."""
    _refuse_symlink_chain(
        cwd,
        ".agent",
        "skills-marketplaces",
        dest_dir.parent.name,
        dest_dir.name,
    )
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    backup_root: Path | None = None
    backup: Path | None = None
    if dest_dir.exists():
        backup_root = Path(
            tempfile.mkdtemp(prefix=f".{dest_dir.name}.bak-", dir=dest_dir.parent)
        )
        backup = backup_root / dest_dir.name
        os.replace(dest_dir, backup)
    try:
        _replace_dir(staged_dir, dest_dir)
        yield
    except Exception:
        if dest_dir.exists() and not dest_dir.is_symlink():
            shutil.rmtree(dest_dir, ignore_errors=True)
        if backup is not None and backup.exists() and not dest_dir.exists():
            os.replace(backup, dest_dir)
        raise
    finally:
        if backup_root is not None:
            shutil.rmtree(backup_root, ignore_errors=True)


def _atomic_swap_skill_dir(
    staged_dir: Path, dest_dir: Path, *, cwd: Path | None = None
) -> None:
    root = (
        cwd if cwd is not None else dest_dir.parent.parent.parent.parent
    )  # cwd when dest is <cwd>/.agent/skills-marketplaces/<ns>/<skill>
    with _staged_swap_transaction(staged_dir, dest_dir, cwd=root):
        pass


def _stage_skill_payload(
    cat_skill: CatalogSkill,
    *,
    sname: str,
    staging_dir: Path,
    client: httpx.Client | None,
) -> tuple[Path, list[str], str, str, str]:
    """Stage skill payload from local directory or verified GitHub commit tarball."""
    repo_path = Path(cat_skill.repo_url)
    if not cat_skill.repo_url.startswith("https://"):
        rel_sub = (
            PurePosixPath(".")
            if cat_skill.subdir == "."
            else _normalize_rel_posix(cat_skill.subdir)
        )
        src_dir = _resolve_confined_no_symlinks(repo_path, rel_sub)
        staged_dir, script_files = copy_local_dir_safe(
            src_dir,
            skill_name=sname,
            staging_dir=staging_dir,
            source_root=repo_path,
            subdir_rel=rel_sub,
        )
        computed_hash = compute_skill_dir_hash(staged_dir)
        commit_sha = computed_hash.removeprefix("sha256:")[:40]
        return (
            staged_dir,
            script_files,
            computed_hash,
            commit_sha,
            (cat_skill.ref or "local"),
        )

    owner, repo, url_ref = parse_github_spec(cat_skill.repo_url)
    if cat_skill.commit_sha and _SHA_RE.match(cat_skill.commit_sha):
        commit_sha = cat_skill.commit_sha
        ref_val = cat_skill.ref or url_ref or commit_sha
    else:
        commit_sha, ref_val = resolve_github_commit(
            owner, repo, cat_skill.ref or url_ref, client=client
        )
    tar_bytes = download_github_tarball(owner, repo, commit_sha, client=client)
    staged_dir, script_files = extract_tarball_subdir_safe(
        tar_bytes,
        subdir=cat_skill.subdir,
        skill_name=sname,
        staging_dir=staging_dir,
    )
    return (
        staged_dir,
        script_files,
        compute_skill_dir_hash(staged_dir),
        commit_sha,
        ref_val,
    )


def _install_catalog_skill(
    cat_skill: CatalogSkill,
    *,
    cwd: Path,
    client: httpx.Client | None,
    expected_hash: str | None = None,
) -> tuple[LockEntry, dict[str, str], dict[str, str], str | None]:
    ns = validate_namespace(cat_skill.marketplace)
    sname = validate_skill_name(cat_skill.name)
    _refuse_symlink_chain(cwd, ".agent", "skills-marketplaces", ns, sname)
    stage_parent = cwd / MARKETPLACES_SKILLS_REL
    stage_parent.mkdir(parents=True, exist_ok=True)
    dest_dir = stage_parent / ns / sname
    old_scripts = _script_file_digests(dest_dir) if dest_dir.is_dir() else {}
    lockfile_path = cwd / SKILLS_LOCK_REL
    existing_lock = load_lockfile(lockfile_path)
    key = f"{ns}:{sname}"
    old_sha = existing_lock[key].commit_sha if key in existing_lock else None

    with tempfile.TemporaryDirectory(prefix=".sc_stage_", dir=stage_parent) as tmp:
        staged_dir, script_files, computed_hash, commit_sha, ref_val = (
            _stage_skill_payload(
                cat_skill, sname=sname, staging_dir=Path(tmp), client=client
            )
        )
        if expected_hash is not None and computed_hash != expected_hash:
            raise ValueError(f"Hash mismatch restoring pinned {key} at {commit_sha}")
        new_scripts = _script_file_digests(staged_dir)
        lock_entry = LockEntry(
            namespace=cat_skill.marketplace,
            name=cat_skill.name,
            source=cat_skill.source,
            repo_url=cat_skill.repo_url,
            subdir=cat_skill.subdir,
            ref=ref_val,
            commit_sha=commit_sha,
            computed_hash=computed_hash,
            has_scripts=bool(script_files),
            script_files=script_files,
            installed_at=_utc_now_iso(),
        )
        existing_lock[key] = lock_entry
        with _staged_swap_transaction(staged_dir, dest_dir, cwd=cwd):
            _lock.save_lockfile(lockfile_path, existing_lock)
    return lock_entry, old_scripts, new_scripts, old_sha


def _scripts_warning(entry: LockEntry) -> str:
    joined = ", ".join(sanitize_display(p) for p in entry.script_files)
    return (
        f"Warning: '{entry.namespaced}' bundles scripts ({joined}). "
        "Scripts never auto-execute and remain gated by shell/python_repl HITL approval."
    )


def _lookup_catalog_entry(
    alias_raw: str,
    skill_name: str,
    *,
    marketplaces_path: Path | None,
    cache_dir: Path | None,
) -> list[CatalogSkill]:
    alias = validate_namespace(alias_raw)
    catalog = browse_marketplaces(
        alias, refresh=False, marketplaces_path=marketplaces_path, cache_dir=cache_dir
    )
    matches = [s for s in catalog if s.name == skill_name]
    if not matches:
        raise ValueError(f"Skill {skill_name!r} not found in marketplace {alias!r}")
    return matches


def _discover_unregistered_targets(
    target: str, *, client: httpx.Client | None
) -> list[CatalogSkill]:
    """Discover installable skills directly from a local folder or GitHub repository spec."""
    local_cand = Path(target).expanduser()
    if local_cand.exists() and "://" not in target:
        if local_cand.is_symlink() or not local_cand.is_dir():
            raise ValueError(f"Local skill path must be a non-symlink dir: {target!r}")
        resolved = local_cand.resolve()
        slug = github_repo_slug("localcat", resolved.name)
        return discover_catalog_from_tree(
            resolved,
            marketplace=slug,
            source=str(resolved),
            repo_url=str(resolved),
            ref="local",
        )
    owner, repo, ref = parse_github_spec(target)
    slug = github_repo_slug(owner, repo)
    sha, resolved_ref = resolve_github_commit(owner, repo, ref, client=client)
    tar_bytes = download_github_tarball(owner, repo, sha, client=client)
    return discover_catalog_from_tarball(
        tar_bytes,
        marketplace=slug,
        source=f"{owner}/{repo}",
        repo_url=canonical_github_repo_url(owner, repo),
        ref=resolved_ref,
        commit_sha=sha,
    )


def _resolve_install_targets(
    target: str,
    *,
    skill_filter: str | None,
    marketplaces_path: Path | None,
    cache_dir: Path | None,
    client: httpx.Client | None,
) -> list[CatalogSkill]:
    if ":" in target and "://" not in target:
        ns, _, sname = target.partition(":")
        return _lookup_catalog_entry(
            ns, sname, marketplaces_path=marketplaces_path, cache_dir=cache_dir
        )
    if "@" in target and "/" not in target:
        sname, _, ns = target.partition("@")
        return _lookup_catalog_entry(
            ns, sname, marketplaces_path=marketplaces_path, cache_dir=cache_dir
        )
    found = _discover_unregistered_targets(target, client=client)
    if skill_filter:
        found = [s for s in found if s.name == skill_filter]
    if not found:
        raise ValueError(f"No matching installable skills found for {target!r}")
    return found


def install_skill(
    target: str,
    *,
    skill_filter: str | None = None,
    cwd: Path | None = None,
    marketplaces_path: Path | None = None,
    cache_dir: Path | None = None,
    client: httpx.Client | None = None,
) -> InstallOutcome:
    """Install one or more marketplace/repository skills and update skills-lock.json."""
    root = cwd if cwd is not None else Path.cwd()
    targets = _resolve_install_targets(
        target,
        skill_filter=skill_filter,
        marketplaces_path=marketplaces_path,
        cache_dir=cache_dir,
        client=client,
    )
    installed: list[LockEntry] = []
    warnings: list[str] = []
    for cat_skill in targets:
        entry, _old, _new, _old_sha = _install_catalog_skill(
            cat_skill, cwd=root, client=client
        )
        installed.append(entry)
        if entry.has_scripts:
            warnings.append(_scripts_warning(entry))
    return InstallOutcome(installed=installed, warnings=warnings)


def _refresh_entry_from_sources(
    lock_entry: LockEntry,
    *,
    marketplaces_path: Path | None,
    cache_dir: Path | None,
    client: httpx.Client | None,
) -> CatalogSkill:
    entries = load_marketplaces(marketplaces_path)
    if lock_entry.namespace in entries:
        catalog = update_marketplace(
            lock_entry.namespace,
            marketplaces_path=marketplaces_path,
            cache_dir=cache_dir,
            client=client,
        )[lock_entry.namespace]
        for cand in catalog:
            if cand.name == lock_entry.name:
                return cand
    _validate_sync_source(lock_entry, marketplaces_path)
    return CatalogSkill(
        name=lock_entry.name,
        description="",
        marketplace=lock_entry.namespace,
        source=lock_entry.source,
        repo_url=lock_entry.repo_url,
        subdir=lock_entry.subdir,
        ref=lock_entry.ref,
        commit_sha=None,
    )


def _select_lock_keys(lock_map: dict[str, LockEntry], target: str | None) -> list[str]:
    if target is None:
        return sorted(lock_map)
    if target in lock_map:
        return [target]
    keys = [k for k, v in sorted(lock_map.items()) if v.name == target]
    if not keys:
        raise ValueError(f"Installed marketplace skill not found: {target!r}")
    return keys


def _update_single_skill(
    cur: LockEntry,
    *,
    root: Path,
    marketplaces_path: Path | None,
    cache_dir: Path | None,
    client: httpx.Client | None,
) -> SkillUpdateRecord | None:
    cat = _refresh_entry_from_sources(
        cur, marketplaces_path=marketplaces_path, cache_dir=cache_dir, client=client
    )
    new_entry, old_scripts, new_scripts, old_sha = _install_catalog_skill(
        cat, cwd=root, client=client
    )
    if (
        new_entry.commit_sha == cur.commit_sha
        and new_entry.computed_hash == cur.computed_hash
    ):
        return None
    added = sorted(p for p in new_scripts if p not in old_scripts)
    changed = sorted(
        p for p in new_scripts if p in old_scripts and new_scripts[p] != old_scripts[p]
    )
    return SkillUpdateRecord(
        entry=new_entry,
        old_sha=old_sha or cur.commit_sha,
        new_sha=new_entry.commit_sha,
        added_scripts=added,
        changed_scripts=changed,
    )


def update_installed_skills(
    target: str | None = None,
    *,
    cwd: Path | None = None,
    marketplaces_path: Path | None = None,
    cache_dir: Path | None = None,
    client: httpx.Client | None = None,
) -> UpdateOutcome:
    """Update pinned marketplace skills to latest ref commit and diff bundled scripts."""
    root = cwd if cwd is not None else Path.cwd()
    lock_map = load_lockfile(root / SKILLS_LOCK_REL)
    keys = _select_lock_keys(lock_map, target)

    updated: list[SkillUpdateRecord] = []
    unchanged: list[str] = []
    warnings: list[str] = []
    for key in keys:
        rec = _update_single_skill(
            lock_map[key],
            root=root,
            marketplaces_path=marketplaces_path,
            cache_dir=cache_dir,
            client=client,
        )
        if rec is None:
            unchanged.append(key)
            continue
        updated.append(rec)
        if rec.added_scripts or rec.changed_scripts or rec.entry.has_scripts:
            warnings.append(_scripts_warning(rec.entry))
    return UpdateOutcome(updated=updated, unchanged=unchanged, warnings=warnings)


def _validate_sync_source(
    lock_entry: LockEntry, marketplaces_path: Path | None
) -> None:
    if lock_entry.repo_url.startswith("https://"):
        parse_github_spec(lock_entry.repo_url)
        return
    entries = load_marketplaces(marketplaces_path)
    reg = entries.get(lock_entry.namespace)
    if (
        reg is None
        or reg.kind != "local"
        or Path(reg.source).resolve() != Path(lock_entry.repo_url).resolve()
    ):
        raise ValueError(
            f"Refusing to sync unregistered local path for '{lock_entry.namespaced}' from skills-lock.json."
        )


def _installed_skill_matches_lock(root: Path, lock_entry: LockEntry) -> bool:
    """Return True when the installed skill directory has no symlinks and matches lock hash."""
    dest_dir = root / MARKETPLACES_SKILLS_REL / lock_entry.namespace / lock_entry.name
    try:
        _refuse_symlink_chain(
            root,
            ".agent",
            "skills-marketplaces",
            lock_entry.namespace,
            lock_entry.name,
        )
    except ValueError:
        return False
    if not dest_dir.exists() or dest_dir.is_symlink():
        return False
    try:
        return compute_skill_dir_hash(dest_dir) == lock_entry.computed_hash
    except ValueError:
        return False


def sync_installed_skills(
    *,
    cwd: Path | None = None,
    marketplaces_path: Path | None = None,
    client: httpx.Client | None = None,
) -> SyncOutcome:
    """Verify and restore pinned skills from ./.agent/skills-lock.json."""
    root = cwd if cwd is not None else Path.cwd()
    lock_map = load_lockfile(root / SKILLS_LOCK_REL)
    restored: list[LockEntry] = []
    verified: list[str] = []
    warnings: list[str] = []

    for key, lock_entry in sorted(lock_map.items()):
        if _installed_skill_matches_lock(root, lock_entry):
            verified.append(key)
            continue
        _validate_sync_source(lock_entry, marketplaces_path)
        cat = CatalogSkill(
            name=lock_entry.name,
            description="",
            marketplace=lock_entry.namespace,
            source=lock_entry.source,
            repo_url=lock_entry.repo_url,
            subdir=lock_entry.subdir,
            ref=lock_entry.ref,
            commit_sha=lock_entry.commit_sha,
        )
        restored_entry, _old, _new, _old_sha = _install_catalog_skill(
            cat,
            cwd=root,
            client=client,
            expected_hash=lock_entry.computed_hash,
        )
        restored.append(restored_entry)
        if restored_entry.has_scripts:
            warnings.append(_scripts_warning(restored_entry))
    return SyncOutcome(restored=restored, verified=verified, warnings=warnings)
