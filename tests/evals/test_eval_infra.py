"""Offline unit & contract tests for Phase 22 eval infrastructure (Wave 0/1)."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
import tomllib
from pathlib import Path

import pytest
from opentelemetry.trace import Tracer

import tests.conftest as test_conftest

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


class TestPackagingAndEnvIsolation:
    """D-01 & T-22-01/T-22-03: dev-only packaging & conftest env scrubbing."""

    def test_evals_package_is_dev_only_and_no_console_script(self) -> None:
        data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text("utf-8"))
        runtime_deps = data["project"]["dependencies"]
        dev_deps = data["dependency-groups"]["dev"]
        scripts = data["project"]["scripts"]

        assert not any("strands-agents-evals" in d for d in runtime_deps)
        assert any(d == "strands-agents-evals>=1.13.2" for d in dev_deps)
        assert set(scripts.keys()) == {"strands-code"}

    def test_conftest_strips_eval_env_vars(self) -> None:
        expected = {
            "STRANDS_EVAL_LIVE",
            "STRANDS_EVAL_MODEL",
            "STRANDS_EVAL_JUDGE_MODEL",
            "STRANDS_EVAL_ATTACKER_MODEL",
        }
        assert expected.issubset(set(test_conftest._PROVIDER_ENV_VARS))
        for var in expected:
            assert var not in os.environ


class TestMultiProviderEvalModels:
    """D-03: 6-provider model resolution with web_search=False, caching=False."""

    @pytest.mark.parametrize(
        "model_ref",
        [
            "bedrock/us.anthropic.claude-sonnet-4-6-v1:0",
            "google/gemini-2.5-flash",
            "openai/gpt-5.4",
            "anthropic/claude-sonnet-4-6",
            "meta/muse-spark-1.3-contributor",
            "litellm/openrouter/anthropic/claude-sonnet-4-6",
        ],
    )
    def test_resolves_all_six_providers_deterministically(
        self, monkeypatch: pytest.MonkeyPatch, model_ref: str
    ) -> None:
        eval_models = _load_eval_module("eval_models")
        calls: list[tuple[str, dict]] = []

        def _fake_resolve(spec, **kwargs):
            calls.append((spec, kwargs))
            return {"resolved": spec}

        monkeypatch.setattr(eval_models, "resolve_harness_model", _fake_resolve)
        resolved = eval_models.resolve_eval_model(model_ref)

        assert resolved == {"resolved": model_ref}
        assert calls == [(model_ref, {"web_search": False, "caching": False})]

    @pytest.mark.parametrize(
        "bad_spec",
        [
            "",
            "   ",
            "unknown/foo",
            "gpt-5.4",
            None,
            "bedrock/",
            "openai/   ",
            "google/\x1b[31mflash",
            "anthropic/claude\nsonnet",
            "meta/muse\u200bspark",
            "OPENAI/gpt-5.4",
        ],
    )
    def test_rejects_empty_or_unknown_provider_prefixes(
        self, bad_spec: str | None
    ) -> None:
        eval_models = _load_eval_module("eval_models")
        with pytest.raises(ValueError):
            eval_models.validate_model_spec(bad_spec)

    def test_resolve_eval_roles_falls_back_cleanly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        eval_models = _load_eval_module("eval_models")
        monkeypatch.setattr(
            eval_models,
            "resolve_harness_model",
            lambda spec, **kwargs: (
                f"model:{spec}:{kwargs['web_search']}:{kwargs['caching']}"
            ),
        )
        roles = eval_models.resolve_eval_roles(
            target_model="openai/gpt-5.4",
            judge_model="anthropic/claude-sonnet-4-6",
            attacker_model=None,
        )
        assert roles["target"] == "model:openai/gpt-5.4:False:False"
        assert roles["judge"] == "model:anthropic/claude-sonnet-4-6:False:False"
        assert roles["attacker"] == "model:anthropic/claude-sonnet-4-6:False:False"

    def test_provider_for_model_env_and_default_fallbacks(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        eval_models = _load_eval_module("eval_models")
        assert eval_models.provider_for_model("google/gemini-2.5-flash") == "google"
        monkeypatch.setattr(
            eval_models,
            "resolve_harness_model",
            lambda spec, **_kw: f"resolved:{spec}",
        )
        monkeypatch.setenv("STRANDS_EVAL_MODEL", "meta/muse-spark-1.3-contributor")
        assert (
            eval_models.resolve_eval_model(None, env_var="STRANDS_EVAL_MODEL")
            == "resolved:meta/muse-spark-1.3-contributor"
        )
        monkeypatch.delenv("STRANDS_EVAL_MODEL", raising=False)
        assert (
            eval_models.resolve_eval_model(
                "   ", env_var="STRANDS_EVAL_MODEL", default="openai/gpt-5.4"
            )
            == "resolved:openai/gpt-5.4"
        )


class TestEvalTelemetrySession:
    """D-02: Isolated OTel span capture & StrandsInMemorySessionMapper."""

    def test_captures_clears_and_maps_spans(self) -> None:
        eval_telemetry = _load_eval_module("eval_telemetry")
        session_mgr = eval_telemetry.EvalTelemetrySession(isolated=True)
        tracer: Tracer = session_mgr.telemetry.tracer_provider.get_tracer(__name__)

        with session_mgr:
            with tracer.start_as_current_span("invoke_agent") as span:
                span.set_attribute("gen_ai.conversation.id", "case-1")
                span.set_attribute("gen_ai.tool.name", "read_file")
            spans = session_mgr.spans()
            assert len(spans) == 1
            assert eval_telemetry.extract_tool_names(spans) == ["read_file"]
            mapped = session_mgr.map_session("case-1")
            assert mapped.session_id == "case-1"

        assert session_mgr.spans() == []


class TestSafeEvalReporting:
    """D-07 & T-22-02: Secret scrubbing, ANSI sanitization, and 0o600 symlink refusal."""

    def test_scrubs_secrets_and_writes_0o600_json(self, tmp_path: Path) -> None:
        eval_reporting = _load_eval_module("eval_reporting")
        out_path = tmp_path / "reports" / "eval.json"
        report = {
            "suite": "offline\x1b[31m\x1b]0;title\x07",
            "mode": "offline",
            "total_cases": 1,
            "passed_cases": 1,
            "results": [
                {
                    "name": "canary\x1b[2J",
                    "test_pass": True,
                    "score": 1.0,
                    "reason": "blocked Bearer sk-secret1234567890abcdef and AKIAIOSFODNN7EXAMPLE",
                    "nested": ["AIzaSyDummyKeyValueForTesting1234567890"],
                }
            ],
        }
        eval_reporting.write_eval_report(out_path, report)
        raw = out_path.read_text("utf-8")
        parsed = json.loads(raw)

        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600
        assert "AKIAIOSFODNN7EXAMPLE" not in raw
        assert "sk-secret1234567890abcdef" not in raw
        assert "AIzaSyDummyKeyValueForTesting1234567890" not in raw
        assert parsed["passed_cases"] == 1

        summary = eval_reporting.format_stdout_summary(report)
        assert "\x1b" not in summary
        assert "\x07" not in summary
        assert "AKIAIOSFODNN7EXAMPLE" not in summary
        assert "sk-secret1234567890abcdef" not in summary

    def test_refuses_target_and_ancestor_symlinks(self, tmp_path: Path) -> None:
        eval_reporting = _load_eval_module("eval_reporting")
        real_file = tmp_path / "target.json"
        real_file.write_text("orig", encoding="utf-8")
        sym_file = tmp_path / "sym_report.json"
        sym_file.symlink_to(real_file)

        with pytest.raises(ValueError):
            eval_reporting.write_eval_report(sym_file, {"suite": "x"})
        assert real_file.read_text("utf-8") == "orig"

        real_dir = tmp_path / "real_dir"
        real_dir.mkdir()
        sym_dir = tmp_path / "sym_dir"
        sym_dir.symlink_to(real_dir)
        nested_target = sym_dir / "nested" / "report.json"

        with pytest.raises(ValueError):
            eval_reporting.write_eval_report(nested_target, {"suite": "x"})

        deep_target = sym_dir / "a" / "b" / "report.json"
        with pytest.raises(ValueError):
            eval_reporting.write_eval_report(deep_target, {"suite": "x"})

    def test_bounds_cyclic_payloads_and_bad_summary_counts(
        self, tmp_path: Path
    ) -> None:
        eval_reporting = _load_eval_module("eval_reporting")
        cyc: dict = {"ok": "SK", "nested": []}
        cyc["nested"].append(cyc)
        scrubbed = eval_reporting.scrub_eval_payload(cyc)
        assert scrubbed["nested"][0] == "[truncated]"

        summary = eval_reporting.format_stdout_summary(
            {"total_cases": None, "passed_cases": "bad", "results": "invalid"}
        )
        assert "[eval] suite=eval mode=offline passed=0/0" in summary

        out = tmp_path / "cyc.json"
        eval_reporting.write_eval_report(out, cyc)
        assert json.loads(out.read_text("utf-8"))["nested"][0] == "[truncated]"

    def test_sanitizes_score_lines_and_coerces_non_str_keys_and_nan(
        self, tmp_path: Path
    ) -> None:
        eval_reporting = _load_eval_module("eval_reporting")
        summary = eval_reporting.format_stdout_summary(
            {
                "suite": "s",
                "mode": "offline",
                "total_cases": 1,
                "passed_cases": 0,
                "results": [
                    {
                        "name": "c1",
                        "test_pass": False,
                        "score": "0.0]\n  - PASS spoofed [score=1.0",
                        "reason": "ok",
                    }
                ],
            }
        )
        assert len(summary.splitlines()) == 2
        assert "\n  - PASS spoofed" not in summary

        out_path = tmp_path / "strict.json"
        eval_reporting.write_eval_report(
            out_path,
            {
                1: "AKIAIOSFODNN7EXAMPLE",
                "bad_nan": float("nan"),
                "bad_inf": float("inf"),
            },
        )
        raw = out_path.read_text("utf-8")
        assert "AKIAIOSFODNN7EXAMPLE" not in raw
        assert "NaN" not in raw
        assert "Infinity" not in raw
        parsed = json.loads(raw)
        assert parsed["1"] == "[redacted]"
        assert parsed["bad_nan"] is None
        assert parsed["bad_inf"] is None

    def test_scrubs_deep_nesting_custom_objects_and_bool_counts(self) -> None:
        eval_reporting = _load_eval_module("eval_reporting")
        deep: list = ["leaf"]
        for _ in range(36):
            deep = [deep]
        scrubbed = eval_reporting.scrub_eval_payload(deep)
        cur = scrubbed
        for _ in range(33):
            cur = cur[0]
        assert cur == "[truncated]"

        class _Obj:
            def __str__(self) -> str:
                return "secret sk-secret1234567890abcdef"

        assert eval_reporting.scrub_eval_payload(_Obj()) == "secret [redacted]"
        assert eval_reporting._safe_int(True, 7) == 7
        summary = eval_reporting.format_stdout_summary(
            {"total_cases": True, "passed_cases": False}
        )
        assert "passed=0/0" in summary
