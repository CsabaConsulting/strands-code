"""Bounded tarball/local unpack, symlink refusal, and skill tree hashing."""

from __future__ import annotations

import bz2
import hashlib
import io
import lzma
import os
import stat
import tarfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Any

from strands.vended_plugins.skills import Skill

from strands_code_cli.memory._github import validate_skill_name
from strands_code_cli.platform_io import has_unsafe_chars

MAX_TARBALL_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_TARBALL_MEMBERS = 4096
MAX_SKILL_FILES = 256
MAX_SKILL_BYTES = 5 * 1024 * 1024


def _refuse_symlink_chain(root: Path, *segments: str) -> None:
    curr = root
    if curr.is_symlink():
        raise ValueError(f"Refusing symlink directory: {curr}")
    for seg in segments:
        curr = curr / seg
        if curr.is_symlink():
            raise ValueError(f"Refusing symlink path: {curr}")


def _resolve_confined_no_symlinks(root: Path, rel: PurePosixPath | None = None) -> Path:
    """Resolve ``root / rel`` refusing symlinks at every segment & confining to root."""
    if root.is_symlink():
        raise ValueError(f"Refusing symlink directory: {root}")
    curr = root
    if rel is not None and rel != PurePosixPath("."):
        for seg in rel.parts:
            curr = curr / seg
            if curr.is_symlink():
                raise ValueError(f"Refusing symlink path: {curr}")
    real_root = Path(os.path.realpath(root))
    real_curr = Path(os.path.realpath(curr))
    if real_curr != real_root and real_root not in real_curr.parents:
        raise ValueError(f"Path escapes local root {root}: {curr}")
    return curr


def _normalize_rel_posix(raw_name: str) -> PurePosixPath:
    if not raw_name or has_unsafe_chars(
        raw_name, allow_whitespace=True, forbid_chars="\t\\"
    ):
        raise ValueError(f"Illegal archive member path: {raw_name!r}")
    cleaned = raw_name
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.startswith("/"):
        raise ValueError(f"Absolute archive member path rejected: {raw_name!r}")
    pure = PurePosixPath(cleaned)
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"Path traversal member rejected: {raw_name!r}")
    return pure


def _check_tar_member_safety(member: tarfile.TarInfo, pure: PurePosixPath) -> None:
    """Reject submodules, links, special devices, and unsupported tar entry types."""
    if pure.name.lower() == ".gitmodules":
        raise ValueError("Git submodules (.gitmodules) are rejected")
    if any((member.issym(), member.islnk(), bool(member.linkname))):
        raise ValueError(f"Symlink/hardlink rejected in archive: {member.name!r}")
    if any((member.isfifo(), member.ischr(), member.isblk(), member.isdev())):
        raise ValueError(f"Special device/FIFO rejected in archive: {member.name!r}")
    if not (member.isreg() or member.isdir()):
        raise ValueError(f"Unsupported archive entry type for {member.name!r}")


def _validate_tar_member(member: tarfile.TarInfo) -> PurePosixPath | None:
    if (
        member.type in (tarfile.XGLTYPE, tarfile.XHDTYPE)
        and member.name == "pax_global_header"
    ):
        return None
    pure = _normalize_rel_posix(member.name)
    _check_tar_member_safety(member, pure)
    return pure


def _matches_subdir(rel: PurePosixPath, subdir: PurePosixPath) -> PurePosixPath | None:
    if subdir == PurePosixPath("."):
        return rel
    if rel == subdir:
        return PurePosixPath(".")
    try:
        return rel.relative_to(subdir)
    except ValueError:
        return None


def _pref_matches_archive(
    parsed: list[tuple[tarfile.TarInfo, PurePosixPath]], top: str, preferred_subdir: str
) -> str | None:
    pref = _normalize_rel_posix(preferred_subdir)
    matches_unstripped = any(_matches_subdir(p, pref) is not None for _m, p in parsed)
    matches_stripped = any(
        len(p.parts) > 1
        and p.parts[0] == top
        and _matches_subdir(PurePosixPath(*p.parts[1:]), pref) is not None
        for _m, p in parsed
    )
    if matches_unstripped and not matches_stripped:
        return None
    return top


