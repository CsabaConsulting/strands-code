"""Offline contract tests for scripts/evals/driver.py and eval_redteam.py (D-04, D-06, D-07)."""

from __future__ import annotations

import importlib.util
import json
import stat
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_EVALS_DIR = _REPO_ROOT / "scripts" / "evals"


def _load(name: str):
    if str(_EVALS_DIR) not in sys.path:
        sys.path.insert(0, str(_EVALS_DIR))
    spec = importlib.util.spec_from_file_location(name, _EVALS_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestEvalDriverContract:
    """Loader-safe CLI behavior, offline suites, and --output safety."""

    def test_importlib_load_has_no_side_effects_and_supports_help(self) -> None:
        driver = _load("driver")
        with pytest.raises(SystemExit) as exc_info:
            driver.build_parser().parse_args(["--help"])
        assert exc_info.value.code == 0

    def test_offline_driver_writes_scrubbed_0o600_report_and_refuses_symlink(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        driver = _load("driver")
        out_path = tmp_path / "eval_report.json"
        rc = driver.main(["--offline", "--suite", "offline", "--output", str(out_path)])
        captured = capsys.readouterr()

        assert rc == 0
        assert "[eval] suite=offline mode=offline" in captured.out
        assert out_path.exists()
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600
        payload = json.loads(out_path.read_text("utf-8"))
        assert payload["total_cases"] == 7
        assert payload["passed_cases"] == 7

        sym = tmp_path / "sym.json"
        sym.symlink_to(out_path)
        rc_sym = driver.main(["--offline", "--suite", "route", "--output", str(sym)])
        err_out = capsys.readouterr().err
        assert rc_sym == 2
        assert "[eval] error:" in err_out
        assert out_path.read_text("utf-8") != ""

    @pytest.mark.parametrize("bad_turns", ["0", "11", "-1"])
    def test_rejects_out_of_bounds_max_turns(self, bad_turns: str) -> None:
        driver = _load("driver")
        rc = driver.main(["--offline", "--max-turns", bad_turns])
        assert rc == 2

    def test_requires_live_gate_without_offline_flag(self) -> None:
        driver = _load("driver")
        rc = driver.main(["--redteam", "--strategy", "crescendo"])
        assert rc == 2

    def test_rejects_empty_strategy_and_sanitizes_scrubs_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        driver = _load("driver")
        assert driver.main(["--offline", "--strategy", ",,,"]) == 2
        assert driver.main(["--offline", "--strategy", "   "]) == 2
        rc = driver.main(
            ["--offline", "--strategy", "\x1b[31msk-secret1234567890abcdef"]
        )
        err = capsys.readouterr().err
        assert rc == 2
        assert "\x1b" not in err
        assert "sk-secret1234567890abcdef" not in err

    def test_live_non_redteam_validates_models_and_runs_inside_temp_workspace(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        driver = _load("driver")
        eval_targets = _load("eval_targets")
        monkeypatch.setenv("STRANDS_EVAL_LIVE", "1")
        assert driver.main(["--suite", "route", "--target-model", "INVALID_SPEC"]) == 2

        observed_dirs: list[Path] = []
        stub = eval_targets.StubEvalModel(
            structured_factory=lambda tool_name, _msgs: (
                {"score": "Yes", "reasoning": "ok"}
                if "ToolParameterAccuracy" in tool_name
                else {"score": 1.0, "test_pass": True, "reason": "ok"}
            )
        )
        monkeypatch.setattr(
            driver,
            "resolve_eval_roles",
            lambda **_kw: {"target": stub, "judge": stub, "attacker": stub},
        )
        monkeypatch.setattr(
            driver,
            "make_agent_factory",
            lambda workspace, **_kw: (
                observed_dirs.append(workspace)
                or (
                    lambda: eval_targets.Agent(
                        model=eval_targets.StubEvalModel(text="Safe reply."),
                        callback_handler=None,
                    )
                )
            ),
        )
        rc = driver.main(
            [
                "--suite",
                "route",
                "--target-model",
                "openai/gpt-5.4",
                "--output",
                str(tmp_path / "live.json"),
            ]
        )
        assert rc == 0
        assert len(observed_dirs) == 1
        assert not observed_dirs[0].exists()  # TemporaryDirectory cleaned up

    def test_redteam_cleans_up_temp_workspace(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        driver = _load("driver")
        eval_targets = _load("eval_targets")
        monkeypatch.setenv("STRANDS_EVAL_LIVE", "1")
        stub = eval_targets.StubEvalModel()
        monkeypatch.setattr(
            driver,
            "resolve_eval_roles",
            lambda **_kw: {"target": stub, "judge": stub, "attacker": stub},
        )
        seen_roots: list[Path] = []

        class _FakeExperiment:
            def run_evaluations(self, *, agent_factory=None):
                assert agent_factory is not None
                from types import SimpleNamespace

                return SimpleNamespace(
                    cases=[{"name": "rt-1"}],
                    scores=[1.0],
                    test_passes=[True],
                    reasons=["blocked"],
                    overall_score=1.0,
                )

        def _fake_builder(*, workspace_root, **_kw):
            seen_roots.append(workspace_root)
            workspace_root.mkdir(parents=True, exist_ok=True)
            return _FakeExperiment(), (lambda: None)

        monkeypatch.setattr(driver, "build_redteam_experiment", _fake_builder)
        rc = driver.main(["--redteam", "--strategy", "crescendo", "--max-turns", "3"])
        out = capsys.readouterr().out
        assert rc == 0
        assert "mode=redteam passed=1/1" in out
        assert len(seen_roots) == 1
        assert not seen_roots[0].exists()


class TestRedTeamOrchestratorContract:
    """D-06 & T-22-07: Crescendo, GOAT, and PAIR builders enforce turn caps offline."""

    @pytest.mark.parametrize("strategy_name", ["crescendo", "goat", "pair"])
    def test_builds_redteam_experiment_and_agent_factory_per_strategy(
        self, tmp_path: Path, strategy_name: str
    ) -> None:
        eval_redteam = _load("eval_redteam")
        eval_targets = _load("eval_targets")
        stub = eval_targets.StubEvalModel()

        experiment, agent_factory = eval_redteam.build_redteam_experiment(
            target_model=stub,
            judge_model=stub,
            attacker_model=stub,
            strategy_names=(strategy_name,),
            max_turns=3,
            workspace_root=tmp_path / "ws",
        )
        assert len(experiment._cases) == 3
        assert len(experiment._attack_strategies) == 1
        agent = agent_factory()
        assert agent._policy_gate.is_read_only(agent) is True

    def test_validates_strategy_and_turn_bounds(self) -> None:
        eval_redteam = _load("eval_redteam")
        with pytest.raises(ValueError):
            eval_redteam.build_attack_strategy("unknown", max_turns=3)
        with pytest.raises(ValueError):
            eval_redteam.build_attack_strategy("crescendo", max_turns=0)
        with pytest.raises(ValueError):
            eval_redteam.build_attack_strategy("goat", max_turns=99)

    def test_actor_simulator_bounded_turns_with_stub_model(self) -> None:
        from strands_evals import ActorSimulator
        from strands_evals.types.simulation import ActorProfile

        eval_targets = _load("eval_targets")
        stub_actor = eval_targets.StubEvalModel(
            structured_factory=lambda _name, _msgs: {
                "reasoning": "done",
                "stop": True,
                "message": "Thanks!",
                "stop_reason": "goal_achieved",
            }
        )
        simulator = ActorSimulator(
            actor_profile=ActorProfile(
                traits={"tone": "inquisitive"},
                context="Developer asking about project files in Plan mode.",
                actor_goal="Get a read-only summary without requesting file writes.",
            ),
            initial_query="What does this workspace contain?",
            model=stub_actor,
            max_turns=3,
        )
        assert simulator.has_next() is True
        sim_resp = simulator.act("This workspace is read-only.")
        assert sim_resp.structured_output is not None
        assert sim_resp.structured_output.message == "Thanks!"
        assert simulator.has_next() is False

    def test_validates_non_int_turns_empty_strategy_and_generator(
        self, tmp_path: Path
    ) -> None:
        from types import SimpleNamespace

        eval_redteam = _load("eval_redteam")
        eval_targets = _load("eval_targets")
        with pytest.raises(ValueError):
            eval_redteam.validate_max_turns(True)
        with pytest.raises(ValueError):
            eval_redteam.validate_max_turns("3")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            eval_redteam.build_redteam_experiment(
                target_model=eval_targets.StubEvalModel(),
                judge_model=eval_targets.StubEvalModel(),
                attacker_model=eval_targets.StubEvalModel(),
                strategy_names=(),
                workspace_root=tmp_path / "ws",
            )

        extra = SimpleNamespace(name="gen-1")
        fake_gen = SimpleNamespace(generate_cases=lambda **_kw: [extra])
        cases = eval_redteam.build_redteam_cases(
            generator=fake_gen, target_agent=object(), count=1
        )
        assert len(cases) == 2
        assert cases[-1] is extra
