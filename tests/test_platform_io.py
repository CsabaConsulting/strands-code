"""Wave 0 tests for shared atomic persistence and symlink refusal (`platform_io.py`)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from strands_code_cli.platform_io import (
    atomic_write_text,
    ensure_private_dir,
    refuse_symlink,
)


class TestPlatformIo:
    def test_refuse_symlink_target_and_ancestors(self, tmp_path):
        real_dir = tmp_path / "real_dir"
        real_dir.mkdir()
        real_file = real_dir / "file.txt"
        real_file.write_text("ok", encoding="utf-8")

        sym_file = tmp_path / "link.txt"
        sym_file.symlink_to(real_file)
        with pytest.raises(ValueError, match=r"Refusing symlink target:"):
            refuse_symlink(sym_file, "target")

        sym_parent = tmp_path / "sym_parent"
        sym_parent.symlink_to(real_dir)
        with pytest.raises(ValueError, match=r"Refusing symlink parent for cfg:"):
            refuse_symlink(sym_parent / "cfg.yaml", "cfg", max_ancestors=1)

        with pytest.raises(ValueError, match=r"Refusing symlink parent for nested:"):
            refuse_symlink(sym_parent / "sub" / "cfg.yaml", "nested", max_ancestors=2)

        # Stopping at refused roots (/tmp, /) never errors on clean tmp_path children.
        refuse_symlink(tmp_path / "clean" / "file.txt", "clean", max_ancestors=10)

    def test_ensure_private_dir_refuses_symlinks_and_sets_0700(self, tmp_path):
        target = tmp_path / "real"
        target.mkdir()
        sym_dir = tmp_path / "sym_dir"
        sym_dir.symlink_to(target)
        with pytest.raises(ValueError, match="Refusing symlink"):
            ensure_private_dir(sym_dir, "priv")
        with pytest.raises(ValueError, match="Refusing symlink parent"):
            ensure_private_dir(sym_dir / "nested", "nested", max_ancestors=1)

        priv = tmp_path / "a" / "b"
        out = ensure_private_dir(priv, "priv")
        assert out == Path(os.path.realpath(priv))
        assert stat.S_IMODE(os.stat(priv).st_mode) == 0o700

    def test_atomic_write_private_0600_immune_to_stale_tmp_symlink_and_cleans_up(
        self, tmp_path, monkeypatch
    ):
        cfg_dir = tmp_path / "cfg"
        cfg_dir.mkdir()
        victim = tmp_path / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        (cfg_dir / "settings.yaml.tmp").symlink_to(victim)

        target = cfg_dir / "settings.yaml"
        out = atomic_write_text(target, "model: test\n", mode=0o600, dir_mode=0o700)
        assert out == target
        assert target.read_text(encoding="utf-8") == "model: test\n"
        assert victim.read_text(encoding="utf-8") == "keep"
        assert stat.S_IMODE(os.stat(cfg_dir).st_mode) == 0o700
        assert stat.S_IMODE(os.stat(target).st_mode) == 0o600

        # Error during os.replace removes mkstemp temp file cleanly.
        err_dir = tmp_path / "err_dir"
        err_dir.mkdir()

        def _boom(*_args, **_kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(os, "replace", _boom)
        with pytest.raises(OSError, match="disk full"):
            atomic_write_text(err_dir / "out.txt", "abc", mode=0o600)
        assert list(err_dir.iterdir()) == []

    def test_atomic_write_mode_none_uses_umask_without_calling_os_umask(
        self, tmp_path, monkeypatch
    ):
        repo = tmp_path / "repo"
        repo.mkdir()
        os.chmod(repo, 0o755)

        def _forbid_umask(*_args, **_kwargs):
            raise AssertionError("atomic_write_text must never call os.umask()")

        monkeypatch.setattr(os, "umask", _forbid_umask)
        target = repo / "STRANDS.md"
        atomic_write_text(target, "# Repo\n", mode=None, dir_mode=None)

        file_mode = stat.S_IMODE(os.stat(target).st_mode)
        dir_mode = stat.S_IMODE(os.stat(repo).st_mode)
        assert file_mode != 0o600
        assert file_mode & stat.S_IRUSR
        assert file_mode & stat.S_IRGRP or file_mode & stat.S_IROTH
        assert dir_mode == 0o755

    def test_nyquist_umask_fallback_and_roots_edge_cases(self, tmp_path, monkeypatch):
        from strands_code_cli.platform_io import (
            _read_process_umask,
            refuse_symlink_under_roots,
        )

        orig_read = Path.read_text

        def _missing_umask(self: Path, *args, **kwargs):
            if self == Path("/proc/self/status"):
                return "Name:\tpython\n"
            return orig_read(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", _missing_umask)
        assert _read_process_umask() == 0o022

        def _failing_proc(self: Path, *args, **kwargs):
            if self == Path("/proc/self/status"):
                raise OSError("procfs unavailable")
            return orig_read(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", _failing_proc)
        assert _read_process_umask() == 0o022

        monkeypatch.setattr(
            os.path,
            "realpath",
            lambda _p: (_ for _ in ()).throw(OSError("unresolvable")),
        )
        target = Path("/tmp/sc_nyquist_orphan/leaf.txt")
        refuse_symlink_under_roots(target, (tmp_path / "other",), "orphan")

    def test_has_unsafe_chars_rejects_tabs_by_default_and_across_callers(
        self, tmp_path, monkeypatch
    ):
        from prompt_toolkit.document import Document

        from strands_code_cli.dispatch.attachments import _has_unsafe_filename_chars
        from strands_code_cli.platform_io import has_unsafe_chars
        from strands_code_cli.policy.core import _toml_rule_str
        from strands_code_cli.policy.monty import _resolve_monty_binary_path
        from strands_code_cli.routing.transports import read_env_api_key
        from strands_code_cli.ui.completer import AtFileCompleter

        assert not has_unsafe_chars("a b", allow_whitespace=True)
        assert has_unsafe_chars("a\tb", allow_whitespace=True)
        assert not has_unsafe_chars("a\tb", allow_whitespace=True, allow_tabs=True)

        monkeypatch.setenv("_TEST_TAB_KEY", "sk-evil\tinjected")
        assert read_env_api_key("_TEST_TAB_KEY") is None
        monkeypatch.setenv("_TEST_TAB_KEY", "sk-evil injected")
        assert read_env_api_key("_TEST_TAB_KEY") is None

        assert _has_unsafe_filename_chars("a\tb")
        comp = AtFileCompleter(lambda: ["a\tb.py", "clean.py"])
        assert [c.text for c in comp.get_completions(Document("@a"), None)] == [
            "@clean.py"
        ]

        tab_bin = tmp_path / "monty\tevil"
        tab_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        tab_bin.chmod(0o755)
        with pytest.raises(ValueError, match="control"):
            _resolve_monty_binary_path(str(tab_bin))

        assert _toml_rule_str("echo\thi", "command") == '"echo\\thi"'
        with pytest.raises(ValueError, match="Disallowed control character"):
            _toml_rule_str("echo\x00hi", "command")

    def test_nyquist_lazy_init_monty_shim_and_missing_dotenv(self, monkeypatch):
        import sys

        import strands_code_cli
        import strands_code_cli.policy.monty as policy_monty
        import strands_code_cli.sandbox.monty as sandbox_monty
        from strands_code_cli.entry.main import main as entry_main
        from strands_code_cli.platform_io import disable_cwd_dotenv

        assert strands_code_cli.main is entry_main
        with pytest.raises(AttributeError, match="no attribute"):
            _ = getattr(strands_code_cli, "__definitely_missing_attr__")

        for name in sandbox_monty.__all__:
            assert getattr(sandbox_monty, name) is getattr(policy_monty, name)

        monkeypatch.setitem(sys.modules, "dotenv", None)
        disable_cwd_dotenv()

    def test_refuse_symlink_under_roots_direct_child_of_symlinked_root(
        self, tmp_path, monkeypatch
    ):
        import strands_code_cli.platform_io as pio

        real_root = tmp_path / "real_root"
        real_root.mkdir()
        (real_root / "README.md").write_text("hi\n", encoding="utf-8")
        outside = tmp_path / "outside.txt"
        outside.write_text("secret\n", encoding="utf-8")
        (real_root / "leaf_link.txt").symlink_to(outside)
        (real_root / "sub_link").symlink_to(tmp_path)
        sym_root = tmp_path / "sym_root"
        sym_root.symlink_to(real_root)

        pio.refuse_symlink_under_roots(sym_root / "README.md", (sym_root,), "target")

        with pytest.raises(ValueError, match="Refusing symlink target"):
            pio.refuse_symlink_under_roots(
                sym_root / "leaf_link.txt", (sym_root,), "target"
            )
        with pytest.raises(ValueError, match="Refusing symlink parent"):
            pio.refuse_symlink_under_roots(
                sym_root / "sub_link" / "child.txt", (sym_root,), "target"
            )

        fallback_calls: list[tuple[Path | str, str, int]] = []
        orig_refuse = pio.refuse_symlink

        def _spy_refuse(path, label="path", *, max_ancestors=1):
            fallback_calls.append((path, label, max_ancestors))
            return orig_refuse(path, label, max_ancestors=max_ancestors)

        monkeypatch.setattr(pio, "refuse_symlink", _spy_refuse)
        pio.refuse_symlink_under_roots(
            Path("/root_child.txt"), (tmp_path / "other",), "root-child"
        )
        assert fallback_calls == [(Path("/root_child.txt"), "root-child", 1)]
