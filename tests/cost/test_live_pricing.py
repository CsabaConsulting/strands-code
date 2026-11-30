"""Live price/window layers: tier filtering, matching, cache, fallthrough."""

import json
import sys
import types
import urllib.request
from typing import Any
from urllib.error import URLError

import pytest

import strands_code_cli.cost.cost_context as cost_context
import strands_code_cli.cost.live_pricing as live_pricing

# Real Price List records (us-west-2, pub 2026-10-03), trimmed to the
# fields the parser reads. Standard Mistral Large 3: $0.50 in / $1.50
# out per 1M; every other tier must be rejected.
_FIXTURES = (
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-input-tokens-priority",
        "0.0008800000",
    ),
    ("USW2-Mistral-Large-3-675b-Instruct-output-tokens-batch", "0.0007500000"),
    ("USW2-Mistral-Large-3-675b-Instruct-output-tokens-flex", "0.0007500000"),
    ("USW2-Mistral-Large-3-675b-Instruct-input-tokens", "0.0005000000"),
    ("USW2-Mistral-Large-3-675b-Instruct-input-tokens-flex", "0.0002500000"),
    ("USW2-Mistral-Large-3-675b-Instruct-output-tokens", "0.0015000000"),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-output-tokens-flex",
        "0.0007500000",
    ),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-output-tokens-standard",
        "0.0015000000",
    ),
    ("USW2-Mistral-Large-3-675b-Instruct-input-tokens-priority", "0.0008800000"),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-output-tokens-batch",
        "0.0007500000",
    ),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-input-tokens-standard",
        "0.0005000000",
    ),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-input-tokens-flex",
        "0.0002500000",
    ),
    ("USW2-Mistral-Large-3-675b-Instruct-output-tokens-priority", "0.0026300000"),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-output-tokens-priority",
        "0.0026300000",
    ),
    (
        "USW2-mistral.mistral-large-3-675b-instruct-mantle-input-tokens-batch",
        "0.0002500000",
    ),
    ("USW2-Mistral-Large-3-675b-Instruct-input-tokens-batch", "0.0002500000"),
    ("USW2-Claude3Sonnet-input-tokens", "0.0030000000"),
    ("USW2-Claude3Haiku-input-tokens", "0.0002500000"),
    ("USW2-Claude2.0-input-tokens", "0.0080000000"),
    ("USW2-Claude2.1-input-tokens", "0.0080000000"),
    ("USW2-ClaudeInstant-input-tokens", "0.0008000000"),
)


def _item(usagetype, usd, unit="1K tokens", pub="2026-10-03T00:11:38Z"):
    """Rebuild one full-shape Price List item from the slim table."""
    return {
        "product": {"attributes": {"usagetype": usagetype}},
        "terms": {
            "OnDemand": {
                "sku.term": {
                    "priceDimensions": {
                        "sku.term.dim": {
                            "unit": unit,
                            "pricePerUnit": {"USD": usd},
                        }
                    }
                }
            }
        },
        "publicationDate": pub,
    }


@pytest.fixture(autouse=True)
def _live_enabled(monkeypatch, tmp_path):
    """Opt out of the suite kill-switch with an isolated cache dir."""
    monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
    monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
    live_pricing._reset_cooldowns()
    yield
    live_pricing._reset_cooldowns()


def _fake_fetch(monkeypatch, rows=_FIXTURES):
    """Serve fixture items for the Bedrock fetch; count refresh calls."""
    calls = []

    def _fetch(region):
        calls.append(region)
        return [_item(u, p) for u, p in rows]

    monkeypatch.setattr(live_pricing, "fetch_bedrock_records", _fetch)
    return calls


# ----------------------------------------------------------------------
# usagetype parsing + model matching (pure, no network)
# ----------------------------------------------------------------------


class TestParseUsagetype:
    def test_standard_forms_accepted(self):
        assert live_pricing.parse_usagetype(
            "USW2-Mistral-Large-3-675b-Instruct-input-tokens"
        ) == ("mistral-large-3-675b-instruct", "input")
        assert live_pricing.parse_usagetype(
            "USW2-mistral.mistral-large-3-675b-instruct-mantle-output-tokens-standard"
        ) == ("mistral.mistral-large-3-675b-instruct", "output")

    def test_tier_variants_rejected(self):
        for usage in (
            "USW2-Model-input-tokens-batch",
            "USW2-Model-output-tokens-priority",
            "USW2-Model-input-tokens-flex",
            "USW2-Model-cache-read-tokens",
            "USW2-Model-input-tokens-cross-region-global",
            "USW2-Model-input-video-token-count",
            "not-a-usagetype",
            "",
        ):
            assert live_pricing.parse_usagetype(usage) is None, usage


class TestModelCandidates:
    def test_forms_most_specific_first(self):
        forms = live_pricing.model_candidates("mistral.mistral-large-3-675b-instruct")
        assert forms[0] == live_pricing.normalize(
            "mistral.mistral-large-3-675b-instruct"
        )
        assert live_pricing.normalize("mistral-large-3-675b-instruct") in forms

    def test_version_suffixes_stripped(self):
        forms = live_pricing.model_candidates("anthropic.claude-3-haiku-20240307-v1:0")
        assert "claude3haiku" in forms

    def test_routed_ids_match_full_only(self):
        forms = live_pricing.model_candidates("us.anthropic.claude-haiku-4-5-x")
        assert forms == [live_pricing.normalize("us.anthropic.claude-haiku-4-5-x")]


