"""Marketplace skills lockfile persistence, removal, and integrity verification."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from strands.vended_plugins.skills import Skill

from strands_code_cli.memory._archive import (
    _collect_script_files,
    _normalize_rel_posix,
    compute_skill_dir_hash,
)
from strands_code_cli.memory._github import (
    _SHA_RE,
    valid_namespace,
    validate_namespace,
    validate_skill_name,
)
from strands_code_cli.platform_io import (
    atomic_write_text,
    refuse_symlink,
    reject_json_constant,
)
from strands_code_cli.ui.console import sanitize_display

MARKETPLACES_SKILLS_REL = Path(".agent") / "skills-marketplaces"
SKILLS_LOCK_REL = Path(".agent") / "skills-lock.json"
LOCKFILE_VERSION = 1

_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass
class LockEntry:
    """Pinned marketplace skill record persisted in ./.agent/skills-lock.json."""

    namespace: str
    name: str
    source: str
    repo_url: str
    subdir: str
    ref: str
    commit_sha: str
    computed_hash: str
    has_scripts: bool = False
    script_files: list[str] = field(default_factory=list)
    installed_at: str = ""

    @property
    def namespaced(self) -> str:
        return f"{self.namespace}:{self.name}"


@dataclass
class VerifiedMarketplaceSkill:
    """Hash-verified installed skill ready to expose in SkillIndex & AgentSkills."""

    namespace: str
    name: str
    path: Path
    entry: LockEntry


@dataclass
class RemoveOutcome:
    """Result returned by remove_installed_skill()."""

    removed: bool
    message: str


def _parse_lock_entry(key: Any, val: Any) -> LockEntry:
    if not isinstance(val, dict):
        raise ValueError(f"Malformed lockfile entry for {key!r}")
    ns = validate_namespace(str(val.get("namespace", "")))
    name = validate_skill_name(str(val.get("name", "")))
    if str(key) != f"{ns}:{name}":
        raise ValueError(f"Lockfile key mismatch: {key!r} != '{ns}:{name}'")
    commit_sha = str(val.get("commit_sha", ""))
    if not _SHA_RE.match(commit_sha):
        raise ValueError(f"Invalid lockfile commit_sha for '{key}'")
    computed_hash = str(val.get("computed_hash", ""))
    if not _HASH_RE.match(computed_hash):
        raise ValueError(f"Invalid lockfile computed_hash for '{key}'")
    subdir_raw = str(val.get("subdir", "."))
    subdir = (
        "." if subdir_raw in ("", ".", "./") else str(_normalize_rel_posix(subdir_raw))
    )
    raw_scripts = val.get("script_files", [])
    if not isinstance(raw_scripts, list):
        raise ValueError(f"Invalid lockfile script_files for '{key}'")
    return LockEntry(
        namespace=ns,
        name=name,
        source=str(val.get("source", "")),
        repo_url=str(val.get("repo_url", "")),
        subdir=subdir,
        ref=str(val.get("ref", "")),
        commit_sha=commit_sha,
        computed_hash=computed_hash,
        has_scripts=bool(val.get("has_scripts", False)),
        script_files=[str(p) for p in raw_scripts],
        installed_at=str(val.get("installed_at", "")),
    )


def load_lockfile(lockfile_path: Path) -> dict[str, LockEntry]:
    """Load ./.agent/skills-lock.json keyed by ``<namespace>:<name>`` fail-closed."""
    refuse_symlink(lockfile_path, "skills lockfile", max_ancestors=1)
    if not lockfile_path.exists():
        return {}
    raw = json.loads(
        lockfile_path.read_text(encoding="utf-8"),
        parse_constant=reject_json_constant,
    )
    if not isinstance(raw, dict) or raw.get("version") != LOCKFILE_VERSION:
        raise ValueError(f"Unsupported lockfile schema in {lockfile_path}")
    skills_raw = raw.get("skills", {})
    if not isinstance(skills_raw, dict):
        raise ValueError(f"Malformed 'skills' map in {lockfile_path}")
    return {str(key): _parse_lock_entry(key, val) for key, val in skills_raw.items()}


def save_lockfile(lockfile_path: Path, entries: dict[str, LockEntry]) -> Path:
    """Persist ./.agent/skills-lock.json atomically with symlink refusal."""
    refuse_symlink(lockfile_path, "skills lockfile", max_ancestors=1)
    payload = {
        "version": LOCKFILE_VERSION,
        "skills": {
            key: {
                "namespace": val.namespace,
                "name": val.name,
                "source": val.source,
                "repo_url": val.repo_url,
                "subdir": val.subdir,
                "ref": val.ref,
                "commit_sha": val.commit_sha,
                "computed_hash": val.computed_hash,
                "has_scripts": val.has_scripts,
                "script_files": list(val.script_files),
                "installed_at": val.installed_at,
            }
            for key, val in sorted(entries.items())
        },
    }
    return atomic_write_text(
        lockfile_path,
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        mode=None,
        dir_mode=None,
        refuse_ancestors=1,
        label=str(lockfile_path),
    )


def _script_file_digests(skill_dir: Path) -> dict[str, str]:
    digests: dict[str, str] = {}
    scripts_dir = skill_dir / "scripts"
    if not scripts_dir.is_dir() or scripts_dir.is_symlink():
        return digests
    for rel in _collect_script_files(skill_dir):
        data = (skill_dir / rel).read_bytes()
        digests[rel] = hashlib.sha256(data).hexdigest()
    return digests


def _prune_namespace_dir(ns_dir: Path) -> None:
    try:
        if ns_dir.is_dir() and not ns_dir.is_symlink() and not any(ns_dir.iterdir()):
            ns_dir.rmdir()
    except OSError:
        pass


def _has_symlink_in_install_tree(
    marketplaces_dir: Path, ns: str, skill_dir: Path
) -> bool:
    return (
        marketplaces_dir.parent.is_symlink()
        or marketplaces_dir.is_symlink()
        or (marketplaces_dir / ns).is_symlink()
        or skill_dir.is_symlink()
    )


def _parse_remove_target(target: str) -> tuple[str, str] | None:
    """Validate ``<namespace>:<skill>`` target for removal without path traversal."""
    if ":" not in target:
        return None
    ns, _, sname = target.partition(":")
    if (
        not valid_namespace(ns)
        or not sname
        or "/" in sname
        or "\\" in sname
        or ".." in sname
    ):
        return None
    return ns, sname


def _delete_skill_tree(marketplaces_dir: Path, ns: str, sname: str) -> bool:
    """Remove confined installed skill tree when present on disk."""
    skill_dir = marketplaces_dir / ns / sname
    if not skill_dir.is_dir():
        return False
    resolved = skill_dir.resolve()
    ns_resolved = (marketplaces_dir / ns).resolve()
    if resolved.parent == ns_resolved and resolved.name == sname:
        shutil.rmtree(resolved)
        _prune_namespace_dir(marketplaces_dir / ns)
        return True
    return False


def remove_installed_skill(
    target: str, *, marketplaces_dir: Path, lockfile_path: Path
) -> RemoveOutcome:
    """Remove an installed marketplace skill directory and evict its lockfile entry."""
    parsed = _parse_remove_target(target)
    if parsed is None:
        return RemoveOutcome(False, f"Refused to remove skill {target!r}.")
    ns, sname = parsed
    skill_dir = marketplaces_dir / ns / sname
    if _has_symlink_in_install_tree(marketplaces_dir, ns, skill_dir):
        return RemoveOutcome(False, f"Refused to remove symlinked skill '{target}'.")
    lock_map = load_lockfile(lockfile_path) if not lockfile_path.is_symlink() else {}
    removed_fs = _delete_skill_tree(marketplaces_dir, ns, sname)
    removed_lock = lock_map.pop(target, None) is not None
    if removed_lock:
        save_lockfile(lockfile_path, lock_map)
    if removed_fs or removed_lock:
        return RemoveOutcome(True, f"Removed skill '{target}'.")
    return RemoveOutcome(False, f"No marketplace skill named '{target}'.")


def _load_lock_for_verification(
    marketplaces_dir: Path, lockfile_path: Path
) -> tuple[dict[str, LockEntry] | None, str | None]:
    """Load lockfile safely for startup verification, returning error note on refusal."""
    if lockfile_path.parent.is_symlink() or lockfile_path.is_symlink():
        return None, (
            f"Skills lockfile {lockfile_path} is a symlink — skipping all marketplace skills."
        )
    try:
        lock_map = load_lockfile(lockfile_path)
    except Exception as exc:
        return None, (
            f"Unreadable skills lockfile {lockfile_path}: {sanitize_display(exc)}"
        )
    if marketplaces_dir.parent.is_symlink() or marketplaces_dir.is_symlink():
        return None, (
            f"Marketplace skills dir {marketplaces_dir} is a symlink — skipping all marketplace skills."
        )
    return lock_map, None


def _verify_single_skill_dir(
    ns_name: str,
    skill_dir: Path,
    lock_map: dict[str, LockEntry],
    warnings: list[str],
) -> VerifiedMarketplaceSkill | None:
    """Verify hash and manifest of one installed skill dir, warning on drift."""
    key = f"{ns_name}:{skill_dir.name}"
    if skill_dir.is_symlink():
        warnings.append(
            f"Skipped symlinked marketplace skill '{key}' — run '/skills remove {key}'."
        )
        return None
    if not skill_dir.is_dir():
        return None
    lock_entry = lock_map.get(key)
    if lock_entry is None:
        warnings.append(
            f"Skipped unlocked marketplace skill '{key}' — run '/skills remove {key}' or reinstall."
        )
        return None
    try:
        if compute_skill_dir_hash(skill_dir) != lock_entry.computed_hash:
            warnings.append(
                f"Skipped hash-drifted skill '{key}' — run '/skills sync' or '/skills remove {key}'."
            )
            return None
        Skill.from_file(skill_dir, strict=True)
    except Exception as exc:
        warnings.append(
            f"Skipped invalid marketplace skill '{key}' ({sanitize_display(exc)}) — run '/skills sync'."
        )
        return None
    return VerifiedMarketplaceSkill(
        namespace=ns_name,
        name=skill_dir.name,
        path=skill_dir,
        entry=lock_entry,
    )


def _iter_namespace_verified_skills(
    ns_dir: Path, lock_map: dict[str, LockEntry], warnings: list[str]
) -> list[VerifiedMarketplaceSkill]:
    """Verify all installed skills inside one marketplace namespace folder."""
    if ns_dir.is_symlink():
        warnings.append(
            f"Skipped symlinked marketplace namespace {ns_dir.name!r} — remove symlink to recover."
        )
        return []
    if not ns_dir.is_dir() or not valid_namespace(ns_dir.name):
        return []
    verified: list[VerifiedMarketplaceSkill] = []
    for skill_dir in sorted(ns_dir.iterdir(), key=lambda p: p.name):
        item = _verify_single_skill_dir(ns_dir.name, skill_dir, lock_map, warnings)
        if item is not None:
            verified.append(item)
    return verified


def verify_installed_marketplace_skills(
    marketplaces_dir: Path, lockfile_path: Path
) -> tuple[list[VerifiedMarketplaceSkill], list[str]]:
    """Verify ./.agent/skills-marketplaces against skills-lock.json; warn-and-skip on drift."""
    lock_map, err = _load_lock_for_verification(marketplaces_dir, lockfile_path)
    if err is not None or lock_map is None:
        return [], [err] if err else []
    if not marketplaces_dir.exists():
        return [], []
    warnings: list[str] = []
    verified: list[VerifiedMarketplaceSkill] = []
    for ns_dir in sorted(marketplaces_dir.iterdir(), key=lambda p: p.name):
        verified.extend(_iter_namespace_verified_skills(ns_dir, lock_map, warnings))
    return verified, warnings
