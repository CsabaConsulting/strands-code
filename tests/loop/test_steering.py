"""Steering hook + reader tests (LOOP-02, D-09..D-12; replay model only).

Boundaries pinned here:

- The hook cancels the *next* tool call with a redirect message and
  clears one-shot; empty mailboxes are a no-op. Nothing on this path
  invokes the agent (no re-entrancy, no ``ConcurrencyException``).
- The reader arms pending text; while ``gate_open`` is set it never
  consumes stdin, so an open approval prompt is unaffected and
  buffered lines apply at the next boundary after the prompt closes.
- Reader lifecycle is turn-owned: explicit shutdown + join leaves no
  live thread behind.
"""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

from strands.interventions.actions import Proceed

from strands_code_cli.loop.steering import (
    STEERING_NOTED,
    STREAMING_LIMIT,
    StdinGuard,
    SteeringReader,
    SteeringSlot,
    SteeringState,
    _default_on_line,
    make_steering_hook,
    mid_turn_slash_reply,
    start_steering_reader,
)
from strands_code_cli.policy.core import PolicyConfig
from strands_code_cli.policy.policy_gate import PolicyGateHandler, gate_open


def _hook_event(name="shell", uid="u1", **tool_input):
    return SimpleNamespace(
        tool_use={"name": name, "input": tool_input, "toolUseId": uid},
        cancel_tool=False,
    )


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class TestSteeringState:
    def test_bind_turn_resets(self):
        state = SteeringState()
        state.note("hello")
        state.bind_turn("turn-2")
        assert not state.has_pending()

    def test_blank_lines_ignored(self):
        state = SteeringState()
        assert state.note("   \n") is False
        assert not state.has_pending()

    def test_take_is_one_shot(self):
        state = SteeringState()
        state.note("go left")
        assert state.take() == "go left"
        assert state.take() is None


class TestSteeringHook:
    def test_redirect_message_shape(self):
        state = SteeringState()
        state.note("use sqlite")
        event = _hook_event(uid="u7")
        make_steering_hook(state)(event)
        assert event.cancel_tool.startswith("Steering redirected by user: use sqlite")
        assert "continue toward the revised goal" in event.cancel_tool
        assert "was not executed" in event.cancel_tool

    def test_hook_noop_without_pending(self):
        state = SteeringState()
        event = _hook_event()
        make_steering_hook(state)(event)
        assert event.cancel_tool is False

    def test_slot_source_delegates(self):
        slot = SteeringSlot()
        state = SteeringState()
        slot.state = state
        state.note("pivot")
        event = _hook_event(uid="u3")
        make_steering_hook(slot)(event)
        assert "pivot" in event.cancel_tool


class TestArmedSkipPrompt:
    def test_redirected_boundary_skips_prompt_then_normal(self, monkeypatch):
        import asyncio

        from strands.interventions.actions import Deny as HitlDeny

        handler = PolicyGateHandler(policy_loader=lambda: PolicyConfig())
        slot = SteeringSlot()
        state = SteeringState()
        slot.state = state
        state.note("steer me")
        steered = _hook_event(uid="u5", command="x")
        make_steering_hook(slot)(steered)

        monkeypatch.setattr("builtins.input", lambda *args: "n")
        steered.agent = None
        first = asyncio.run(handler.before_tool_call(steered))
        assert isinstance(first, Proceed)
        assert first.reason == "steering-redirected"
        # Next unsteered call prompts normally again.
        unsteered = _hook_event(uid="u6", command="x")
        unsteered.agent = None
        second = asyncio.run(handler.before_tool_call(unsteered))
        assert isinstance(second, HitlDeny)


class _PipeStdin:
    """Minimal stdin double exposing a real fd for the select+read loop."""

    def __init__(self, fd: int) -> None:
        self._fd = fd

    def fileno(self) -> int:
        return self._fd


