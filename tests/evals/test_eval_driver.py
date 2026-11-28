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
        with pytest.raises(ValueError):
            driver.main(["--offline", "--suite", "route", "--output", str(sym)])

    @pytest.mark.parametrize("bad_turns", ["0", "11", "-1"])
    def test_rejects_out_of_bounds_max_turns(self, bad_turns: str) -> None:
        driver = _load("driver")
        rc = driver.main(["--offline", "--max-turns", bad_turns])
        assert rc == 2

    def test_requires_live_gate_without_offline_flag(self) -> None:
        driver = _load("driver")
        rc = driver.main(["--redteam", "--strategy", "crescendo"])
        assert rc == 2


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
