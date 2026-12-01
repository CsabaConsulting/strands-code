"""Custom CLI subagent wrapper: live model, REPL isolation, hooks & gate (D-08)."""

from __future__ import annotations

import importlib
import uuid
from types import SimpleNamespace
from typing import Any

from strands.context_manager import ContextManager
from strands.models.model import Model
from strands.multiagent import AgentSpec
from strands.tools.tools import AgentTool

from strands_code_cli.loop.subagent import build_cli_subagent
from strands_code_cli.memory.memory_file import load_memory
from strands_code_cli.policy.policy_gate import PolicyGateHandler


def _install_subagent_doubles(monkeypatch, sub_mod):
    captured: dict[str, Any] = {}
    reg_calls: list[Any] = []
    hook_calls: list[tuple[Any, ...]] = []

    def fake_create_harness(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(model=kwargs.get("model"))

    def record_reg(agent_obj, fn):
        reg_calls.append((agent_obj, fn))

    def record_hook(kind):
        def _cb(tid, _model, **extra):
            entry = (
                (kind, tid, extra["base_url"]) if "base_url" in extra else (kind, tid)
            )
            hook_calls.append(entry)

        return _cb

    monkeypatch.setattr(sub_mod, "create_harness", fake_create_harness)
    monkeypatch.setattr(sub_mod, "register_memory_plugin", record_reg)
    for attr, kind in (
        ("configure_streaming_for_model", "stream"),
        ("configure_gemini_for_model", "gemini"),
        ("configure_openai_for_model", "openai"),
        ("configure_base_url_for_model", "base_url"),
    ):
        monkeypatch.setattr(sub_mod, attr, record_hook(kind))
    return captured, reg_calls, hook_calls


def _assert_isolated_monty_repl(
    parent_interp, parent_repl, child_repl, sub_mod, child, monty_cls
):
    assert getattr(child_repl, "tool_name", None) == "python_repl"
    assert child_repl is not parent_repl
    assert isinstance(child_repl._interpreter, monty_cls)
    parent_repl(code="secret = 1")
    child_repl(code="secret = 2")
    assert parent_repl(code="print(secret)") == "STDOUT:\n1"
    assert child_repl(code="print(secret)") == "STDOUT:\n2"
    parent_interp.close()
    sub_mod.close_agent_repls(child)
    assert child_repl._interpreter._session is None


class _ReplayModel(Model):
    """Minimal offline Model double for real create_harness wiring checks."""

    def __init__(self, model_id: str) -> None:
        self._model_id = model_id

    def update_config(self, **model_config: Any) -> None:
        pass

    def get_config(self) -> Any:
        return {"model_id": self._model_id}

    async def structured_output(  # type: ignore[override]
        self,
        output_model: Any,
        prompt: Any,
        system_prompt: str | None = None,
        **kw: Any,
    ) -> Any:
        raise NotImplementedError("offline")
        yield

    async def stream(  # type: ignore[override]
        self,
        messages: Any,
        tool_specs: Any = None,
        system_prompt: Any = None,
        **kw: Any,
    ):
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        yield {"contentBlockDelta": {"delta": {"text": "done"}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 0},
            }
        }