class TestParsePriceRecord:
    def test_standard_record_scales_to_per_1m(self):
        core, direction, per_1m = live_pricing.parse_price_record(
            _item("USW2-Mistral-Large-3-675b-Instruct-input-tokens", "0.0005000000")
        )
        assert direction == "input"
        assert per_1m == pytest.approx(0.50)
        assert core == "mistral-large-3-675b-instruct"

    def test_batch_record_rejected_despite_input_tokens_shape(self):
        assert (
            live_pricing.parse_price_record(
                _item(
                    "USW2-Mistral-Large-3-675b-Instruct-output-tokens-batch",
                    "0.0007500000",
                )
            )
            is None
        )

    def test_malformed_items_rejected(self):
        assert live_pricing.parse_price_record({}) is None
        assert live_pricing.parse_price_record({"product": {"attributes": {}}}) is None
        broken = _item("USW2-Model-input-tokens", "0.0005")
        broken["terms"] = {}
        assert live_pricing.parse_price_record(broken) is None


# ----------------------------------------------------------------------
# Bedrock live layer over faked fetch
# ----------------------------------------------------------------------


class TestBedrockLivePrice:
    def test_fixture_prices_resolve(self, monkeypatch):
        _fake_fetch(monkeypatch)
        hit = live_pricing.bedrock_live_price(
            "mistral.mistral-large-3-675b-instruct", "us-west-2"
        )
        assert hit is not None
        price_in, price_out, provenance = hit
        assert price_in == pytest.approx(0.50)
        assert price_out == pytest.approx(1.50)
        assert "us-west-2" in provenance and "2026-10-03" in provenance

    def test_legacy_claude_short_name_matches(self, monkeypatch):
        rows = list(_FIXTURES) + [("USW2-Claude3Haiku-output-tokens", "0.0012500000")]
        _fake_fetch(monkeypatch, rows)
        hit = live_pricing.bedrock_live_price(
            "anthropic.claude-3-haiku-20240307-v1:0", "us-west-2"
        )
        assert hit is not None
        assert hit[0] == pytest.approx(0.25)
        assert hit[1] == pytest.approx(1.25)

    def test_routed_id_never_matches_base_records(self, monkeypatch):
        _fake_fetch(monkeypatch)
        assert (
            live_pricing.bedrock_live_price(
                "us.mistral.mistral-large-3-675b-instruct", "us-west-2"
            )
            is None
        )

    def test_unknown_model_misses(self, monkeypatch):
        _fake_fetch(monkeypatch)
        assert live_pricing.bedrock_live_price("mystery/acme-1", "us-west-2") is None

    def test_no_region_skips_without_fetch(self, monkeypatch):
        def _boom(_region):
            raise AssertionError("must not fetch without a region")

        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", _boom)
        assert live_pricing.bedrock_live_price("anything", None) is None


class TestBedrockCache:
    def test_fresh_cache_serves_without_fetch(self, monkeypatch, tmp_path):
        _fake_fetch(monkeypatch)
        live_pricing.bedrock_live_price("mistral.mistral-large-3", "us-west-2")

        def _boom(_region):
            raise AssertionError("fresh cache must not refetch")

        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", _boom)
        hit = live_pricing.bedrock_live_price(
            "mistral.mistral-large-3-675b-instruct", "us-west-2"
        )
        assert hit is not None and hit[0] == pytest.approx(0.50)

    def test_failed_refresh_serves_stale_once(self, monkeypatch):
        calls = _fake_fetch(monkeypatch)
        live_pricing.bedrock_live_price("mistral.mistral-large-3", "us-west-2")
        assert len(calls) == 1
        path = live_pricing._cache_dir() / "bedrock-pricing-us-west-2.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["fetched_at"] = 0  # force expiry
        path.write_text(json.dumps(payload), encoding="utf-8")

        def _fail(_region):
            calls.append("retry")
            return None

        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", _fail)
        stale = live_pricing.bedrock_live_price(
            "mistral.mistral-large-3-675b-instruct", "us-west-2"
        )
        assert stale is not None and stale[0] == pytest.approx(0.50)
        # Second call stays in cooldown: no further attempt, still stale.
        again = live_pricing.bedrock_live_price(
            "mistral.mistral-large-3-675b-instruct", "us-west-2"
        )
        assert again is not None
        assert calls.count("retry") == 1

    def test_corrupt_cache_refetches(self, monkeypatch, tmp_path):
        path = tmp_path / "bedrock-pricing-us-west-2.json"
        path.write_text("not json", encoding="utf-8")
        calls = _fake_fetch(monkeypatch)
        hit = live_pricing.bedrock_live_price(
            "mistral.mistral-large-3-675b-instruct", "us-west-2"
        )
        assert hit is not None and len(calls) == 1

    def test_no_cache_and_failed_fetch_misses(self, monkeypatch):
        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", lambda _region: None)
        assert (
            live_pricing.bedrock_live_price(
                "mistral.mistral-large-3-675b-instruct", "us-west-2"
            )
            is None
        )


# ----------------------------------------------------------------------
# OpenRouter layer over faked fetch
# ----------------------------------------------------------------------

_OR_MODELS = [
    {
        "id": "qwen/qwen3-32b",
        "context_length": 131072,
        "pricing": {"prompt": "0.00000008", "completion": "0.00000028"},
    },
    {
        "id": "qwen/qwen3-32b:free",
        "context_length": 131072,
        "pricing": {"prompt": "0", "completion": "0"},
    },
    {"id": "broken/entry", "pricing": {"prompt": "n/a"}},
]