def _select_strip_prefix(
    parsed: list[tuple[tarfile.TarInfo, PurePosixPath]], preferred_subdir: str | None
) -> str | None:
    top_segments = {p.parts[0] for _m, p in parsed if p.parts and str(p) != "."}
    if len(top_segments) != 1:
        return None
    top = next(iter(top_segments))
    if top == "skills" or not any(len(p.parts) > 1 for _m, p in parsed):
        return None
    if preferred_subdir and preferred_subdir != ".":
        return _pref_matches_archive(parsed, top, preferred_subdir)
    return top


def _drain_decompressor(
    decomp: Any, chunk: bytes, out: bytearray, max_bytes: int
) -> None:
    """Feed ``chunk`` and drain any unconsumed buffer without exceeding ``max_bytes``."""
    pending = chunk
    while True:
        limit = max(1, max_bytes - len(out) + 1)
        piece = decomp.decompress(pending, limit)
        out.extend(piece)
        if len(out) > max_bytes:
            raise ValueError(
                f"Tarball decompressed size exceeds limit ({max_bytes} bytes)"
            )
        if decomp.eof:
            break
        if hasattr(decomp, "unconsumed_tail"):
            pending = decomp.unconsumed_tail
            if not pending:
                break
        elif hasattr(decomp, "needs_input"):
            if decomp.needs_input:
                break
            pending = b""
        else:
            break


def _decompress_bounded(data: bytes, make_decomp: Any, max_bytes: int) -> bytes:
    """Stream-decompress ``data`` with an additive uncompressed-byte cap."""
    out = bytearray()
    rem = data
    while rem:
        decomp = make_decomp()
        pos = 0
        while pos < len(rem) and not decomp.eof:
            chunk = rem[pos : pos + 65536]
            pos += len(chunk)
            _drain_decompressor(decomp, chunk, out, max_bytes)
        if not decomp.eof:
            flush_fn = getattr(decomp, "flush", None)
            if callable(flush_fn):
                tail = flush_fn()
                out.extend(tail)
                if len(out) > max_bytes:
                    raise ValueError(
                        f"Tarball decompressed size exceeds limit ({max_bytes} bytes)"
                    )
            break
        nxt = decomp.unused_data + rem[pos:]
        if not nxt or len(nxt) >= len(rem):
            break
        rem = nxt
    return bytes(out)


def _open_bounded_tar(tar_bytes: bytes) -> tarfile.TarFile:
    """Bound uncompressed payload before constructing the TarFile reader."""
    if tar_bytes[:2] == b"\x1f\x8b":
        raw_tar = _decompress_bounded(
            tar_bytes,
            lambda: zlib.decompressobj(16 + zlib.MAX_WBITS),
            MAX_TARBALL_UNCOMPRESSED_BYTES,
        )
    elif tar_bytes[:3] == b"BZh":
        raw_tar = _decompress_bounded(
            tar_bytes, bz2.BZ2Decompressor, MAX_TARBALL_UNCOMPRESSED_BYTES
        )
    elif tar_bytes[:6] == b"\xfd7zXZ\x00":
        raw_tar = _decompress_bounded(
            tar_bytes, lzma.LZMADecompressor, MAX_TARBALL_UNCOMPRESSED_BYTES
        )
    else:
        if len(tar_bytes) > MAX_TARBALL_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"Tarball decompressed size exceeds limit ({MAX_TARBALL_UNCOMPRESSED_BYTES} bytes)"
            )
        raw_tar = tar_bytes
    return tarfile.open(fileobj=io.BytesIO(raw_tar), mode="r:")