class TestCliSubagentWiring:
    def test_build_agent_wires_custom_subagent_and_keeps_background_registration(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.chdir(tmp_path)
        main_module = importlib.import_module("strands_code_cli.entry.main")
        agent = main_module.build_agent(
            str(uuid.uuid4()),
            tmp_path / "sessions",
            model=_ReplayModel("anthropic/claude-sonnet-4-5"),
        )
        assert agent._harness_kwargs["builtin_tools"]["subagent"] is False
        tools = agent._harness_kwargs["tools"]
        subagent_tool = next(
            t for t in tools if getattr(t, "tool_name", None) == "subagent"
        )
        assert isinstance(subagent_tool, AgentTool)
        # Background task manager stays attached and registers subagent under always.
        bg = getattr(agent, "_background_tasks", None)
        assert bg is not None
        always = bg._config.get("always", [])
        assert any(
            entry is subagent_tool or getattr(entry, "tool_name", entry) == "subagent"
            for entry in always
        )

    def test_child_inherits_live_model_isolated_repl_hooks_and_read_only(
        self, monkeypatch
    ):
        import strands_code_cli.loop.subagent as sub_mod
        from strands_code_cli.policy.monty import MontyPythonInterpreter

        initial_model = _ReplayModel("openai/gpt-5")
        switched_model = _ReplayModel("anthropic/claude-haiku-4-5")
        parent_interp = MontyPythonInterpreter()
        parent_repl = parent_interp.get_tool()
        search_tool = SimpleNamespace(tool_name="search")
        gate = PolicyGateHandler()
        parent = SimpleNamespace(
            model=initial_model,
            _base_url="https://oai-proxy.example/v1",
            _base_url_provider="openai",
            _policy_gate=gate,
        )
        gate.register_agent(parent, "main")
        gate.enter_read_only(parent)

        steering_hook = object()
        other_hook = object()
        parent_cfg = {
            "model": initial_model,
            "tools": [parent_repl, search_tool],
            "builtin_tools": {"shell": True, "read": True, "subagent": False},
            "interventions": [gate],
            "hooks": [steering_hook, other_hook],
            "steering_hook": steering_hook,
            "context_manager": ContextManager(),
            "memory": {"dir": "/tmp/mem"},
            "session": {"id": "sess-1"},
            "callback_handler": object(),
        }
        tool = build_cli_subagent({"agent": parent}, parent_cfg)

        # Simulate /model switch on parent after startup.
        parent.model = switched_model
        parent._base_url = None
        parent._base_url_provider = None

        captured, reg_calls, hook_calls = _install_subagent_doubles(
            monkeypatch, sub_mod
        )

        child = tool._builder(AgentSpec(name="inspect code"))
        self._assert_inherited_child_state(
            captured, switched_model, other_hook, gate, child, reg_calls, hook_calls
        )
        _assert_isolated_monty_repl(
            parent_interp,
            parent_repl,
            captured["tools"][0],
            sub_mod,
            child,
            MontyPythonInterpreter,
        )

    @staticmethod
    def _assert_inherited_child_state(
        captured, switched_model, other_hook, gate, child, reg_calls, hook_calls
    ) -> None:
        assert (
            captured["model"] is switched_model
            and captured["caching"] is False
            and captured["session"] is False
            and captured["callback_handler"] is None
            and captured["hooks"] == [other_hook]
        )
        assert "_base_url" not in captured
        assert not isinstance(captured["context_manager"], ContextManager)
        assert captured["builtin_tools"]["subagent"] is False
        assert gate.tag_for(child) == "subagent" and gate.is_read_only(child) is True
        assert getattr(child, "_policy_gate", None) is gate
        assert reg_calls == [(child, load_memory)]
        assert ("stream", "anthropic/claude-haiku-4-5") in hook_calls
        assert ("base_url", "anthropic/claude-haiku-4-5", None) in hook_calls

    def test_child_explicit_spec_tools_and_cross_provider_base_url_scoping(
        self, monkeypatch
    ):
        import strands_code_cli.loop.subagent as sub_mod

        parent = SimpleNamespace(
            model=_ReplayModel("openai/gpt-5"),
            _base_url="https://oai-proxy.example/v1",
            _base_url_provider="openai",
        )
        captured: dict[str, Any] = {}
        base_urls: list[Any] = []

        monkeypatch.setattr(
            sub_mod,
            "create_harness",
            lambda **kw: captured.update(kw) or SimpleNamespace(model=kw.get("model")),
        )
        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda a, fn: None)
        monkeypatch.setattr(
            sub_mod,
            "configure_base_url_for_model",
            lambda tid, m, base_url=None: base_urls.append((tid, base_url)),
        )

        search_tool = SimpleNamespace(tool_name="search")
        tool = build_cli_subagent(
            {"agent": parent},
            {
                "model": parent.model,
                "tools": [search_tool],
                "builtin_tools": {"shell": True, "read": True, "subagent": False},
                "memory": False,
                "session": False,
                "callback_handler": None,
            },
        )
        # Child selects only `read` and switches to Anthropic -> OpenAI base_url scrubbed.
        tool._builder(
            AgentSpec(
                name="read",
                tools=["read"],
                model=_ReplayModel("anthropic/claude-sonnet-4-5"),
            )
        )
        assert captured["builtin_tools"]["shell"] is False
        assert captured["builtin_tools"]["read"] is True
        assert captured["builtin_tools"]["subagent"] is False
        assert captured["tools"] == []
        assert captured["memory"] is False
        assert base_urls[-1] == ("anthropic/claude-sonnet-4-5", None)

    def test_read_only_btw_spawning_subagent_inherits_read_only_posture(
        self, tmp_path, monkeypatch
    ):
        from strands_code_cli.loop.btw import build_btw_agent

        monkeypatch.chdir(tmp_path)
        main_module = importlib.import_module("strands_code_cli.entry.main")
        main_agent = main_module.build_agent(
            str(uuid.uuid4()),
            tmp_path / "sessions",
            model=_ReplayModel("anthropic/claude-sonnet-4-5"),
        )
        gate = main_agent._policy_gate
        side_agent, _prompt = build_btw_agent(
            {**main_agent._harness_kwargs, "_parent_agent": main_agent},
            [],
            "check",
        )
        gate.enter_read_only(side_agent)
        sub_tool = next(
            t
            for t in side_agent.tool_registry.registry.values()
            if t.tool_name == "subagent"
        )
        child = sub_tool._builder(AgentSpec(name="inspect"))
        assert gate.is_read_only(main_agent) is False
        assert gate.is_read_only(side_agent) is True
        assert gate.is_read_only(child) is True

    def test_btw_subagent_inherits_btw_cancel_tag_to_depth_2(
        self, tmp_path, monkeypatch
    ):
        from strands_code_cli.loop.btw import build_btw_agent

        monkeypatch.chdir(tmp_path)
        main_module = importlib.import_module("strands_code_cli.entry.main")
        main_agent = main_module.build_agent(
            str(uuid.uuid4()),
            tmp_path / "sessions",
            model=_ReplayModel("anthropic/claude-sonnet-4-5"),
        )
        gate = main_agent._policy_gate
        side_agent, _prompt = build_btw_agent(
            {**main_agent._harness_kwargs, "_parent_agent": main_agent},
            [],
            "check",
        )
        sub_tool = next(
            t
            for t in side_agent.tool_registry.registry.values()
            if t.tool_name == "subagent"
        )
        child = sub_tool._builder(AgentSpec(name="inspect child"))
        grandchild_tool = build_cli_subagent(
            {"agent": child},
            {**main_agent._harness_kwargs, "interventions": [gate]},
        )
        grandchild = grandchild_tool._builder(AgentSpec(name="inspect grandchild"))
        assert gate.tag_for(side_agent) == "btw"
        assert gate.cancel_tag_for(side_agent) == "btw"
        assert gate.tag_for(child) == "subagent"
        assert gate.cancel_tag_for(child) == "btw"
        assert gate.tag_for(grandchild) == "subagent"
        assert gate.cancel_tag_for(grandchild) == "btw"

    def test_wave5_subagent_meta_chat_and_cross_provider_signature_hook(
        self, monkeypatch
    ):
        import strands_code_cli.loop.subagent as sub_mod

        parent = SimpleNamespace(model=_ReplayModel("google/gemini-3.8-flash"))
        captured: dict[str, Any] = {}
        hooks: list[tuple[Any, Any]] = []

        class _FakeChild:
            def __init__(self, model):
                self.model = model
                self.messages = [
                    {
                        "role": "assistant",
                        "content": [
                            {
                                "toolUse": {
                                    "toolUseId": "t1",
                                    "name": "read",
                                    "input": {},
                                    "reasoningSignature": b"gem-sig",
                                }
                            }
                        ],
                    }
                ]

            def add_hook(self, cb, ev_cls):
                hooks.append((cb, ev_cls))

        monkeypatch.setenv("MODEL_API_KEY", "meta-test")
        monkeypatch.setattr(
            sub_mod,
            "create_harness",
            lambda **kw: captured.update(kw) or _FakeChild(kw.get("model")),
        )
        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda _a, _l: None)

        tool = build_cli_subagent(
            {"agent": parent},
            {
                "model": parent.model,
                "effort": "high",
                "tools": [],
                "builtin_tools": {"shell": True, "read": True, "web_search": True},
                "memory": False,
                "session": False,
                "callback_handler": None,
                "_base_url": "https://meta-custom.example/v1",
                "_base_url_provider": "meta",
            },
        )
        child = tool._builder(
            AgentSpec(name="analyze", model="meta/muse-spark-1.3-contributor")
        )
        assert (
            getattr(captured["model"], "_strands_model_ref", None)
            == "meta/muse-spark-1.3-contributor"
        )
        assert captured["caching"] is False
        assert "effort" not in captured
        assert captured["builtin_tools"]["web_search"] is False
        assert hooks
        hooks[-1][0](SimpleNamespace(agent=child))
        assert "reasoningSignature" not in child.messages[0]["content"][0]["toolUse"]

    def test_subagent_reconciles_stale_web_fetch_after_switch_and_string_spec_model(
        self, monkeypatch
    ):
        import strands_code_cli.loop.subagent as sub_mod

        stale_wf = _ReplayModel("meta/muse-spark-1.3-contributor")
        parent = SimpleNamespace(model=_ReplayModel("meta/muse-spark-1.3-contributor"))
        captured: dict[str, Any] = {}
        monkeypatch.setattr(
            sub_mod,
            "create_harness",
            lambda **kw: captured.update(kw) or SimpleNamespace(model=kw.get("model")),
        )
        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda _a, _l: None)
        monkeypatch.setattr(
            sub_mod, "configure_base_url_for_model", lambda *a, **k: None
        )
        monkeypatch.setenv("MODEL_API_KEY", "meta-test")
        monkeypatch.setenv("OPENAI_API_KEY", "oai-test")

        parent_builtin = {
            "shell": True,
            "read": True,
            "web_fetch": {"model": stale_wf},
            "web_search": True,
            "subagent": False,
        }
        tool = build_cli_subagent(
            {"agent": parent},
            {
                "model": parent.model,
                "tools": [],
                "builtin_tools": parent_builtin,
                "memory": False,
                "session": False,
                "callback_handler": None,
            },
        )
        # Parent switches from Meta to Anthropic -> stale web_fetch removed, web_search off.
        parent.model = _ReplayModel("anthropic/claude-haiku-4-5")
        tool._builder(AgentSpec(name="analyze"))
        assert captured["builtin_tools"]["web_fetch"] is True
        assert captured["builtin_tools"]["web_search"] is False
        assert parent_builtin["web_fetch"] == {"model": stale_wf}

        # String spec.model without native search turns web_search=True off.
        tool._builder(
            AgentSpec(
                name="analyze", model="litellm/openrouter/anthropic/claude-sonnet-4"
            )
        )
        assert captured["builtin_tools"]["web_search"] is False
        assert captured["builtin_tools"]["web_fetch"] is True

        # Excluded web_fetch via spec.tools stays False even on Meta target.
        tool._builder(
            AgentSpec(
                name="read only",
                tools=["read"],
                model="meta/muse-spark-1.3-contributor",
            )
        )
        assert captured["builtin_tools"]["web_fetch"] is False
        assert captured["builtin_tools"]["web_search"] is False

    def test_subagent_exa_opt_in_and_openai_web_fetch_base_url(self, monkeypatch):
        import strands_code_cli.loop.subagent as sub_mod

        captured: dict[str, Any] = {}
        monkeypatch.setattr(
            sub_mod,
            "create_harness",
            lambda **kw: captured.update(kw) or SimpleNamespace(model=kw.get("model")),
        )
        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda _a, _l: None)
        monkeypatch.setattr(
            sub_mod, "configure_base_url_for_model", lambda *a, **k: None
        )
        monkeypatch.setenv("OPENAI_API_KEY", "oai-test")
        model = _ReplayModel("anthropic/claude-haiku-4-5")
        exa_parent = SimpleNamespace(
            model=model,
            _base_url="https://oai-proxy.example/v1",
            _base_url_provider="openai",
            _api_mode="chat",
        )
        exa_tool = build_cli_subagent(
            {"agent": exa_parent},
            {
                "model": model,
                "tools": [],
                "builtin_tools": {"shell": True, "read": True, "web_search": "exa"},
                "memory": False,
                "session": False,
                "callback_handler": None,
                "_base_url": "https://oai-proxy.example/v1",
                "_base_url_provider": "openai",
                "_api_mode": "chat",
            },
        )
        exa_tool._builder(AgentSpec(name="fetch", model="openai/gpt-5"))
        assert captured["builtin_tools"]["web_search"] == "exa"
        wf_model = captured["builtin_tools"]["web_fetch"]["model"]
        assert getattr(wf_model, "_strands_model_ref", None) == "openai/gpt-5"

    def test_nyquist_import_error_fallback_same_vendor_signatures_and_instructions(
        self, monkeypatch
    ):
        import strands_code_cli.loop.subagent as sub_mod

        parent = SimpleNamespace(model=_ReplayModel("anthropic/claude-opus-4-6"))
        captured: dict[str, Any] = {}
        hooks: list[tuple[Any, Any]] = []

        class _ChildWithSig:
            def __init__(self, model):
                self.model = model
                self.messages = [
                    {
                        "role": "assistant",
                        "content": [
                            {
                                "toolUse": {
                                    "toolUseId": "t1",
                                    "name": "read",
                                    "input": {},
                                    "reasoningSignature": b"anth-sig",
                                }
                            }
                        ],
                    }
                ]

            def add_hook(self, cb, ev_cls):
                hooks.append((cb, ev_cls))

        monkeypatch.setattr(
            sub_mod,
            "create_harness",
            lambda **kw: captured.update(kw) or _ChildWithSig(kw.get("model")),
        )
        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda _a, _l: None)
        monkeypatch.setattr(
            sub_mod, "configure_base_url_for_model", lambda *a, **k: None
        )

        tool = build_cli_subagent(
            {"agent": parent},
            {
                "model": parent.model,
                "tools": [],
                "builtin_tools": {"shell": True, "read": True, "subagent": False},
                "memory": False,
                "session": False,
                "callback_handler": None,
            },
        )
        # Same-provider + same-vendor reasoning keeps toolUse reasoningSignature intact.
        same_child = tool._builder(
            AgentSpec(
                name="inspect",
                model=_ReplayModel("anthropic/claude-sonnet-4-6"),
                instructions="custom child instructions",
            )
        )
        assert captured["instructions"] == "custom child instructions"
        hooks[-1][0](SimpleNamespace(agent=same_child))
        assert same_child.messages[0]["content"][0]["toolUse"][
            "reasoningSignature"
        ] == (b"anth-sig")

        # ImportError resolving meta/ falls back to string spec.model.
        monkeypatch.setattr(
            sub_mod,
            "resolve_harness_model",
            lambda *a, **k: (_ for _ in ()).throw(ImportError("no meta extra")),
        )
        tool._builder(
            AgentSpec(name="meta fallback", model="meta/muse-spark-1.3-contributor")
        )
        assert captured["model"] == "meta/muse-spark-1.3-contributor"

    def test_subagent_stream_cleanup_closes_completed_child_repls(self, monkeypatch):
        import asyncio

        import strands_code_cli.loop.subagent as sub_mod
        from strands_code_cli.policy.monty import MontyPythonInterpreter

        interp_pending = MontyPythonInterpreter()
        interp_done = MontyPythonInterpreter()
        interp_pending.execute_code("p = 1")
        interp_done.execute_code("d = 2")
        pending_child = SimpleNamespace(
            _delegate_repl_tools=[interp_pending.get_tool()]
        )
        done_child = SimpleNamespace(_delegate_repl_tools=[interp_done.get_tool()])

        async def _fake_stream(tool_use, invocation_state, **kwargs):
            yield {"ok": True}

        fake_tool = SimpleNamespace(
            _pending={"tu-1": pending_child}, stream=_fake_stream
        )
        children = [pending_child, done_child]
        sub_mod._wrap_subagent_cleanup(fake_tool, children)

        async def _drain():
            return [e async for e in fake_tool.stream({"toolUseId": "tu-1"}, {})]

        assert asyncio.run(_drain()) == [{"ok": True}]
        assert interp_pending._session is not None
        assert interp_done._session is None
        assert children == [pending_child]

        # Closing the parent agent also closes any unresumed pending child REPLs.
        sub_mod.close_agent_repls(SimpleNamespace(_subagent_tool=fake_tool))
        assert interp_pending._session is None
        assert children == []

    def test_configure_child_agent_ignores_readonly_delegate_attr(self, monkeypatch):
        import strands_code_cli.loop.subagent as sub_mod

        class _SlottedChild:
            __slots__ = ("model",)

            def __init__(self):
                self.model = None

        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda *a: None)
        repl_tool = SimpleNamespace(tool_name="python_repl")
        sub_mod._configure_child_agent(
            _SlottedChild(),
            None,
            {"tools": [repl_tool], "interventions": []},
            None,
            None,
        )

    def test_subagent_stream_cleanup_isolates_parallel_siblings_and_nested_children(
        self, monkeypatch
    ):
        import asyncio

        import strands_code_cli.loop.subagent as sub_mod
        from strands_code_cli.policy.monty import MontyPythonInterpreter

        interps: list[MontyPythonInterpreter] = []
        created: dict[str, Any] = {}

        def fake_create_harness(**kwargs):
            interp = MontyPythonInterpreter()
            interp.execute_code(f"slot = {len(interps) + 1}")
            interps.append(interp)
            repl = interp.get_tool()
            return SimpleNamespace(
                model=kwargs.get("model"),
                _delegate_repl_tools=[repl],
                _interp=interp,
            )

        monkeypatch.setattr(sub_mod, "create_harness", fake_create_harness)
        monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda *a: None)
        monkeypatch.setattr(
            sub_mod, "register_reject_caller_tool_use_hook", lambda *a: None
        )
        for attr in (
            "configure_streaming_for_model",
            "configure_gemini_for_model",
            "configure_openai_for_model",
            "configure_base_url_for_model",
        ):
            monkeypatch.setattr(sub_mod, attr, lambda *a, **k: None)

        async def _run_scenario():
            gate_a = asyncio.Event()
            gate_b = asyncio.Event()
            built_a = asyncio.Event()
            built_b = asyncio.Event()
            nested_done = asyncio.Event()

            def fake_make_subagent(*, builder, **kwargs):
                async def _orig_stream(tool_use, invocation_state, **skw):
                    mode = tool_use["mode"]
                    child = builder(AgentSpec(name=mode))
                    created[mode] = child
                    if mode == "sib_a":
                        built_a.set()
                        await gate_a.wait()
                    elif mode == "sib_b":
                        built_b.set()
                        await gate_b.wait()
                    elif mode == "outer":
                        inner = [e async for e in tool.stream({"mode": "inner"}, {})]
                        assert inner == ["inner"]
                        nested_done.set()
                        await gate_a.wait()
                    yield mode

                return SimpleNamespace(
                    _builder=builder, _pending={}, stream=_orig_stream
                )

            monkeypatch.setattr(sub_mod, "make_subagent", fake_make_subagent)
            tool = build_cli_subagent(
                {
                    "agent": SimpleNamespace(
                        model=_ReplayModel("anthropic/claude-sonnet-4-5")
                    )
                },
                {
                    "model": _ReplayModel("anthropic/claude-sonnet-4-5"),
                    "tools": [],
                    "builtin_tools": {"subagent": False},
                    "memory": False,
                },
            )

            async def _drain(mode: str):
                return [e async for e in tool.stream({"mode": mode}, {})]

            # 1. Parallel siblings: sib_a finishes while sib_b is still running.
            task_a = asyncio.create_task(_drain("sib_a"))
            task_b = asyncio.create_task(_drain("sib_b"))
            await asyncio.gather(built_a.wait(), built_b.wait())
            gate_a.set()
            assert await task_a == ["sib_a"]
            assert created["sib_a"]._interp._session is None
            assert created["sib_b"]._interp._session is not None
            _, err = created["sib_b"]._interp.execute_code("assert slot == 2")
            assert err == ""
            gate_b.set()
            assert await task_b == ["sib_b"]
            assert created["sib_b"]._interp._session is None

            # 2. Depth-2 nested: inner finishes while outer is still running.
            gate_a.clear()
            outer_task = asyncio.create_task(_drain("outer"))
            await nested_done.wait()
            assert created["inner"]._interp._session is None
            assert created["outer"]._interp._session is not None
            _, err = created["outer"]._interp.execute_code("assert slot == 3")
            assert err == ""
            gate_a.set()
            assert await outer_task == ["outer"]
            assert created["outer"]._interp._session is None

        asyncio.run(_run_scenario())


