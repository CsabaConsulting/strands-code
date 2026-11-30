"""Session index round-trips: mint, recency, rename, auto-title (D-03/D-04)."""

from __future__ import annotations

import json
import uuid

import pytest

from strands_code_cli.session.session_index import SessionIndex


def _fresh_index(tmp_path):
    return SessionIndex(tmp_path / "index")


# ---------------------------------------------------------------------------
# Mint + recency ordering
# ---------------------------------------------------------------------------


class TestMintAndRecency:
    def test_mint_returns_uuid_with_untitled_entry(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        uuid.UUID(sid)
        (entry,) = index.list_recent()
        assert entry["id"] == sid
        assert entry["title"] == "untitled"

    def test_recent_order_follows_updated_at(self, tmp_path):
        index = _fresh_index(tmp_path)
        first = index.mint()
        second = index.mint()
        assert [e["id"] for e in index.list_recent()] == [second, first]
        index.ensure(first)  # bump first to most recent
        assert [e["id"] for e in index.list_recent()] == [first, second]

    def test_ensure_registers_unknown_id(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = str(uuid.uuid4())
        entry = index.ensure(sid)
        assert entry["id"] == sid
        assert entry["title"] == "untitled"


# ---------------------------------------------------------------------------
# Rename (D-03, T-02-01)
# ---------------------------------------------------------------------------


class TestRename:
    def test_rename_persists(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        entry = index.rename(sid, "Atlas Project")
        assert entry["title"] == "Atlas Project"
        assert (
            SessionIndex(tmp_path / "index").list_recent()[0]["title"]
            == "Atlas Project"
        )

    def test_rename_unknown_id_raises_key_error(self, tmp_path):
        with pytest.raises(KeyError):
            _fresh_index(tmp_path).rename(str(uuid.uuid4()), "Nope")

    @pytest.mark.parametrize("bad", ["", "   ", "a/b", "a\\b", "nul\x00byte"])
    def test_rename_rejects_bad_titles(self, tmp_path, bad):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        with pytest.raises(ValueError):
            index.rename(sid, bad)
        assert index.list_recent()[0]["title"] == "untitled"

    def test_rename_caps_length(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        entry = index.rename(sid, "x" * 200)
        assert len(entry["title"]) <= 120

    def test_titles_live_only_in_sidecar_json(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        index.rename(sid, "Sidecar Only")
        root = tmp_path / "index"
        raw = (root / "index.json").read_text(encoding="utf-8")
        assert "Sidecar Only" in json.loads(raw)[sid]["title"]
        assert not (root / "Sidecar Only").exists()

    def test_dispatch_rename_separator_rejected_without_agent_turn(self, tmp_path):
        from strands_code_cli.dispatch.core import dispatch

        index = _fresh_index(tmp_path)
        sid = index.mint()
        action, message = dispatch("/rename a/b", session_id=sid, index=index)
        assert action == "reply"
        assert "Cannot rename" in message
        assert index.list_recent()[0]["title"] == "untitled"


# ---------------------------------------------------------------------------
# Auto-title lifecycle (D-04)
# ---------------------------------------------------------------------------


class TestAutoTitle:
    def test_update_title_fills_untitled_once(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        entry = index.update_title(sid, "generated words here")
        assert entry["title"] == "generated words here"

    def test_update_title_never_overwrites_manual_rename(self, tmp_path):
        index = _fresh_index(tmp_path)
        sid = index.mint()
        index.rename(sid, "My Title")
        entry = index.update_title(sid, "model generated words")
        assert entry["title"] == "My Title"

    def test_update_title_unknown_id_raises_key_error(self, tmp_path):
        with pytest.raises(KeyError):
            _fresh_index(tmp_path).update_title(str(uuid.uuid4()), "Nope")

    def test_loop_auto_title_respects_manual_rename(self, tmp_path):
        from types import SimpleNamespace

        from strands_code_cli.loop.metrics import _maybe_auto_title

        class _Model:
            def generate(self, prompt: str) -> str:
                assert prompt
                return "model generated words"

        index = _fresh_index(tmp_path)
        sid = index.mint()
        index.rename(sid, "My Title")
        _maybe_auto_title(SimpleNamespace(model=_Model()), sid, index, "first question")
        assert index.list_recent()[0]["title"] == "My Title"


# ---------------------------------------------------------------------------
# Fail-soft reads (T-02-02)
# ---------------------------------------------------------------------------


class TestFailSoftReads:
    def test_missing_index_reads_as_empty(self, tmp_path):
        assert _fresh_index(tmp_path).list_recent() == []

    def test_corrupt_index_reads_as_empty_without_raising(self, tmp_path):
        root = tmp_path / "index"
        root.mkdir()
        (root / "index.json").write_text("{not valid json", encoding="utf-8")
        assert SessionIndex(root).list_recent() == []

    def test_non_dict_payload_reads_as_empty(self, tmp_path):
        root = tmp_path / "index"
        root.mkdir()
        (root / "index.json").write_text("[1, 2]", encoding="utf-8")
        assert SessionIndex(root).list_recent() == []

    def test_pre_flag_entries_default_to_auto_titlable(self, tmp_path):
        root = tmp_path / "index"
        root.mkdir()
        sid = str(uuid.uuid4())
        (root / "index.json").write_text(
            json.dumps({sid: {"title": "old", "created_at": "t", "updated_at": "t"}}),
            encoding="utf-8",
        )
        index = SessionIndex(root)
        assert index.update_title(sid, "new words")["title"] == "new words"

    def test_wave5_set_model_and_model_of_roundtrip(self, tmp_path):
        index = SessionIndex(tmp_path / "index")
        sid = index.mint("demo")
        assert index.model_of(sid) is None
        index.set_model(sid, "anthropic/claude-sonnet-5-5")
        reloaded = SessionIndex(tmp_path / "index")
        assert reloaded.model_of(sid) == "anthropic/claude-sonnet-5-5"
        reloaded.set_model(sid, "   ")
        assert reloaded.model_of(sid) == "anthropic/claude-sonnet-5-5"
        assert reloaded.model_of("missing-id") is None


class TestSess02ConcurrencyAndSortResilience:
    def test_interleaved_instances_preserve_all_mutations(self, tmp_path):
        root = tmp_path / "index"
        idx_a = SessionIndex(root)
        idx_b = SessionIndex(root)

        sid_a = idx_a.mint("Session A")
        sid_b = idx_b.mint("Session B")
        assert {e["id"] for e in idx_a.list_recent()} == {sid_a, sid_b}
        assert {e["id"] for e in idx_b.list_recent()} == {sid_a, sid_b}

        idx_a.rename(sid_a, "Renamed A")
        idx_b.set_model(sid_b, "openai/gpt-5")
        idx_a.update_title(sid_b, "Auto B")
        sid_c = str(uuid.uuid4())
        idx_b.ensure(sid_c)
        assert idx_a.forget(sid_c) is True

        fresh = SessionIndex(root)
        by_id = {e["id"]: e for e in fresh.list_recent()}
        assert set(by_id) == {sid_a, sid_b}
        assert by_id[sid_a]["title"] == "Renamed A"
        assert by_id[sid_b]["title"] == "Auto B"
        assert fresh.model_of(sid_b) == "openai/gpt-5"

    def test_threaded_concurrent_mutations_lose_zero_entries(self, tmp_path):
        from concurrent.futures import ThreadPoolExecutor

        root = tmp_path / "index"

        def _worker(worker_id: int) -> str:
            idx = SessionIndex(root)
            sid = idx.mint(f"w-{worker_id}")
            idx.ensure(sid)
            idx.set_model(sid, f"anthropic/model-{worker_id}")
            idx.update_title(sid, f"title-{worker_id}")
            if worker_id % 2 == 0:
                idx.rename(sid, f"manual-{worker_id}")
            return sid

        with ThreadPoolExecutor(max_workers=6) as pool:
            sids = list(pool.map(_worker, range(12)))

        payload = json.loads((root / "index.json").read_text(encoding="utf-8"))
        assert set(payload) == set(sids)
        for worker_id, sid in enumerate(sids):
            assert payload[sid]["model"] == f"anthropic/model-{worker_id}"
            expected_title = (
                f"manual-{worker_id}" if worker_id % 2 == 0 else f"title-{worker_id}"
            )
            assert payload[sid]["title"] == expected_title

    def test_lock_file_mode_symlink_refusal_and_non_posix_fallback(
        self, tmp_path, monkeypatch
    ):
        import stat

        from strands_code_cli.session import session_index

        root = tmp_path / "index"
        idx = SessionIndex(root)
        sid = idx.mint("first")
        lock_path = root / "index.lock"
        assert lock_path.exists()
        assert stat.S_IMODE(lock_path.stat().st_mode) == 0o600

        # Non-POSIX fallback (fcntl is None)
        monkeypatch.setattr(session_index, "fcntl", None)
        sid2 = idx.mint("non-posix")
        idx.rename(sid2, "Renamed Non-POSIX")
        idx.set_model(sid2, "bedrock/claude")
        assert idx.model_of(sid2) == "bedrock/claude"

        # Symlinked index.lock must be refused fail-loud without touching target
        monkeypatch.undo()
        victim = tmp_path / "victim.txt"
        victim.write_text("untouched", encoding="utf-8")
        lock_path.unlink()
        lock_path.symlink_to(victim)
        with pytest.raises(ValueError, match="symlink"):
            idx.mint("should-fail")
        with pytest.raises(ValueError, match="symlink"):
            idx.rename(sid, "should-fail")
        with pytest.raises(ValueError, match="symlink"):
            idx.set_model(sid, "openai/x")
        assert victim.read_text(encoding="utf-8") == "untouched"

    def test_list_recent_tolerates_non_string_updated_at(self, tmp_path):
        root = tmp_path / "index"
        root.mkdir()
        (root / "index.json").write_text(
            json.dumps(
                {
                    "bad-null": {"title": "n", "updated_at": None},
                    "bad-int": {"title": "i", "updated_at": 12345},
                    "bad-list": {"title": "l", "updated_at": ["bad"]},
                    "missing": {"title": "m"},
                    "older": {"title": "o", "updated_at": "2026-11-29T01:00:00+00:00"},
                    "newer": {"title": "y", "updated_at": "2026-11-30T01:00:00+00:00"},
                }
            ),
            encoding="utf-8",
        )
        recent = SessionIndex(root).list_recent()
        ids = [entry["id"] for entry in recent]
        assert ids[:2] == ["newer", "older"]
        assert set(ids[2:]) == {"bad-null", "bad-int", "bad-list", "missing"}

    def test_nyquist_forget_unknown_and_idempotent_set_model(self, tmp_path):
        idx = SessionIndex(tmp_path / "index")
        sid = idx.mint("s1")
        assert idx.forget("unknown-id") is False
        idx.set_model(sid, "anthropic/claude-sonnet-4-5")
        idx.set_model(sid, "anthropic/claude-sonnet-4-5")
        assert idx.model_of(sid) == "anthropic/claude-sonnet-4-5"
