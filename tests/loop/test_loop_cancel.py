"""Pump cancel path: ack-before-join ordering (G-7-2 F-3).

Cancelling with the dual pump up must acknowledge immediately: the
pool-exit join waits out the current step (a sync tool runs to
completion), and with no pre-join line a mid-tool cancel looks exactly
like the main task finishing naturally.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

import strands_code_cli.loop.pump as pump_mod
from strands_code_cli.loop.btw import BtwContext, BtwQueue
from strands_code_cli.loop.core import _invoke_agent
from strands_code_cli.loop.pump import CANCEL_FIRST_PRESS
from strands_code_cli.policy.policy_gate import ApprovalBroker


class _SlowMain:
    """Main double ignoring cancel: one slow sync step, then done."""

    def __init__(self, order: list[str]) -> None:
        self.order = order

    def __call__(self, text: str, **kwargs: Any) -> str:
        time.sleep(0.3)  # a sync tool step runs to completion
        self.order.append("worker-done")
        return "main-result"


class TestAckBeforeJoin:
    def test_pump_cancel_ack_prints_before_join(self, monkeypatch, capsys):
        broker = ApprovalBroker()
        order: list[str] = []
        real_print_plain = pump_mod.print_plain

        def spy_print(console, text, **kwargs):
            if text == CANCEL_FIRST_PRESS:
                order.append("ack")
            return real_print_plain(console, text, **kwargs)

        monkeypatch.setattr(pump_mod, "print_plain", spy_print)
        real_poll = broker.poll
        calls = {"n": 0}

        def raising_poll(timeout: float = 0.05):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt()  # Ctrl-C lands in the dialog
            return real_poll(timeout=timeout)

        monkeypatch.setattr(broker, "poll", raising_poll)
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda question: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        with pytest.raises(KeyboardInterrupt):
            main_agent = _SlowMain(order)
            main_agent._approval_broker = broker
            _invoke_agent(main_agent, "do the thing", threading.Event(), btw=btw)
        assert order == ["ack", "worker-done"]
        assert CANCEL_FIRST_PRESS in capsys.readouterr().out


class TestBackgroundCancelAndShutdown:
    """D-08: Ctrl-C and session exit cancel background tasks and shut down agent."""

    def test_handle_turn_cancel_cancels_background_only_for_main_target(self, tmp_path):
        from strands_code_cli.loop.core import _handle_turn_cancel
        from strands_code_cli.session.session_index import SessionIndex

        calls: list[bool] = []

        class _Agent:
            messages: list = []

            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                calls.append(cancel_background_tasks)

        agent = _Agent()
        index = SessionIndex(tmp_path / "index")
        sid = index.mint()
        _handle_turn_cancel(agent, sid, index, threading.Event(), None, target="btw")
        assert calls == []
        _handle_turn_cancel(agent, sid, index, threading.Event(), None, target="main")
        assert calls == [True]

    def test_pump_interrupt_cancels_background_tasks(self, monkeypatch):
        from strands_code_cli.policy.policy_gate import ApprovalBroker

        broker = ApprovalBroker()
        real_poll = broker.poll
        calls_poll = {"n": 0}
        cancel_calls: list[bool] = []

        class _Agent:
            def __call__(self, text: str, **kwargs: Any) -> str:
                time.sleep(0.2)
                return "ok"

            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                cancel_calls.append(cancel_background_tasks)

        def raising_poll(timeout: float = 0.05):
            calls_poll["n"] += 1
            if calls_poll["n"] == 1:
                raise KeyboardInterrupt()
            return real_poll(timeout=timeout)

        monkeypatch.setattr(broker, "poll", raising_poll)
        agent = _Agent()
        agent._approval_broker = broker
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda question: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        with pytest.raises(KeyboardInterrupt):
            _invoke_agent(agent, "task", threading.Event(), btw=btw)
        assert cancel_calls == [True]

    def test_close_loop_session_cancels_background_flushes_and_shuts_down(
        self, tmp_path, monkeypatch
    ):
        from concurrent.futures import ThreadPoolExecutor

        import strands_code_cli.loop.core as loop_mod
        import strands_code_cli.loop.metrics as loop_metrics_mod
        from strands_code_cli.session.session_index import SessionIndex

        events: list[Any] = []

        class _Agent:
            messages: list = []

            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                events.append(("cancel", cancel_background_tasks))

            def shutdown(self) -> None:
                events.append("shutdown")

        monkeypatch.setattr(
            loop_metrics_mod, "explicit_save", lambda a: events.append("explicit_save")
        )
        monkeypatch.setattr(
            loop_metrics_mod, "flush_memory", lambda a: events.append("flush_memory")
        )
        index = SessionIndex(tmp_path / "index")
        sid = index.mint()
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            loop_mod._close_loop_session(
                _Agent(), btw, None, "test-model", [], pool, None, index, sid
            )
        assert events == [("cancel", True), "explicit_save", "flush_memory", "shutdown"]
        # Agents without cancel/shutdown or raising cleanup stay harmless.
        with ThreadPoolExecutor(max_workers=1) as pool:
            loop_mod._close_loop_session(
                object(), btw, None, "test-model", [], pool, None, index, sid
            )

    def test_wave5_multihop_away_tail_unary_note_and_bedrock_cache_usage(self):
        import warnings
        from types import SimpleNamespace

        import strands_code_cli.loop.history as loop_hist
        import strands_code_cli.loop.metrics as loop_metrics_mod
        from strands_code_cli.model import history as ms_hist
        from strands_code_cli.model import model_switch as ms

        # 1. Multi-hop restore G1 -> O -> B -> G2 converts B's away tail cleanly.
        g_prefix = [
            {"role": "user", "content": [{"text": "u1"}]},
            {
                "role": "assistant",
                "content": [
                    {
                        "reasoningContent": {
                            "reasoningText": {"text": "gem", "signature": "gsig"}
                        }
                    },
                    {"text": "g-ans"},
                ],
            },
        ]
        b_tail = [
            {"role": "user", "content": [{"text": "u2"}]},
            {
                "role": "assistant",
                "content": [
                    {
                        "reasoningContent": {
                            "reasoningText": {"text": "bdr-away", "signature": "bsig"}
                        }
                    },
                    {"text": "b-ans"},
                ],
            },
        ]
        rich = loop_hist.RichHistory()
        rich.messages = g_prefix
        rich.model_id = "google/gemini-2.5-pro"
        rich.length = len(g_prefix)
        rich.prefix_hash = ms_hist.canonical_prefix_hash(g_prefix)
        away_converted = ms_hist.convert_history(
            g_prefix, "google/gemini-2.5-pro", "openai/gpt-5"
        )
        agent = SimpleNamespace(
            messages=away_converted + b_tail,
            model=SimpleNamespace(
                config={"model_id": "us.anthropic.claude-sonnet-4-6"}
            ),
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            _id, reply = loop_hist.apply_model_action(
                agent,
                "google/gemini-3.8-flash",
                turn_running=False,
                current_model="bedrock/us.anthropic.claude-sonnet-4-6",
                rich=rich,
            )
        assert "thinking restored" in reply
        assert (
            agent.messages[1]["content"][0]["reasoningContent"]["reasoningText"][
                "signature"
            ]
            == "gsig"
        )
        assert "reasoningContent" not in agent.messages[3]["content"][0]
        assert agent.messages[3]["content"][0]["text"].startswith(ms.TRACE_LABEL)

        # 2. Bedrock Converse exclusive inputTokens with equal raw_in+raw_out == totalTokens adds cache.
        bdr_res = SimpleNamespace(
            metrics=SimpleNamespace(
                get_summary=lambda: {
                    "accumulated_usage": {
                        "inputTokens": 100,
                        "outputTokens": 50,
                        "totalTokens": 150,
                        "cacheReadInputTokens": 20000,
                        "cacheWriteInputTokens": 500,
                    }
                }
            )
        )
        assert loop_metrics_mod._extract_prompt_usage(
            bdr_res, "bedrock/us.anthropic.claude-sonnet-4-6", 100, 50
        ) == (20600, 20000, 500)
        # Non-Bedrock inclusive usage stays raw_in.
        assert loop_metrics_mod._extract_prompt_usage(
            bdr_res, "google/gemini-2.5-flash", 100, 50
        ) == (100, 20000, 500)

    def test_close_loop_session_runs_cleanup_when_side_pool_shutdown_interrupted(
        self, tmp_path, monkeypatch
    ):
        from concurrent.futures import Future

        import strands_code_cli.loop.core as loop_mod
        import strands_code_cli.loop.metrics as loop_metrics_mod
        from strands_code_cli.policy.policy_gate import PolicyGateHandler
        from strands_code_cli.session.session_index import SessionIndex

        events: list[Any] = []
        shutdown_waits: list[bool] = []
        gate = PolicyGateHandler()

        class _MainAgent:
            messages: list = []

            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                events.append(("main-cancel", cancel_background_tasks))

            def shutdown(self) -> None:
                events.append("main-shutdown")

        class _LiveBtwAgent:
            messages: list = []

            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                events.append(("btw-cancel", cancel_background_tasks))

            def shutdown(self) -> None:
                events.append("btw-shutdown")

        class _InterruptingPool:
            def shutdown(self, wait: bool = True) -> None:
                shutdown_waits.append(wait)
                if wait:
                    raise KeyboardInterrupt()

        class _PumpCtx:
            def __exit__(self, *args: Any) -> None:
                events.append("pump-exit")

        live_btw = _LiveBtwAgent()
        gate.bind_main_agent(_MainAgent())
        gate.register_agent(live_btw, "btw")
        live_btw._policy_gate = gate
        gate.enter_read_only(live_btw)

        monkeypatch.setattr(
            loop_metrics_mod, "explicit_save", lambda _a: events.append("explicit_save")
        )
        monkeypatch.setattr(
            loop_metrics_mod, "flush_memory", lambda _a: events.append("flush_memory")
        )
        index = SessionIndex(tmp_path / "index")
        sid = index.mint()
        broker = ApprovalBroker()
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        broker.register_cancel("btw", btw.cancel_event)
        live_future: Future = Future()
        btw.attach_live(live_btw, live_future, "still running")

        with pytest.raises(KeyboardInterrupt):
            loop_mod._close_loop_session(
                _MainAgent(),
                btw,
                broker,
                "test-model",
                [],
                _InterruptingPool(),  # type: ignore[arg-type]
                _PumpCtx(),
                index,
                sid,
            )
        assert shutdown_waits == [True, False] and btw.cancel_event.is_set()
        assert broker.cancel_for("btw") is None and not btw.has_live
        for expected in (
            "pump-exit",
            ("main-cancel", True),
            "explicit_save",
            "flush_memory",
            "main-shutdown",
            ("btw-cancel", True),
            "btw-shutdown",
        ):
            assert expected in events
        assert (
            id(live_btw) not in gate._agent_tags
            and id(live_btw) not in gate._read_only_agents
        )
        assert any(entry["id"] == sid for entry in index.list_recent())

    def test_close_loop_session_tears_down_live_btw_on_normal_exit(
        self, tmp_path, monkeypatch
    ):
        from concurrent.futures import Future, ThreadPoolExecutor

        import strands_code_cli.loop.core as loop_mod
        import strands_code_cli.loop.metrics as loop_metrics_mod
        from strands_code_cli.policy.policy_gate import PolicyGateHandler
        from strands_code_cli.session.session_index import SessionIndex

        btw_events: list[Any] = []
        gate = PolicyGateHandler()

        class _LiveBtwAgent:
            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                btw_events.append(("cancel", cancel_background_tasks))

            def shutdown(self) -> None:
                btw_events.append("shutdown")

        live_btw = _LiveBtwAgent()
        gate.bind_main_agent(object())
        gate.register_agent(live_btw, "btw")
        live_btw._policy_gate = gate
        gate.enter_read_only(live_btw)

        monkeypatch.setattr(loop_metrics_mod, "explicit_save", lambda _a: None)
        monkeypatch.setattr(loop_metrics_mod, "flush_memory", lambda _a: None)
        index = SessionIndex(tmp_path / "index")
        sid = index.mint()
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        btw.attach_live(live_btw, Future(), "live side")
        with ThreadPoolExecutor(max_workers=1) as pool:
            loop_mod._close_loop_session(
                object(), btw, None, "test-model", [], pool, None, index, sid
            )
        assert ("cancel", True) in btw_events
        assert "shutdown" in btw_events
        assert id(live_btw) not in gate._agent_tags
        assert not btw.has_live

    def test_pump_cancel_paths_cancel_btw_background_tasks(self, monkeypatch):
        from concurrent.futures import Future

        btw_calls: list[bool] = []

        class _BtwAgent:
            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                btw_calls.append(cancel_background_tasks)

        btw_agent = _BtwAgent()
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        monkeypatch.setattr(pump_mod, "_choose_cancel_targets", lambda: ("btw",))
        action, _triple = pump_mod._pump_handle_interrupt(
            btw,
            None,
            threading.Event(),
            threading.Event(),
            btw_agent,
            Future(),
            "q",
            agent=object(),
        )
        assert action == pump_mod._PUMP_RESUME
        assert btw_calls == [True]

        class _InterruptBroker:
            def unregister_cancel(self, tag: str) -> None:
                pass

        monkeypatch.setattr(
            pump_mod,
            "_poll_live",
            lambda _b: (_ for _ in ()).throw(KeyboardInterrupt()),
        )
        with pytest.raises(KeyboardInterrupt):
            pump_mod._pump_drain_side_for_cancel(
                btw, _InterruptBroker(), None, btw_agent, Future(), "q"
            )
        assert btw_calls == [True, True]

    def test_close_loop_session_closes_agent_repl_and_codeact_stint(
        self, tmp_path, monkeypatch
    ):
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace

        import strands_code_cli.loop.core as loop_mod
        import strands_code_cli.loop.metrics as loop_metrics_mod
        from strands_code_cli.policy.codeact import CodeactStint
        from strands_code_cli.policy.monty import MontyPythonInterpreter
        from strands_code_cli.session.session_index import SessionIndex

        interp = MontyPythonInterpreter()
        repl_tool = interp.get_tool()
        agent = SimpleNamespace(_python_repl_tool=repl_tool)
        interp.execute_code("main_var = 1")
        stint = CodeactStint(cwd=tmp_path)
        stint.execute_code("stint_var = 2")

        monkeypatch.setattr(loop_metrics_mod, "explicit_save", lambda _a: None)
        monkeypatch.setattr(loop_metrics_mod, "flush_memory", lambda _a: None)
        index = SessionIndex(tmp_path / "index")
        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            loop_mod._close_loop_session(
                agent,
                btw,
                None,
                "test-model",
                [],
                pool,
                None,
                index,
                index.mint(),
                stint=stint,
            )
        assert interp._session is None
        assert stint._interpreter is not None
        assert stint._interpreter._session is None

    def test_close_loop_session_exits_pump_before_side_pool_shutdown_with_btw_subagent(
        self, tmp_path, monkeypatch
    ):
        from concurrent.futures import ThreadPoolExecutor

        import strands_code_cli.loop.core as loop_mod
        import strands_code_cli.loop.metrics as loop_metrics_mod
        from strands_code_cli.policy.core import PolicyConfig, Prompt
        from strands_code_cli.policy.policy_gate import PolicyGateHandler, TurnCancelled
        from strands_code_cli.session.session_index import SessionIndex

        monkeypatch.setattr(loop_metrics_mod, "explicit_save", lambda _a: None)
        monkeypatch.setattr(loop_metrics_mod, "flush_memory", lambda _a: None)

        broker = ApprovalBroker()
        gate = PolicyGateHandler(policy_loader=PolicyConfig.load, broker=broker)
        main_agent = type("_Main", (), {"messages": []})()
        side_agent = type("_Side", (), {"messages": []})()
        child_agent = type("_Child", (), {"messages": []})()
        gate.bind_main_agent(main_agent)
        gate.register_agent(side_agent, "btw")
        gate.register_agent(child_agent, "subagent", cancel_tag="btw")

        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        broker.register_cancel("btw", btw.cancel_event)
        session_cancel = threading.Event()
        session_pump = loop_mod._enter_session_pump(broker, session_cancel)

        order: list[str] = []
        orig_exit = session_pump.__exit__

        def _spy_exit(*args: Any):
            order.append("pump-exit")
            return orig_exit(*args)

        monkeypatch.setattr(session_pump, "__exit__", _spy_exit)

        entered = threading.Event()
        side_errors: list[BaseException] = []

        def _side_worker():
            entered.set()
            try:
                gate._prompt_user(
                    "subagent",
                    "shell",
                    {"command": "echo hi"},
                    Prompt("ask"),
                    ("sig",),
                    False,
                    cancel_tag=gate.cancel_tag_for(child_agent),
                )
            except BaseException as exc:  # noqa: BLE001
                side_errors.append(exc)

        pool = ThreadPoolExecutor(max_workers=1)
        orig_shutdown = pool.shutdown

        def _spy_shutdown(*args: Any, **kwargs: Any):
            order.append("pool-shutdown")
            return orig_shutdown(*args, **kwargs)

        monkeypatch.setattr(pool, "shutdown", _spy_shutdown)

        fut = pool.submit(_side_worker)
        btw.attach_live(side_agent, fut, "still running")
        assert entered.wait(timeout=1.0)
        # Allow worker thread to enter broker.request before closing session.
        for _ in range(40):
            if broker.has_pending:
                break
            time.sleep(0.01)

        index = SessionIndex(tmp_path / "index")
        sid = index.mint()
        close_done = threading.Event()
        close_exc: list[BaseException] = []

        def _run_close():
            try:
                loop_mod._close_loop_session(
                    main_agent,
                    btw,
                    broker,
                    "test-model",
                    [],
                    pool,
                    session_pump,
                    index,
                    sid,
                    session_cancel=session_cancel,
                )
            except BaseException as exc:  # noqa: BLE001
                close_exc.append(exc)
            finally:
                close_done.set()

        closer = threading.Thread(target=_run_close, daemon=True)
        closer.start()
        assert close_done.wait(timeout=2.0), "deadlocked in _close_loop_session"
        assert not close_exc
        assert order.index("pump-exit") < order.index("pool-shutdown")
        assert session_cancel.is_set()
        assert len(side_errors) == 1 and isinstance(side_errors[0], TurnCancelled)

    def test_single_worker_interrupt_clears_stale_cancel_targets_and_pump_clears_both_running(
        self, tmp_path, monkeypatch
    ):
        from concurrent.futures import Future, ThreadPoolExecutor

        import strands_code_cli.loop.core as loop_mod
        from strands_code_cli.memory.memory_modes import InitState, ReviseState
        from strands_code_cli.session.session_index import SessionIndex

        btw = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
            cancel_targets=("btw",),
        )
        cancel_event = threading.Event()
        both_running = threading.Event()
        both_running.set()
        action, _ = pump_mod._pump_handle_interrupt(
            btw,
            None,
            cancel_event,
            both_running,
            None,
            None,
            None,
            agent=object(),
        )
        assert action == pump_mod._PUMP_RAISE
        assert btw.cancel_targets == ()
        assert cancel_event.is_set()

        index = SessionIndex(tmp_path / "idx")
        sid = index.mint()
        btw_evt_before = btw.cancel_event.is_set()
        main_evt = threading.Event()
        loop_mod._handle_turn_cancel_path(
            object(),
            sid,
            index,
            main_evt,
            btw,
            None,
            ReviseState(),
            InitState(),
        )
        assert main_evt.is_set()
        assert btw.cancel_event.is_set() == btw_evt_before

        # _pump_parallel clears both_running when main completes while btw outlives.
        live_fut: Future = Future()
        btw2 = BtwContext(
            spawn_queue=BtwQueue(),
            build=lambda q: (None, []),
            cancel_event=threading.Event(),
            pending=[],
        )
        btw2.attach_live(object(), live_fut, "slow side")
        both2 = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as side_pool:
            res = pump_mod._invoke_parallel(
                lambda text, **kw: "main-done",
                "hi",
                {},
                btw2,
                None,
                threading.Event(),
                both_running=both2,
                side_pool=side_pool,
            )
        assert res == "main-done"
        assert not both2.is_set()

    def test_invoke_single_worker_sets_cancel_event_on_keyboard_interrupt(
        self, monkeypatch
    ):
        import strands_code_cli.loop.core as loop_mod

        broker = ApprovalBroker()
        cancel_calls: list[bool] = []

        class _SingleAgent:
            def cancel(self, *, cancel_background_tasks: bool = False) -> None:
                cancel_calls.append(cancel_background_tasks)

            def __call__(self, text: str, **kwargs: Any) -> str:
                time.sleep(0.15)
                return "done"

        monkeypatch.setattr(
            loop_mod,
            "_poll_live",
            lambda _b: (_ for _ in ()).throw(KeyboardInterrupt()),
        )
        cancel_event = threading.Event()
        with pytest.raises(KeyboardInterrupt):
            loop_mod._invoke_single_worker(
                _SingleAgent(), "revise", {}, broker, cancel_event
            )
        assert cancel_event.is_set()
        assert cancel_calls == [True]