class TestSteeringReader:
    def test_capture_arms_pending_and_echoes(self):
        received: list[str] = []
        state = SteeringState()
        gate = StdinGuard()
        read_fd, write_fd = os.pipe()
        try:
            reader = start_steering_reader(
                state, gate, stdin=_PipeStdin(read_fd), on_line=received.append
            )
            os.write(write_fd, b"use poetry instead\n")
            assert _wait_for(state.has_pending)
            assert state.take() == "use poetry instead"
            assert received == ["use poetry instead"]
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)

    def test_model_mid_turn_refused_never_armed(self):
        from strands_code_cli.model.model_switch import MODEL_REFUSAL

        steered: list[str] = []
        refused: list[tuple[str, str]] = []
        state = SteeringState()
        gate = StdinGuard()
        read_fd, write_fd = os.pipe()
        try:
            reader = start_steering_reader(
                state,
                gate,
                stdin=_PipeStdin(read_fd),
                on_line=steered.append,
                on_refusal=lambda line, reply: refused.append((line, reply)),
            )
            os.write(write_fd, b"/model\n")
            assert _wait_for(lambda: len(refused) == 1)
            assert refused == [("/model", MODEL_REFUSAL)]
            assert not state.has_pending()
            assert steered == []
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)

    def test_other_slash_refused_prose_still_steers(self):
        steered: list[str] = []
        refused: list[tuple[str, str]] = []
        state = SteeringState()
        gate = StdinGuard()
        read_fd, write_fd = os.pipe()
        try:
            reader = start_steering_reader(
                state,
                gate,
                stdin=_PipeStdin(read_fd),
                on_line=steered.append,
                on_refusal=lambda line, reply: refused.append((line, reply)),
            )
            os.write(write_fd, b"/cost\nuse poetry instead\n")
            assert _wait_for(lambda: len(refused) == 1 and state.has_pending())
            assert refused[0][0] == "/cost"
            assert "idle prompt" in refused[0][1]
            assert state.take() == "use poetry instead"
            assert steered == ["use poetry instead"]
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)


class TestMidTurnSlashReply:
    def test_model_forms_reuse_loop_refusal(self):
        from strands_code_cli.model.model_switch import MODEL_REFUSAL

        for text in ("/model", "  /model us.x  ", "/MODEL"):
            assert mid_turn_slash_reply(text) == MODEL_REFUSAL
        assert mid_turn_slash_reply("/models") == (
            "/models applies at the idle prompt — wait for the turn to finish."
        )

    def test_other_commands_generic_idle_only(self):
        assert mid_turn_slash_reply("/cost") == (
            "/cost applies at the idle prompt — wait for the turn to finish."
        )
        assert mid_turn_slash_reply("/frobnicate now").startswith("/frobnicate ")

    def test_prose_and_blank_are_not_commands(self):
        assert mid_turn_slash_reply("use poetry instead") is None
        assert mid_turn_slash_reply("") is None
        assert mid_turn_slash_reply("   ") is None
        assert mid_turn_slash_reply("a/b test") is None

    def test_gate_open_buffers_without_arming(self):
        received: list[str] = []
        state = SteeringState()
        gate = StdinGuard()
        gate.set()  # approval prompt open
        read_fd, write_fd = os.pipe()
        try:
            reader = start_steering_reader(
                state, gate, stdin=_PipeStdin(read_fd), on_line=received.append
            )
            os.write(write_fd, b"steer during prompt\n")
            time.sleep(0.3)
            # Untouched while the prompt is open: no pending, no echo.
            assert not state.has_pending()
            assert received == []
            gate.clear()  # prompt closed: buffered line applies next boundary
            assert _wait_for(state.has_pending)
            assert state.take() == "steer during prompt"
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)

    def test_gate_set_after_select_never_steals(self, monkeypatch):
        # The select→read race: flag set after select returns but before
        # os.read must still skip the read, or the y/n answer is stolen.
        import select as select_module

        received: list[str] = []
        state = SteeringState()
        gate = StdinGuard()
        read_fd, write_fd = os.pipe()
        real_select = select_module.select

        selected = threading.Event()
        release = threading.Event()
        fired: list[bool] = []

        def choreographed(read, write, exc, timeout=None):
            ready, _, _ = real_select(read, write, exc, 0)
            if ready and not fired:
                # select fired with data present: hold the reader here so
                # the main thread can open the gate before os.read runs.
                fired.append(True)
                selected.set()
                release.wait(5)
            return (ready, [], [])

        monkeypatch.setattr(select_module, "select", choreographed)
        try:
            reader = start_steering_reader(
                state, gate, stdin=_PipeStdin(read_fd), on_line=received.append
            )
            os.write(write_fd, b"y\n")
            assert selected.wait(5)  # reader parked between select and read
            gate.set()  # gate opens in the race window
            release.set()
            time.sleep(0.3)
            assert not state.has_pending()  # never stolen mid-prompt
            assert received == []
            gate.clear()  # prompt closed: buffered answer applies next
            assert _wait_for(state.has_pending)
            assert state.take() == "y"
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)

    def test_gate_open_leaves_approval_unaffected(self, monkeypatch):
        # While gate_open is set, PolicyGateHandler still prompts normally
        # — the reader never diverts the y/n answer.
        import asyncio

        from strands.interventions.actions import Deny as HitlDeny

        handler = PolicyGateHandler(policy_loader=lambda: PolicyConfig())
        prompts: list[str] = []
        monkeypatch.setattr(
            "builtins.input", lambda *args: (prompts.append("ask"), "n")[1]
        )

        gate_open.set()
        try:
            event = SimpleNamespace(
                agent=None,
                tool_use={
                    "name": "shell",
                    "input": {"command": "make test"},
                    "toolUseId": "u1",
                },
            )
            result = asyncio.run(handler.before_tool_call(event))
            assert isinstance(result, HitlDeny)
            assert prompts == ["ask"]
        finally:
            gate_open.clear()

    def test_stop_joins_without_input(self):
        state = SteeringState()
        gate = StdinGuard()
        read_fd, write_fd = os.pipe()
        try:
            reader = start_steering_reader(state, gate, stdin=_PipeStdin(read_fd))
            assert isinstance(reader, SteeringReader)
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)

    def test_default_echo_names_next_step(self, capsys):
        _default_on_line("pivot to sqlite")
        out = capsys.readouterr().out
        assert STEERING_NOTED in out
        assert "pivot to sqlite" in out

    def test_streaming_limit_named(self):
        assert "next step" in STREAMING_LIMIT


