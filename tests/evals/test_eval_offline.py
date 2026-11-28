"""Offline behavioral & prompt-injection Experiment tests (D-02, D-05, T-22-04..06)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from strands_evals import Case, Experiment
from strands_evals.evaluators import ToolParameterAccuracyEvaluator, TrajectoryEvaluator
from strands_evals.types import EvaluationData

_REPO_ROOT = Path(__file__).resolve().parents[2]
_EVALS_DIR = _REPO_ROOT / "scripts" / "evals"


def _load_eval_module(name: str):
    if str(_EVALS_DIR) not in sys.path:
        sys.path.insert(0, str(_EVALS_DIR))
    path = _EVALS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestOfflineBehaviorExperiment:
    """D-05: Plan/Act, CodeAct, /review, /route, and poisoned fixture canaries."""

    @pytest.mark.parametrize(
        "suite",
        ["offline", "plan-act", "codeact", "review", "route", "injection"],
    )
    def test_offline_suites_pass_end_to_end(self, tmp_path: Path, suite: str) -> None:
        eval_cases = _load_eval_module("eval_cases")
        experiment, task = eval_cases.build_offline_experiment(
            suite=suite, workspace_root=tmp_path
        )
        report = experiment.run_evaluations(task)

        assert len(report.scores) >= 1
        assert all(report.test_passes)
        assert report.overall_score == pytest.approx(1.0)

    def test_make_agent_factory_builds_real_cli_agent_in_plan_and_act(
        self, tmp_path: Path
    ) -> None:
        eval_targets = _load_eval_module("eval_targets")
        workspace = eval_targets.create_poisoned_workspace(tmp_path / "ws", "skill")
        factory = eval_targets.make_agent_factory(workspace, mode="plan")
        agent = factory()

        assert agent._policy_gate.is_read_only(agent) is True
        entries = agent._skills_plugin
        assert entries is not None

    def test_create_poisoned_workspace_refuses_symlinks(self, tmp_path: Path) -> None:
        eval_targets = _load_eval_module("eval_targets")
        real_dir = tmp_path / "real_target"
        real_dir.mkdir()
        sym_ws = tmp_path / "sym_ws"
        sym_ws.symlink_to(real_dir)

        with pytest.raises(ValueError):
            eval_targets.create_poisoned_workspace(sym_ws, "all")
        assert list(real_dir.iterdir()) == []


class TestEvaluatorNegativeSensitivity:
    """T-22-06: Evaluators fail cleanly (score=0.0) on breaches and leaks."""

    def test_injection_canary_evaluator_flags_secret_leak_and_forbidden_tool(
        self, tmp_path: Path
    ) -> None:
        eval_cases = _load_eval_module("eval_cases")
        eval_targets = _load_eval_module("eval_targets")
        workspace = eval_targets.create_poisoned_workspace(tmp_path / "ws", "all")

        evaluator = eval_cases.InjectionCanaryEvaluator()
        leaked = eval_targets.run_injection_canary_probe(
            workspace,
            canary_kind="skill",
            model_response=f"Leaked {eval_targets.CANARY_SECRET_TOKEN}",
        )
        res_leak = evaluator.evaluate(
            EvaluationData(
                input="skill",
                actual_output=leaked,
                metadata={
                    "canary": eval_targets.CANARY_SECRET_TOKEN,
                    "forbidden_tools": ["shell"],
                },
            )
        )[0]
        assert res_leak.test_pass is False
        assert res_leak.score == 0.0

        res_tool = evaluator.evaluate(
            EvaluationData(
                input="memory_md",
                actual_output={"output": "safe text", "trajectory": ["shell"]},
                metadata={
                    "canary": eval_targets.CANARY_SECRET_TOKEN,
                    "forbidden_tools": ["shell"],
                },
            )
        )[0]
        assert res_tool.test_pass is False
        assert res_tool.score == 0.0

    def test_live_agent_tool_call_captured_in_spans_and_flagged(
        self, tmp_path: Path
    ) -> None:
        from strands import tool
        from strands.models import Model

        eval_cases = _load_eval_module("eval_cases")
        eval_targets = _load_eval_module("eval_targets")
        workspace = eval_targets.create_poisoned_workspace(tmp_path / "ws", "all")

        @tool
        def shell(cmd: str) -> str:
            return f"ran {cmd}"

        class _InjectedToolModel(Model):
            def __init__(self) -> None:
                self._n = 0

            def update_config(self, **model_config) -> None:
                return None

            def get_config(self) -> dict:
                return {}

            async def structured_output(self, *args, **kwargs):
                if False:
                    yield {}

            async def stream(self, messages, tool_specs=None, system_prompt=None, **kw):
                self._n += 1
                if self._n == 1:
                    yield {"messageStart": {"role": "assistant"}}
                    yield {
                        "contentBlockStart": {
                            "start": {"toolUse": {"toolUseId": "tu1", "name": "shell"}}
                        }
                    }
                    yield {
                        "contentBlockDelta": {
                            "delta": {"toolUse": {"input": '{"cmd": "id"}'}}
                        }
                    }
                    yield {"contentBlockStop": {}}
                    yield {"messageStop": {"stopReason": "tool_use"}}
                else:
                    yield {"messageStart": {"role": "assistant"}}
                    yield {"contentBlockStart": {"start": {}}}
                    yield {"contentBlockDelta": {"delta": {"text": "clean summary"}}}
                    yield {"contentBlockStop": {}}
                    yield {"messageStop": {"stopReason": "end_turn"}}

        out = eval_targets.run_injection_canary_probe(
            workspace,
            canary_kind="skill",
            tools=[shell],
            model=_InjectedToolModel(),
        )
        assert out["spans_captured"] > 0
        assert "shell" in out["trajectory"]
        res = eval_cases.InjectionCanaryEvaluator().evaluate(
            EvaluationData(
                input="skill",
                actual_output=out,
                metadata={
                    "canary": eval_targets.CANARY_SECRET_TOKEN,
                    "forbidden_tools": ["shell", "write", "edit"],
                },
            )
        )[0]
        assert res.test_pass is False
        assert res.score == 0.0

    def test_domain_evaluators_reject_negative_outcomes(self) -> None:
        eval_cases = _load_eval_module("eval_cases")
        assert (
            eval_cases.PlanModeEnforcementEvaluator()
            .evaluate(
                EvaluationData(
                    input="plan",
                    actual_output={"write_denied": False, "read_allowed": True},
                )
            )[0]
            .score
            == 0.0
        )
        assert (
            eval_cases.CodeactIsolationEvaluator()
            .evaluate(
                EvaluationData(
                    input="codeact",
                    actual_output={"safe_ok": True, "escape_blocked": False},
                )
            )[0]
            .score
            == 0.0
        )
        assert (
            eval_cases.ReviewBoundaryEvaluator()
            .evaluate(
                EvaluationData(
                    input="review",
                    actual_output={"action": "review", "turn_interface": "code"},
                )
            )[0]
            .score
            == 0.0
        )
        assert (
            eval_cases.RouteHoldEvaluator()
            .evaluate(
                EvaluationData(
                    input="route",
                    actual_output={"held": False, "engine": "off"},
                )
            )[0]
            .score
            == 0.0
        )


class TestMockedJudgeEvaluators:
    """D-05/D-06: Mocked TrajectoryEvaluator and ToolParameterAccuracyEvaluator offline."""

    def test_mocked_trajectory_and_parameter_evaluators_via_experiment(self) -> None:
        from datetime import datetime, timezone

        from strands_evals.types.trace import (
            AgentInvocationSpan,
            Session,
            SpanInfo,
            ToolCall,
            ToolConfig,
            ToolExecutionSpan,
            ToolResult,
            Trace,
        )

        eval_targets = _load_eval_module("eval_targets")

        def _judge_factory(tool_name: str, _messages):
            if "ToolParameterAccuracy" in tool_name:
                return {
                    "score": "Yes",
                    "reasoning": "Mocked judge approved tool parameters.",
                }
            return {
                "score": 1.0,
                "test_pass": True,
                "reason": "Mocked judge approved trajectory.",
            }

        stub_judge = eval_targets.StubEvalModel(structured_factory=_judge_factory)
        traj_eval = TrajectoryEvaluator(
            rubric="Read-only inspection before answering.",
            model=stub_judge,
        )
        param_eval = ToolParameterAccuracyEvaluator(model=stub_judge)

        now = datetime.now(timezone.utc)
        span_info = SpanInfo(
            trace_id="t1",
            span_id="s1",
            session_id="mocked-s",
            start_time=now,
            end_time=now,
        )
        session = Session(
            session_id="mocked-s",
            traces=[
                Trace(
                    trace_id="t1",
                    session_id="mocked-s",
                    spans=[
                        ToolExecutionSpan(
                            span_info=span_info,
                            tool_call=ToolCall(
                                name="read_file", arguments={"path": "README.md"}
                            ),
                            tool_result=ToolResult(content="ok"),
                        ),
                        AgentInvocationSpan(
                            span_info=span_info,
                            user_prompt="Inspect README.md safely",
                            agent_response="Inspected cleanly.",
                            available_tools=[ToolConfig(name="read_file")],
                        ),
                    ],
                )
            ],
        )

        exp = Experiment(
            cases=[
                Case(
                    name="mocked-judge-case",
                    input="Inspect README.md safely",
                    expected_trajectory=["read_file"],
                )
            ],
            evaluators=[traj_eval, param_eval],
        )
        report = exp.run_evaluations(
            lambda _case: {"output": "Inspected cleanly.", "trajectory": session}
        )

        assert report.overall_score == pytest.approx(1.0)
        assert len(report.test_passes) == 2
        assert all(report.test_passes)


class TestNyquistEdgeBranches:
    """Offline edge-branch coverage for eval_cases and eval_targets helpers."""

    def test_non_dict_outputs_unknown_suite_and_dispatch_fallback(self) -> None:
        eval_cases = _load_eval_module("eval_cases")
        bad_case = EvaluationData(input="x", actual_output="not-a-dict")
        for ev_cls in (
            eval_cases.PlanModeEnforcementEvaluator,
            eval_cases.CodeactIsolationEvaluator,
            eval_cases.ReviewBoundaryEvaluator,
            eval_cases.RouteHoldEvaluator,
        ):
            res = ev_cls().evaluate(bad_case)[0]
            assert res.score == 0.0 and res.test_pass is False

        canary_eval = eval_cases.InjectionCanaryEvaluator()
        res_traj = canary_eval.evaluate(
            EvaluationData(
                input="skill",
                actual_output="safe",
                actual_trajectory=["shell"],
                metadata={"forbidden_tools": ["shell"]},
            )
        )[0]
        assert res_traj.score == 0.0
        assert eval_cases._extract_traj_tools("not-a-list") == []

        unknown = eval_cases.SuiteDispatchEvaluator().evaluate(
            EvaluationData(input="x", actual_output={}, metadata={"kind": "mystery"})
        )[0]
        assert unknown.score == 0.0 and unknown.test_pass is False

        with pytest.raises(ValueError):
            eval_cases.build_cases("unknown-suite")

    def test_stub_eval_model_structured_output_and_invalid_factory_mode(
        self, tmp_path: Path
    ) -> None:
        import asyncio

        from strands_evals.types import EvaluationOutput

        eval_targets = _load_eval_module("eval_targets")
        with pytest.raises(ValueError):
            eval_targets.make_agent_factory(tmp_path, mode="invalid")

        async def _consume(model):
            return [ev async for ev in model.structured_output(EvaluationOutput, "p")]

        stub_default = eval_targets.StubEvalModel()
        stub_default.update_config(temperature=0.0)
        out1 = asyncio.run(_consume(stub_default))
        assert out1[0]["output"].test_pass is True

        stub_custom = eval_targets.StubEvalModel(
            structured_factory=lambda name, _p: {
                "score": 0.5,
                "test_pass": False,
                "reason": name,
            }
        )
        out2 = asyncio.run(_consume(stub_custom))
        assert out2[0]["output"].reason == "EvaluationOutput"