def _validate_tarball_stream(
    tar_bytes: bytes, preferred_subdir: str | None = None
) -> tuple[tarfile.TarFile, list[tuple[tarfile.TarInfo, PurePosixPath]]]:
    tf = _open_bounded_tar(tar_bytes)
    try:
        raw_members: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
        count = 0
        while (member := tf.next()) is not None:
            count += 1
            if count > MAX_TARBALL_MEMBERS:
                raise ValueError(
                    f"Tarball exceeds maximum member count ({MAX_TARBALL_MEMBERS})"
                )
            pure = _validate_tar_member(member)
            if pure is not None:
                raw_members.append((member, pure))
        strip_prefix = _select_strip_prefix(raw_members, preferred_subdir)
        normalized: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
        for member, pure in raw_members:
            if strip_prefix and pure.parts and pure.parts[0] == strip_prefix:
                rest = pure.parts[1:]
                rel = PurePosixPath(*rest) if rest else PurePosixPath(".")
            else:
                rel = pure
            normalized.append((member, rel))
        return tf, normalized
    except Exception:
        tf.close()
        raise


def _collect_script_files(skill_dir: Path) -> list[str]:
    scripts_dir = skill_dir / "scripts"
    if not scripts_dir.is_dir():
        return []
    found: list[str] = []
    for root, dirs, files in os.walk(scripts_dir, followlinks=False):
        dirs.sort()
        files.sort()
        root_path = Path(root)
        for fname in files:
            fpath = root_path / fname
            if fpath.is_symlink():
                raise ValueError(f"Symlink inside scripts dir: {fpath}")
            found.append(fpath.relative_to(skill_dir).as_posix())
    return sorted(found)