class TestOpenRouterEntry:
    def test_price_and_window_resolve(self, monkeypatch):
        monkeypatch.setattr(
            live_pricing, "fetch_openrouter_models", lambda: list(_OR_MODELS)
        )
        entry = live_pricing.openrouter_entry("litellm/openrouter/qwen/qwen3-32b")
        assert entry is not None
        assert entry["in"] == pytest.approx(0.08)
        assert entry["out"] == pytest.approx(0.28)
        assert entry["window"] == 131072

    def test_prefix_forms_and_free_tier(self, monkeypatch):
        monkeypatch.setattr(
            live_pricing, "fetch_openrouter_models", lambda: list(_OR_MODELS)
        )
        assert live_pricing.openrouter_entry("openrouter/qwen/qwen3-32b") is not None
        free = live_pricing.openrouter_entry("openrouter/qwen/qwen3-32b:free")
        assert free is not None and free["in"] == 0.0 and free["out"] == 0.0

    def test_bedrock_id_skips_without_fetch(self, monkeypatch):
        def _boom():
            raise AssertionError("bedrock ids must not fetch openrouter")

        monkeypatch.setattr(live_pricing, "fetch_openrouter_models", _boom)
        assert live_pricing.openrouter_entry("qwen.qwen3-32b-v1:0") is None
        assert live_pricing.is_openrouter_id("qwen.qwen3-32b-v1:0") is False
        assert live_pricing.is_openrouter_id("openrouter/qwen/qwen3-32b") is True


# ----------------------------------------------------------------------
# LiteLLM layer over a faked module
# ----------------------------------------------------------------------


def _fake_litellm(monkeypatch, table):
    fake = types.ModuleType("litellm")
    fake.model_cost = dict(table)
    monkeypatch.setitem(sys.modules, "litellm", fake)


class TestLiteLLMEntry:
    def test_key_variants(self, monkeypatch):
        _fake_litellm(
            monkeypatch,
            {
                "bedrock/us.anthropic.claude-haiku-4-5-x": {
                    "input_cost_per_token": 1.1e-6,
                    "output_cost_per_token": 5.5e-6,
                    "max_input_tokens": 200000,
                }
            },
        )
        entry = live_pricing.litellm_entry("us.anthropic.claude-haiku-4-5-x")
        assert entry is not None
        assert entry["in"] == pytest.approx(1.10)
        assert entry["out"] == pytest.approx(5.50)
        assert entry["window"] == 200000

    def test_missing_module_misses(self, monkeypatch):
        # None in sys.modules makes `import litellm` raise ImportError.
        monkeypatch.setitem(sys.modules, "litellm", None)
        assert live_pricing.litellm_entry("anything") is None

    def test_bedrock_mantle_variant(self, monkeypatch):
        _fake_litellm(
            monkeypatch,
            {
                "bedrock_mantle/openai.gpt-5.4": {
                    "input_cost_per_token": 2.75e-6,
                    "output_cost_per_token": 1.65e-5,
                    "max_input_tokens": 1050000,
                }
            },
        )
        entry = live_pricing.litellm_entry("openai.gpt-5.4")
        assert entry is not None
        assert entry["in"] == pytest.approx(2.75)
        assert entry["out"] == pytest.approx(16.50)
        assert entry["window"] == 1050000

    def test_google_gemini_fake_variants(self, monkeypatch):
        _fake_litellm(
            monkeypatch,
            {
                "gemini/gemini-2.5-flash": {
                    "input_cost_per_token": 3.0e-7,
                    "output_cost_per_token": 2.5e-6,
                    "max_input_tokens": 1048576,
                }
            },
        )
        prefixed = live_pricing.litellm_entry("google/gemini-2.5-flash")
        assert prefixed is not None
        assert prefixed["in"] == pytest.approx(0.30)
        assert prefixed["out"] == pytest.approx(2.50)
        assert prefixed["window"] == 1_048_576

        _fake_litellm(
            monkeypatch,
            {
                "gemini-2.5-flash": {
                    "input_cost_per_token": 3.0e-7,
                    "output_cost_per_token": 2.5e-6,
                    "max_input_tokens": 1048576,
                }
            },
        )
        bare = live_pricing.litellm_entry("google/gemini-2.5-flash")
        assert bare is not None
        assert bare["in"] == pytest.approx(0.30)

    def test_google_gemini_real_bundled_lookup(self):
        real = live_pricing.litellm_entry("google/gemini-2.5-pro")
        assert real is not None
        assert real["in"] > 0
        assert real["out"] > 0
        assert real["window"] >= 1_000_000

        real38 = live_pricing.litellm_entry("google/gemini-3.8-flash")
        assert real38 is not None
        assert real38["in"] == pytest.approx(0.75)
        assert real38["out"] == pytest.approx(3.75)
        assert real38["window"] == 1_048_576

    def test_non_google_prefix_gemini_tail_fallback(self, monkeypatch):
        _fake_litellm(
            monkeypatch,
            {
                "gemini/gemini-2.5-flash": {
                    "input_cost_per_token": 3.0e-7,
                    "output_cost_per_token": 2.5e-6,
                    "max_input_tokens": 1048576,
                }
            },
        )
        entry = live_pricing.litellm_entry("vertex_ai/gemini-2.5-flash")
        assert entry is not None
        assert entry["in"] == pytest.approx(0.30)
        assert entry["out"] == pytest.approx(2.50)
        assert entry["window"] == 1_048_576


# ----------------------------------------------------------------------
# Resolution order through cost_context
# ----------------------------------------------------------------------