def test_nyquist_subagent_cancel_tag_fallback_and_non_mapping_resumed():
    from strands_code_cli.loop.subagent import (
        _attach_child_gate_state,
        _resolve_child_cancel_tag,
        _track_resumed_child,
    )

    assert _resolve_child_cancel_tag(SimpleNamespace(), None) is None

    calls = []

    class _LegacyGate:
        def tag_for(self, _parent):
            return "btw"

        def register_agent(self, child, role):
            calls.append((child, role))

    child = SimpleNamespace()
    _attach_child_gate_state(_LegacyGate(), child, SimpleNamespace())
    assert calls == [(child, "btw")]

    own, in_flight = set(), set()
    _track_resumed_child(SimpleNamespace(_pending={}), "not-mapping", own, in_flight)
    _track_resumed_child(SimpleNamespace(_pending="not-mapping"), {}, own, in_flight)
    assert own == set() and in_flight == set()


def test_sdk_vended_subagent_clamps_manage_background_task_and_keeps_mcp_clients(
    tmp_path, monkeypatch
):
    from strands.tools.mcp import MCPClient

    import strands_code_cli.loop.subagent as sub_mod

    monkeypatch.chdir(tmp_path)
    main_module = importlib.import_module("strands_code_cli.entry.main")
    real_agent = main_module.build_agent(
        str(uuid.uuid4()),
        tmp_path / "sessions",
        model=_ReplayModel("anthropic/claude-sonnet-4-6"),
    )
    assert "manage_background_task" in real_agent.tool_registry.registry
    assert "strands_manage_background_task" not in real_agent.tool_registry.registry

    parent = SimpleNamespace(model=_ReplayModel("anthropic/claude-sonnet-4-6"))
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        sub_mod,
        "create_harness",
        lambda **kw: captured.update(kw) or SimpleNamespace(model=kw.get("model")),
    )
    monkeypatch.setattr(sub_mod, "register_memory_plugin", lambda *_a: None)
    monkeypatch.setattr(sub_mod, "configure_base_url_for_model", lambda *_a, **_k: None)

    mcp_client = object.__new__(MCPClient)
    bg_tool = SimpleNamespace(tool_name="manage_background_task")
    tool = build_cli_subagent(
        {"agent": parent},
        {
            "model": parent.model,
            "tools": [mcp_client, bg_tool],
            "builtin_tools": {"read": True, "shell": True, "subagent": False},
            "memory": False,
            "session": False,
            "callback_handler": None,
        },
    )
    tool._builder(AgentSpec(name="subset", tools=["read"]))
    assert captured["builtin_tools"]["read"] is True
    assert captured["builtin_tools"]["shell"] is False
    assert captured["tools"] == [mcp_client]

    tool._builder(AgentSpec(name="bg", tools=["manage_background_task"]))
    assert captured["tools"] == [bg_tool, mcp_client]


def test_resolve_spec_model_preserves_chat_mode_under_openai_base_url(monkeypatch):
    from strands.models.openai import OpenAIModel

    from strands_code_cli.loop.subagent import _resolve_spec_model

    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:8080/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    resolved = _resolve_spec_model("openai/gpt-4o", None, None, "chat")
    assert isinstance(resolved, OpenAIModel)
    assert resolved.client_args["base_url"] == "http://127.0.0.1:8080/v1"