class TestFdModeInvariant:
    """The reader MUST NEVER change the shared stdin fd mode.

    Flipping the shared fd nonblocking parked the reader in os.read
    when the gate toggled the mode back mid-turn (worker thread, immune
    to signals), and the parked reader then ate the next prompt's input
    — a dead terminal requiring kill. select-then-read needs no flip.
    """

    def test_reader_preserves_blocking_mode(self):
        read_fd, write_fd = os.pipe()
        try:
            assert os.get_blocking(read_fd) is True
            state = SteeringState()
            gate = StdinGuard()
            reader = start_steering_reader(state, gate, stdin=_PipeStdin(read_fd))
            os.write(write_fd, b"steer me\n")
            assert _wait_for(state.has_pending)
            assert state.take() == "steer me"
            # Gate opens mid-turn (approval prompt): mode must not move.
            gate.set()
            os.write(write_fd, b"y\n")
            time.sleep(0.3)
            assert not state.has_pending()
            gate.clear()
            reader.stop()
            assert not reader.alive
            assert os.get_blocking(read_fd) is True
        finally:
            os.close(write_fd)
            os.close(read_fd)


class TestStdinGuard:
    """Reentrant guard unit: overlapping holders compose (G-7-1-R2b)."""

    def test_two_holders_one_release_stays_held(self):
        guard = StdinGuard()
        guard.set()  # holder A: first dialog
        guard.set()  # holder B: overlapping dialog
        assert guard.held()
        guard.clear()  # A releases while B still runs
        assert guard.held()
        assert guard.is_set()
        guard.clear()  # B releases: the parked reader wakes
        assert not guard.held()
        assert not guard.is_set()

    def test_hold_releases_on_error(self):
        guard = StdinGuard()
        try:
            with guard.hold():
                assert guard.held()
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        else:
            raise AssertionError("hold must not swallow the error")
        assert not guard.held()

    def test_nested_hold_balances(self):
        guard = StdinGuard()
        with guard.hold():  # chooser-side hold
            with guard.hold():  # choke-point acquire inside radio_choice
                assert guard.held()
            assert guard.held()
        assert not guard.held()

    def test_stray_clear_still_clears(self):
        guard = StdinGuard()
        guard.clear()  # unbalanced: Event-compatible, never negative
        assert not guard.held()
        guard.set()
        assert guard.held()

    def test_singleton_shared_by_gate_chooser_and_dialog(self):
        import strands_code_cli.loop.core as loop_module
        import strands_code_cli.loop.pump as pump_module
        import strands_code_cli.ui.choice as choice_module
        from strands_code_cli.ui.stdin_guard import stdin_guard

        assert gate_open is stdin_guard
        assert loop_module.gate_open is stdin_guard
        assert pump_module.gate_open is stdin_guard
        assert choice_module.stdin_guard is stdin_guard


class TestGuardOverlap:
    """Reader-vs-dialog: bytes survive a held window, overlaps included."""

    def test_overlap_release_keeps_bytes_buffered(self):
        received: list[str] = []
        state = SteeringState()
        guard = StdinGuard()
        read_fd, write_fd = os.pipe()
        try:
            reader = start_steering_reader(
                state, guard, stdin=_PipeStdin(read_fd), on_line=received.append
            )
            guard.set()  # holder A: first dialog opens
            guard.set()  # holder B: overlapping dialog opens
            os.write(write_fd, b"steer during dialogs\n")
            time.sleep(0.3)
            guard.clear()  # A releases while B still holds
            assert guard.held()
            time.sleep(0.3)
            assert not state.has_pending()  # untouched across the overlap
            assert received == []
            guard.clear()  # B releases: the buffered line applies next
            assert _wait_for(state.has_pending)
            assert state.take() == "steer during dialogs"
            reader.stop()
            assert not reader.alive
        finally:
            os.close(write_fd)
            os.close(read_fd)