class TestResolutionOrder:
    def test_live_beats_static(self, monkeypatch):
        _fake_fetch(
            monkeypatch,
            [
                ("USW2-Claude3Haiku-input-tokens", "0.0009990000"),
                ("USW2-Claude3Haiku-output-tokens", "0.0099990000"),
            ],
        )
        price = cost_context.price_for(
            "anthropic.claude-3-haiku-20240307-v1:0", region="us-west-2"
        )
        assert price is not None
        assert price[0] == pytest.approx(0.999)
        assert cost_context.price_provenance(
            "anthropic.claude-3-haiku-20240307-v1:0", region="us-west-2"
        ).startswith("Bedrock live")

    def test_fallthrough_to_static(self, monkeypatch):
        _fake_fetch(monkeypatch, rows=[])
        price = cost_context.price_for(
            "anthropic.claude-3-haiku-20240307-v1:0", region="us-west-2"
        )
        assert price == (0.25, 1.25)
        assert (
            cost_context.price_provenance(
                "anthropic.claude-3-haiku-20240307-v1:0", region="us-west-2"
            )
            == "static table"
        )

    def test_routed_id_reaches_litellm_not_live(self, monkeypatch):
        _fake_fetch(monkeypatch)
        _fake_litellm(
            monkeypatch,
            {
                "bedrock/us.anthropic.claude-haiku-4-5-x": {
                    "input_cost_per_token": 1.1e-6,
                    "output_cost_per_token": 5.5e-6,
                    "max_input_tokens": 200000,
                }
            },
        )
        price = cost_context.price_for(
            "us.anthropic.claude-haiku-4-5-x", region="us-west-2"
        )
        assert price is not None and price[0] == pytest.approx(1.10)
        assert (
            cost_context.price_provenance(
                "us.anthropic.claude-haiku-4-5-x", region="us-west-2"
            )
            == "LiteLLM bundled"
        )
        assert cost_context.window_for("us.anthropic.claude-haiku-4-5-x") == 200000

    def test_openrouter_window_flows_to_window_for(self, monkeypatch):
        monkeypatch.setattr(
            live_pricing, "fetch_openrouter_models", lambda: list(_OR_MODELS)
        )
        assert cost_context.window_for("litellm/openrouter/qwen/qwen3-32b") == 131072
        price = cost_context.price_for("litellm/openrouter/qwen/qwen3-32b")
        assert price is not None and price[0] == pytest.approx(0.08)

    def test_unknown_model_provenance(self, monkeypatch):
        _fake_fetch(monkeypatch, rows=[])
        assert (
            cost_context.price_provenance("mystery/acme-1", region="us-west-2")
            == "unknown"
        )
        assert cost_context.price_for("mystery/acme-1", region="us-west-2") is None

    def test_gpt_on_bedrock_falls_to_mantle_litellm(self, monkeypatch):
        _fake_fetch(monkeypatch, rows=[])  # Price List has no GPT records
        _fake_litellm(
            monkeypatch,
            {
                "bedrock_mantle/openai.gpt-5.4": {
                    "input_cost_per_token": 2.75e-6,
                    "output_cost_per_token": 1.65e-5,
                    "max_input_tokens": 1050000,
                }
            },
        )
        price = cost_context.price_for("openai.gpt-5.4", region="us-west-2")
        assert price is not None and price[0] == pytest.approx(2.75)
        assert (
            cost_context.price_provenance("openai.gpt-5.4", region="us-west-2")
            == "LiteLLM bundled"
        )
        # Bypass SDK model_info so this test exercises the LiteLLM window tier.
        monkeypatch.setattr(cost_context, "_sdk_window", lambda *_a, **_k: None)
        assert cost_context.window_for("openai.gpt-5.4") == 1050000

    def test_kill_switch_restores_static_only(self, monkeypatch):
        monkeypatch.setenv("STRANDS_CODE_NO_LIVE_PRICING", "1")

        def _boom(*_a, **_k):
            raise AssertionError("live layers must stay off")

        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", _boom)
        monkeypatch.setattr(live_pricing, "fetch_openrouter_models", _boom)
        # Even with LiteLLM installed and hitting, resolution stays static.
        _fake_litellm(
            monkeypatch,
            {
                "anthropic.claude-3-haiku-20240307-v1:0": {
                    "input_cost_per_token": 9.99e-6,
                    "output_cost_per_token": 9.99e-6,
                }
            },
        )
        assert cost_context.price_for(
            "anthropic.claude-3-haiku-20240307-v1:0", region="us-west-2"
        ) == (0.25, 1.25)

    def test_cost_report_names_price_source(self, monkeypatch):
        _fake_fetch(monkeypatch, rows=[])
        report = cost_context.cost_report(
            [{"turn": 1, "input_tokens": 10, "output_tokens": 5}],
            "anthropic.claude-3-haiku-20240307-v1:0",
        )
        assert "Prices: static table." in report

    def test_cost_report_mixed_provenance(self, monkeypatch):
        monkeypatch.setenv("AWS_REGION", "us-west-2")
        _fake_fetch(
            monkeypatch,
            [
                ("USW2-Claude3Haiku-input-tokens", "0.0009990000"),
                ("USW2-Claude3Haiku-output-tokens", "0.0099990000"),
            ],
        )
        turns = [
            {
                "turn": 1,
                "input_tokens": 1000,
                "output_tokens": 1000,
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
            },
            {
                "turn": 2,
                "input_tokens": 1000,
                "output_tokens": 1000,
                "model": "amazon.nova-micro-v1:0",
            },
        ]
        report = cost_context.cost_report(
            turns, "anthropic.claude-3-haiku-20240307-v1:0"
        )
        assert "turn 1: in 1.00K, out 1.00K, $0.0110" in report
        assert "turn 2: in 1.00K, out 1.00K, $0.0002" in report
        assert "Prices: mixed (per-turn model)." in report


# ----------------------------------------------------------------------
# /cost refresh + table
# ----------------------------------------------------------------------


_DECISION_MODELS = [
    {
        "id": "typesafe/jev-1.13",
        "context_length": 64000,
        "pricing": {"prompt": "0.000000042", "completion": "0"},
        "architecture": {"output_modalities": ["decisions"]},
    },
    {
        "id": "inception/mercury-decide",
        "context_length": 65536,
        "pricing": {"prompt": "0.00000002", "completion": "0"},
        "architecture": {"output_modalities": ["decisions"]},
    },
]
"""Fixture decisions-filtered /models payload (priced, decision-capable)."""