def _write_staged_files(
    items: list[tuple[PurePosixPath, bytes]],
    *,
    skill_name: str,
    staging_dir: Path,
    max_files: int,
    max_bytes: int,
) -> tuple[Path, list[str]]:
    validate_skill_name(skill_name)
    if len(items) > max_files:
        raise ValueError(f"Skill exceeds file count limit ({max_files})")
    total_bytes = sum(len(data) for _p, data in items)
    if total_bytes > max_bytes:
        raise ValueError(f"Skill exceeds unpacked size limit ({max_bytes} bytes)")

    target_dir = staging_dir / skill_name
    target_dir.mkdir(parents=True, exist_ok=True)
    for rel, data in items:
        if (
            rel == PurePosixPath(".")
            or ".." in rel.parts
            or rel.name.lower() == ".gitmodules"
        ):
            raise ValueError(f"Illegal skill relative file path: {rel}")
        dest = target_dir / Path(*rel.parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    Skill.from_file(target_dir, strict=True)
    scripts = _collect_script_files(target_dir)
    return target_dir, scripts


def extract_tarball_subdir_safe(
    tar_bytes: bytes,
    *,
    subdir: str,
    skill_name: str,
    staging_dir: Path,
    max_files: int = MAX_SKILL_FILES,
    max_bytes: int = MAX_SKILL_BYTES,
) -> tuple[Path, list[str]]:
    """Deny-first extraction of one skill subdir from tarball bytes into staging_dir."""
    norm_sub = (
        PurePosixPath(".")
        if subdir in ("", ".", "./")
        else _normalize_rel_posix(subdir)
    )
    tf, members = _validate_tarball_stream(tar_bytes, preferred_subdir=str(norm_sub))
    try:
        collected: list[tuple[PurePosixPath, bytes]] = []
        running_bytes = 0
        for member, rel in members:
            inner = _matches_subdir(rel, norm_sub)
            if inner is None or inner == PurePosixPath(".") or not member.isreg():
                continue
            if len(collected) >= max_files:
                raise ValueError(f"Skill exceeds file count limit ({max_files})")
            handle = tf.extractfile(member)
            if handle is None:
                continue
            data = handle.read(max_bytes + 1)
            running_bytes += len(data)
            if running_bytes > max_bytes:
                raise ValueError(
                    f"Skill exceeds unpacked size limit ({max_bytes} bytes)"
                )
            collected.append((inner, data))
    finally:
        tf.close()
    if not collected:
        raise ValueError(f"Skill directory {subdir!r} not found in archive")
    return _write_staged_files(
        collected,
        skill_name=skill_name,
        staging_dir=staging_dir,
        max_files=max_files,
        max_bytes=max_bytes,
    )


def _refuse_symlink_dirs(
    root_path: Path, dirs: list[str], *, context: str = "in local skill dir"
) -> None:
    """Reject any symlinked subdirectories under a local or installed skill root."""
    for dname in dirs:
        if (root_path / dname).is_symlink():
            raise ValueError(f"Refusing symlink {context}: {root_path / dname}")


def _read_safe_local_skill_file(fpath: Path, fname: str) -> bytes:
    """Validate and read a regular local skill file without following symlinks."""
    if fpath.is_symlink():
        raise ValueError(f"Refusing symlink in local skill dir: {fpath}")
    st = fpath.lstat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Refusing non-regular file in local skill: {fpath}")
    if fname.lower() == ".gitmodules":
        raise ValueError("Git submodules (.gitmodules) are rejected")
    return fpath.read_bytes()


def copy_local_dir_safe(
    src_dir: Path,
    *,
    skill_name: str,
    staging_dir: Path,
    max_files: int = MAX_SKILL_FILES,
    max_bytes: int = MAX_SKILL_BYTES,
    source_root: Path | None = None,
    subdir_rel: PurePosixPath | None = None,
) -> tuple[Path, list[str]]:
    """Copy a local skill directory into staging_dir refusing symlinks, special files & bloat."""
    if source_root is not None:
        _resolve_confined_no_symlinks(source_root, subdir_rel)
    if src_dir.is_symlink() or not src_dir.is_dir():
        raise ValueError(f"Local skill source is invalid or a symlink: {src_dir}")
    collected: list[tuple[PurePosixPath, bytes]] = []
    running_bytes = 0
    for root, dirs, files in os.walk(src_dir, followlinks=False):
        dirs.sort()
        files.sort()
        root_path = Path(root)
        _refuse_symlink_dirs(root_path, dirs)
        for fname in files:
            if len(collected) >= max_files:
                raise ValueError(f"Skill exceeds file count limit ({max_files})")
            fpath = root_path / fname
            data = _read_safe_local_skill_file(fpath, fname)
            running_bytes += len(data)
            if running_bytes > max_bytes:
                raise ValueError(
                    f"Skill exceeds unpacked size limit ({max_bytes} bytes)"
                )
            rel = PurePosixPath(fpath.relative_to(src_dir).as_posix())
            collected.append((rel, data))
    if not collected:
        raise ValueError(f"Local skill directory is empty: {src_dir}")
    return _write_staged_files(
        collected,
        skill_name=skill_name,
        staging_dir=staging_dir,
        max_files=max_files,
        max_bytes=max_bytes,
    )


def compute_skill_dir_hash(skill_dir: Path) -> str:
    """Compute deterministic SHA-256 hash over sorted relative POSIX paths + bytes."""
    if skill_dir.is_symlink() or not skill_dir.is_dir():
        raise ValueError(f"Refusing symlink or missing skill dir: {skill_dir}")
    files_list: list[tuple[str, Path]] = []
    for root, dirs, files in os.walk(skill_dir, followlinks=False):
        dirs.sort()
        files.sort()
        root_path = Path(root)
        _refuse_symlink_dirs(root_path, dirs, context="dir inside skill")
        for fname in files:
            fpath = root_path / fname
            if fpath.is_symlink():
                raise ValueError(f"Refusing symlink file inside skill: {fpath}")
            st = fpath.lstat()
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(f"Refusing non-regular file inside skill: {fpath}")
            files_list.append((fpath.relative_to(skill_dir).as_posix(), fpath))
    hasher = hashlib.sha256()
    for rel, fpath in sorted(files_list, key=lambda item: item[0]):
        data = fpath.read_bytes()
        hasher.update(f"{rel}\x00{len(data)}\x00".encode("utf-8"))
        hasher.update(data)
    return f"sha256:{hasher.hexdigest()}"