def _fake_openrouter(monkeypatch, models=_OR_MODELS, decisions=_DECISION_MODELS):
    """Serve /models payloads for both OpenRouter fetches; count chat calls."""
    calls = []

    def _fetch():
        calls.append(True)
        return [dict(model) for model in models]

    monkeypatch.setattr(live_pricing, "fetch_openrouter_models", _fetch)
    monkeypatch.setattr(
        live_pricing,
        "fetch_openrouter_decision_models",
        lambda: [dict(model) for model in decisions],
    )
    return calls


class _FakeResponse:
    """Minimal urlopen context manager serving one JSON payload."""

    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self._payload).encode("utf-8")


class TestFetchDecisionModels:
    def test_hits_filtered_endpoint_and_returns_data(self, monkeypatch):
        seen = {}

        def _fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            return _FakeResponse({"data": [{"id": "d/1"}]})

        monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
        assert live_pricing.fetch_openrouter_decision_models() == [{"id": "d/1"}]
        assert seen["url"].startswith("https://openrouter.ai/api/v1/models?")
        assert "output_modalities=decisions" in seen["url"]

    def test_failure_returns_none(self, monkeypatch):
        def _boom(request, timeout=None):
            raise URLError("unreachable")

        monkeypatch.setattr(urllib.request, "urlopen", _boom)
        assert live_pricing.fetch_openrouter_decision_models() is None

    def test_non_list_data_returns_none(self, monkeypatch):
        monkeypatch.setattr(
            urllib.request,
            "urlopen",
            lambda request, timeout=None: _FakeResponse({"data": {"id": "x"}}),
        )
        assert live_pricing.fetch_openrouter_decision_models() is None


class TestRefreshCaches:
    def test_refresh_stores_and_reports(self, monkeypatch):
        _fake_fetch(monkeypatch)
        _fake_openrouter(monkeypatch)
        summary = live_pricing.refresh_caches(region="us-west-2")
        assert summary["bedrock"]["models"] == 7
        assert summary["bedrock"]["publication"] == "2026-10-03T00:11:38Z"
        assert summary["openrouter"]["models"] == 2
        assert summary["decisions"]["models"] == 2
        report = cost_context.refresh_report(summary)
        assert "us-west-2" in report and "7 models" in report
        assert "OpenRouter: 2 models." in report
        assert "Decisions: 2 models." in report

    def test_refresh_stores_decisions_cache_for_validate(self, monkeypatch):
        _fake_fetch(monkeypatch)
        _fake_openrouter(monkeypatch)
        live_pricing.refresh_caches(region="us-west-2")
        tables = live_pricing.cached_tables(region="us-west-2")
        assert tables["decisions"] is not None
        assert set(tables["decisions"]["models"]) == {
            "typesafe/jev-1.13",
            "inception/mercury-decide",
        }

    def test_refresh_bypasses_cooldown(self, monkeypatch):
        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", lambda _r: None)
        assert live_pricing.bedrock_live_price("x", "us-west-2") is None
        calls = _fake_fetch(monkeypatch)
        _fake_openrouter(monkeypatch)
        summary = live_pricing.refresh_caches(region="us-west-2")
        assert calls == ["us-west-2"]
        assert summary["bedrock"]["models"] == 7

    def test_refresh_failure_reports_and_keeps_stale(self, monkeypatch):
        _fake_fetch(monkeypatch)
        live_pricing.bedrock_live_price("mistral.mistral-large-3", "us-west-2")
        path = live_pricing._cache_dir() / "bedrock-pricing-us-west-2.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["fetched_at"] = 0
        path.write_text(json.dumps(payload), encoding="utf-8")
        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", lambda _r: None)
        monkeypatch.setattr(live_pricing, "fetch_openrouter_models", lambda: None)
        monkeypatch.setattr(
            live_pricing, "fetch_openrouter_decision_models", lambda: None
        )
        summary = live_pricing.refresh_caches(region="us-west-2")
        assert "error" in summary["bedrock"]
        assert "error" in summary["openrouter"]
        assert "error" in summary["decisions"]
        assert "fetch failed" in cost_context.refresh_report(summary)
        stale = live_pricing.bedrock_live_price(
            "mistral.mistral-large-3-675b-instruct", "us-west-2"
        )
        assert stale is not None and stale[0] == pytest.approx(0.50)

    def test_refresh_disabled(self, monkeypatch):
        monkeypatch.setenv("STRANDS_CODE_NO_LIVE_PRICING", "1")
        assert live_pricing.refresh_caches(region="us-west-2") == {"disabled": True}
        assert "disabled" in cost_context.refresh_report({"disabled": True})


class TestPriceTable:
    def _prime(self, monkeypatch):
        _fake_fetch(monkeypatch)
        _fake_openrouter(monkeypatch)
        live_pricing.refresh_caches(region="us-west-2")

    def test_rows_from_caches_plus_static(self, monkeypatch):
        self._prime(monkeypatch)
        table = cost_context.price_table(region="us-west-2")
        assert "mistral-large-3-675b-instruct" in table
        assert "in $0.5/1M, out $1.5/1M" in table
        assert "qwen/qwen3-32b" in table
        assert "Static fallback:" in table
        assert "claude-haiku-" in table

    def test_filter_narrows(self, monkeypatch):
        self._prime(monkeypatch)
        table = cost_context.price_table("mistral", region="us-west-2")
        assert "mistral-large-3" in table
        assert "qwen/qwen3-32b" not in table
        assert "claude3haiku" not in table

    def test_missing_caches_hint_without_fetch(self, monkeypatch):
        def _boom(*_a, **_k):
            raise AssertionError("table must not fetch")

        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", _boom)
        monkeypatch.setattr(live_pricing, "fetch_openrouter_models", _boom)
        table = cost_context.price_table(region="us-west-2")
        assert "/cost refresh to fetch" in table
        assert "Static fallback:" in table

    def test_row_cap(self, monkeypatch):
        rows = [(f"USW2-Model{i:02d}-input-tokens", "0.0010000000") for i in range(45)]
        rows += [
            (f"USW2-Model{i:02d}-output-tokens", "0.0020000000") for i in range(45)
        ]
        _fake_fetch(monkeypatch, rows)
        _fake_openrouter(monkeypatch, models=[])
        live_pricing.refresh_caches(region="us-west-2")
        table = cost_context.price_table(region="us-west-2")
        assert "…and 5 more" in table


class TestOpenAIAnthropicLivePricing:
    @staticmethod
    def _assert_cache_rates(entry: dict[str, Any] | None, *, window: float) -> None:
        assert entry is not None
        assert entry["cache_read"] == pytest.approx(0.10)
        assert entry["cache_write"] == pytest.approx(2.50)
        assert entry["window"] == window

    def test_litellm_entry_bare_tails_and_cache_rates(self, monkeypatch):
        _fake_litellm(
            monkeypatch,
            {
                "gpt-6.1-sol": {
                    "input_cost_per_token": 2.0e-6,
                    "output_cost_per_token": 10.0e-6,
                    "cache_read_input_token_cost": 1.0e-7,
                    "cache_creation_input_token_cost": 2.5e-6,
                    "max_input_tokens": 922000,
                },
                "claude-sonnet-5-5": {
                    "input_cost_per_token": 2.0e-6,
                    "output_cost_per_token": 10.0e-6,
                    "cache_read_input_token_cost": 1.0e-7,
                    "cache_creation_input_token_cost": 2.5e-6,
                    "max_input_tokens": 1000000,
                },
            },
        )
        openai_hit = live_pricing.litellm_entry("openai/gpt-6.1-sol")
        self._assert_cache_rates(openai_hit, window=922000.0)
        assert openai_hit is not None
        assert openai_hit["in"] == pytest.approx(2.0)
        assert openai_hit["out"] == pytest.approx(10.0)
        self._assert_cache_rates(
            live_pricing.litellm_entry("anthropic/claude-sonnet-5-5"), window=1000000.0
        )

    def test_store_anthropic_models_cache_roundtrip_ttl_and_kill_switch(
        self, monkeypatch
    ):
        live_pricing.store_anthropic_models(
            [
                {
                    "id": "claude-custom-test",
                    "max_input_tokens": 512000,
                    "max_tokens": 64000,
                    "retires_at": "2027-01-15T00:00:00Z",
                }
            ]
        )
        cache = live_pricing.anthropic_models_cache()
        assert "claude-custom-test" in cache
        entry = live_pricing.anthropic_model_entry("anthropic/claude-custom-test")
        assert entry is not None and entry["max_input_tokens"] == 512000
        assert entry["retires_at"] == "2027-01-15T00:00:00Z"
        assert cost_context.window_for("anthropic/claude-custom-test") == 512000

        # Expired cache returns empty
        path = live_pricing._cache_dir() / live_pricing.ANTHROPIC_MODELS_CACHE_FILE
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["fetched_at"] = 0
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert live_pricing.anthropic_models_cache() == {}
        assert (
            live_pricing.anthropic_model_entry("anthropic/claude-custom-test") is None
        )

        # Corrupt JSON fails soft
        path.write_text("{corrupt", encoding="utf-8")
        assert live_pricing.anthropic_models_cache() == {}

        # Kill switch prevents both writes and reads
        monkeypatch.setenv("STRANDS_CODE_NO_LIVE_PRICING", "1")
        live_pricing.store_anthropic_models(
            [{"id": "claude-blocked", "max_input_tokens": 999999}]
        )
        assert live_pricing.anthropic_models_cache() == {}
        assert live_pricing.anthropic_model_entry("anthropic/claude-blocked") is None

    def test_cache_helpers_refuse_symlinks_and_set_0600_mode(self, tmp_path):
        victim = tmp_path / "victim.txt"
        victim.write_text('{"models": {"evil": {}}}', encoding="utf-8")
        link = tmp_path / "cache-link.json"
        link.symlink_to(victim)

        assert live_pricing._read_cache(link) is None
        live_pricing._write_cache(link, {"fetched_at": 1, "models": {}})
        assert victim.read_text(encoding="utf-8") == '{"models": {"evil": {}}}'

        regular = tmp_path / "sub" / "regular.json"
        live_pricing._write_cache(regular, {"fetched_at": 1, "models": {}})
        assert live_pricing._read_cache(regular) == {"fetched_at": 1, "models": {}}
        assert (regular.stat().st_mode & 0o777) == 0o600

    def test_nyquist_litellm_symlink_guards(self, monkeypatch, tmp_path):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))

        victim = tmp_path / "victim.json"
        victim.write_text("safe", encoding="utf-8")
        (tmp_path / "target.json.tmp").symlink_to(victim)
        target = tmp_path / "target.json"
        live_pricing._write_cache(target, {"k": 1})
        assert victim.read_text(encoding="utf-8") == "safe"
        assert target.exists() and (target.stat().st_mode & 0o777) == 0o600

        real_dir = tmp_path / "real-cache"
        real_dir.mkdir()
        linked_dir = tmp_path / "linked-cache"
        linked_dir.symlink_to(real_dir)
        live_pricing._write_cache(linked_dir / "nested.json", {"k": 2})
        assert not (real_dir / "nested.json").exists()

    def test_nyquist_region_guards(self, monkeypatch, tmp_path):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
        monkeypatch.setenv("AWS_REGION", "../../evil")
        assert live_pricing.resolve_region() is None
        assert live_pricing.resolve_region("us-east-1/../../x") is None
        assert (
            live_pricing.bedrock_live_price("anthropic.claude-sonnet-4-6", "../../evil")
            is None
        )
        assert live_pricing.cached_tables("../../evil")["region"] is None
        summary = live_pricing.refresh_caches(region="../../evil")
        assert summary["bedrock"]["error"] == "no valid region resolved"
        assert not (tmp_path.parent / "evil").exists()

    def test_nyquist_malformed_litellm_and_anthropic_cache_edges(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
        assert (
            live_pricing._parse_litellm_entry(
                {"input_cost_per_token": "bad", "output_cost_per_token": 0.01}
            )
            is None
        )
        live_pricing.store_anthropic_models([{"id": "   "}, "not-a-dict"])
        cache_path = tmp_path / live_pricing.ANTHROPIC_MODELS_CACHE_FILE
        assert not cache_path.exists()
        cache_path.write_text(
            json.dumps({"fetched_at": "bad-ts", "models": {"x": {"id": "x"}}}),
            encoding="utf-8",
        )
        assert live_pricing.anthropic_models_cache() == {}

    def test_meta_litellm_entry_keys(self):
        keys = live_pricing._litellm_keys("meta/muse-spark-1.3-contributor")
        assert keys[0] == "meta/muse-spark-1.3-contributor"
        assert "bedrock/meta/muse-spark-1.3-contributor" not in keys
        assert "meta/muse-ember-1.0" in live_pricing._litellm_keys("muse-ember-1.0")
        assert live_pricing._litellm_keys("meta/muse-spark-1.3") == [
            "meta/muse-spark-1.3",
            "muse-spark-1.3",
        ]
        assert "meta/muse-spark-1.3" in live_pricing._litellm_keys("muse-spark-1.3")

    def test_meta_bundled_and_fake_muse_rates(self, monkeypatch):
        contrib = live_pricing.litellm_entry("meta/muse-spark-1.3-contributor")
        assert contrib is not None
        assert contrib["in"] == pytest.approx(0.10)
        assert contrib["cache_read"] == pytest.approx(0.002)
        assert contrib["out"] == pytest.approx(0.20)
        assert contrib["window"] == 1_048_576.0

        _fake_litellm(
            monkeypatch,
            {
                "meta/muse-wonder-1.0": {
                    "input_cost_per_token": 4.0e-6,
                    "output_cost_per_token": 20.0e-6,
                    "cache_read_input_token_cost": 2.0e-7,
                    "max_input_tokens": 1_048_576,
                }
            },
        )
        wonder = live_pricing.litellm_entry("meta/muse-wonder-1.0")
        assert wonder is not None
        assert wonder["cache_read"] == pytest.approx(0.20)
        assert wonder["window"] == 1_048_576.0


class TestLivePricingAuditParity:
    def test_cache_dir_uses_platformdirs_without_override(self, monkeypatch):
        from pathlib import Path

        import platformdirs

        monkeypatch.delenv("STRANDS_CODE_CACHE_DIR", raising=False)
        monkeypatch.setattr(
            platformdirs,
            "user_cache_dir",
            lambda app: f"/tmp/xdg-cache/{app}",
        )
        assert live_pricing._cache_dir() == Path("/tmp/xdg-cache/strands-code")

    def test_bedrock_prefix_and_arn_litellm_tail_lookup(self, monkeypatch):
        keys_bedrock = live_pricing._litellm_keys(
            "bedrock/global.anthropic.claude-sonnet-4-6"
        )
        assert "global.anthropic.claude-sonnet-4-6" in keys_bedrock
        assert "bedrock/global.anthropic.claude-sonnet-4-6" in keys_bedrock

        arn = "arn:aws:bedrock:us-west-2:123456789012:application-inference-profile/claude-sonnet-4-6"
        keys_arn = live_pricing._litellm_keys(arn)
        assert "claude-sonnet-4-6" in keys_arn
        assert "bedrock/claude-sonnet-4-6" in keys_arn

        _fake_litellm(
            monkeypatch,
            {
                "global.anthropic.claude-sonnet-4-6": {
                    "input_cost_per_token": 3.0e-6,
                    "output_cost_per_token": 15.0e-6,
                    "max_input_tokens": 200000,
                },
                "bedrock/claude-sonnet-4-6": {
                    "input_cost_per_token": 3.0e-6,
                    "output_cost_per_token": 15.0e-6,
                    "max_input_tokens": 200000,
                },
            },
        )
        hit_prefix = live_pricing.litellm_entry(
            "bedrock/global.anthropic.claude-sonnet-4-6"
        )
        assert hit_prefix is not None and hit_prefix["in"] == pytest.approx(3.0)
        hit_arn = live_pricing.litellm_entry(arn)
        assert hit_arn is not None and hit_arn["in"] == pytest.approx(3.0)

    def test_wave5_anthropic_models_cache_rejects_nan_timestamp(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
        (tmp_path / live_pricing.ANTHROPIC_MODELS_CACHE_FILE).write_text(
            '{"fetched_at": NaN, "models": {"claude-sonnet-5-5": {"max_input_tokens": 1000}}}',
            encoding="utf-8",
        )
        assert live_pricing.anthropic_models_cache() == {}


class TestCost03FailSoftPricingAndSentinels:
    @pytest.mark.parametrize(
        "raw_fetched_at",
        ["null", '"bad"', "NaN", "Infinity", "true"],
    )
    def test_corrupt_fetched_at_fails_soft_across_caches(
        self, tmp_path, monkeypatch, raw_fetched_at
    ):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
        monkeypatch.setattr(live_pricing, "fetch_bedrock_records", lambda _r: None)
        monkeypatch.setattr(live_pricing, "fetch_openrouter_models", lambda: None)

        (tmp_path / "bedrock-pricing-us-west-2.json").write_text(
            f'{{"fetched_at": {raw_fetched_at}, "publication": "2026-01-01", '
            '"prices": {"claudesonnet55": {"name": "claude-sonnet-5-5", "in": 2.0, "out": 10.0}}}',
            encoding="utf-8",
        )
        (tmp_path / "openrouter-models.json").write_text(
            f'{{"fetched_at": {raw_fetched_at}, '
            '"models": {"qwen/qwen3-32b": {"in": 0.08, "out": 0.28, "window": 131072}}}',
            encoding="utf-8",
        )

        hit = live_pricing.bedrock_live_price("claude-sonnet-5-5", "us-west-2")
        assert hit is not None and hit[:2] == (2.0, 10.0)
        or_hit = live_pricing.openrouter_entry("openrouter/qwen/qwen3-32b")
        assert or_hit is not None and or_hit["in"] == pytest.approx(0.08)
        assert cost_context.price_for("openrouter/qwen/qwen3-32b") == pytest.approx(
            (0.08, 0.28)
        )
        table = cost_context.price_table(region="us-west-2")
        assert "(stale)" in table
        assert "fetched ?" in table

    def test_openrouter_negative_and_non_finite_prices_preserve_window_only(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
        models = [
            {
                "id": "openrouter/auto",
                "context_length": 2_000_000,
                "pricing": {"prompt": "-1", "completion": "-1"},
            },
            {
                "id": "nan/model",
                "context_length": 64_000,
                "pricing": {"prompt": "nan", "completion": "inf"},
            },
            {
                "id": "bool/model",
                "context_length": True,
                "pricing": {"prompt": True, "completion": 0},
            },
            {"id": "broken/entry", "pricing": {"prompt": "n/a"}},
            {
                "id": "qwen/qwen3-32b:free",
                "context_length": 131_072,
                "pricing": {"prompt": "0", "completion": "0"},
            },
        ]
        entries = live_pricing._models_entries(models)
        assert entries["openrouter/auto"] == {"window": 2_000_000.0}
        assert entries["nan/model"] == {"window": 64_000.0}
        assert "bool/model" not in entries
        assert "broken/entry" not in entries
        assert entries["qwen/qwen3-32b:free"] == {
            "in": 0.0,
            "out": 0.0,
            "window": 131_072.0,
        }

        monkeypatch.setattr(
            live_pricing, "fetch_openrouter_models", lambda: list(models)
        )
        assert cost_context.price_for("litellm/openrouter/openrouter/auto") is None
        assert (
            cost_context.window_for("litellm/openrouter/openrouter/auto") == 2_000_000
        )

    def test_litellm_and_bedrock_reject_negative_nonfinite_and_bool_prices(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))

        assert live_pricing._parse_litellm_entry(
            {
                "input_cost_per_token": -1,
                "output_cost_per_token": -1,
                "max_input_tokens": 200_000,
            }
        ) == {"window": 200_000.0}
        assert live_pricing._parse_litellm_entry(
            {
                "input_cost_per_token": float("nan"),
                "output_cost_per_token": float("inf"),
                "max_input_tokens": 128_000,
            }
        ) == {"window": 128_000.0}
        assert (
            live_pricing._parse_litellm_entry(
                {"input_cost_per_token": True, "max_input_tokens": 1000}
            )
            is None
        )
        assert live_pricing._parse_litellm_entry(
            {"input_cost_per_token": 1e-6, "max_input_tokens": True}
        ) == {"in": pytest.approx(1.0)}
        assert (
            live_pricing._parse_litellm_entry(
                {"input_cost_per_token": "bad", "output_cost_per_token": 0.01}
            )
            is None
        )

        # Bedrock _first_valid_dimension_price rejects negative, NaN, bool
        terms = {
            "t_neg": {
                "priceDimensions": {
                    "d1": {"unit": "1M tokens", "pricePerUnit": {"USD": "-5"}},
                    "d2": {"unit": "1M tokens", "pricePerUnit": {"USD": "NaN"}},
                    "d3": {"unit": "1M tokens", "pricePerUnit": {"USD": True}},
                    "d4": {"unit": "1M tokens", "pricePerUnit": {"USD": "1.25"}},
                }
            }
        }
        assert live_pricing._first_valid_dimension_price(terms) == pytest.approx(1.25)

        # bedrock_live_price rejects negative / non-numeric / bool slot prices
        (tmp_path / "bedrock-pricing-us-west-2.json").write_text(
            json.dumps(
                {
                    "fetched_at": 9_999_999_999.0,
                    "prices": {
                        "negmodel": {"name": "neg", "in": -1.0, "out": 2.0},
                        "badmodel": {"name": "bad", "in": "n/a", "out": 2.0},
                        "boolmodel": {"name": "bool", "in": True, "out": 2.0},
                    },
                }
            ),
            encoding="utf-8",
        )
        assert live_pricing.bedrock_live_price("negmodel", "us-west-2") is None
        assert live_pricing.bedrock_live_price("badmodel", "us-west-2") is None
        assert live_pricing.bedrock_live_price("boolmodel", "us-west-2") is None

    def test_nyquist_openrouter_parse_and_cache_miss_edges(self, tmp_path, monkeypatch):
        from strands_code_cli.cost import live_pricing

        assert live_pricing._parse_openrouter_entry("bad") is None
        assert live_pricing._parse_openrouter_entry({"id": 123, "pricing": {}}) is None
        monkeypatch.delenv("STRANDS_CODE_NO_LIVE_PRICING", raising=False)
        monkeypatch.setenv("STRANDS_CODE_CACHE_DIR", str(tmp_path))
        monkeypatch.setattr(live_pricing, "fetch_openrouter_models", lambda: None)
        (tmp_path / "openrouter-models.json").write_text(
            json.dumps(
                {
                    "fetched_at": 9_999_999_999.0,
                    "models": {"other": {"in": 1.0, "out": 2.0}},
                }
            ),
            encoding="utf-8",
        )
        assert live_pricing.openrouter_entry("openrouter/missing") is None
