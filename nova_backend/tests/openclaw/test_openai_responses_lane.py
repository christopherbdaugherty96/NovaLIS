import importlib
from contextlib import nullcontext

import pytest
from src.durability.maintenance import exclusive_control_lock
from src.openclaw.agent_runner import OpenClawAgentRunner
from src.openclaw.agent_runtime_store import OpenClawAgentRuntimeStore
from src.providers.openai_responses_lane import (
    OpenAIResponsesLane,
    OpenAIResponsesLaneError,
)
from src.settings.runtime_settings_store import RuntimeSettingsStore
from src.usage.provider_usage_store import ProviderUsageStore


def _install_stores(monkeypatch, tmp_path):
    settings_store = RuntimeSettingsStore(tmp_path / "runtime_settings.json")
    usage_store = ProviderUsageStore(
        tmp_path / "provider_usage.json",
        pilot_container=tmp_path / "container",
        daily_token_budget=4000,
        warning_ratio=0.8,
    )
    lane_module = importlib.import_module("src.providers.openai_responses_lane")
    monkeypatch.setattr(lane_module, "runtime_settings_store", settings_store)
    monkeypatch.setattr(lane_module, "provider_usage_store", usage_store)
    return settings_store, usage_store


def _authorize_synthetic_pilot(store, ceiling=1_000_000):
    store.initialize_pilot(
        ceiling_nanos=ceiling, model="gpt-5.4-mini",
        context_token_bound=2000, output_token_bound=220,
        input_nanos_per_token=100, output_nanos_per_token=200,
    )


def test_openai_lane_blocks_without_key(monkeypatch, tmp_path):
    settings_store, _usage_store = _install_stores(monkeypatch, tmp_path)
    settings_store.set_permission("metered_openai_enabled", True, source="test")
    settings_store.set_provider_policy(routing_mode="budgeted_fallback", source="test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    lane = OpenAIResponsesLane(network=object())
    plan = lane.plan_for_openclaw_fallback()

    assert plan["allowed"] is False
    assert "OPENAI_API_KEY" in plan["reason"]


def test_openai_lane_allows_budgeted_fallback_when_ready(monkeypatch, tmp_path):
    settings_store, _usage_store = _install_stores(monkeypatch, tmp_path)
    settings_store.set_permission("metered_openai_enabled", True, source="test")
    settings_store.set_provider_policy(
        routing_mode="budgeted_fallback",
        preferred_openai_model="gpt-5.4-mini",
        source="test",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")

    lane = OpenAIResponsesLane(network=object())
    plan = lane.plan_for_openclaw_fallback()

    assert plan["allowed"] is True
    assert plan["preferred_model"] == "gpt-5.4-mini"


def test_openai_lane_records_usage_from_response_payload(monkeypatch, tmp_path):
    settings_store, usage_store = _install_stores(monkeypatch, tmp_path)
    _authorize_synthetic_pilot(usage_store)
    settings_store.set_permission("metered_openai_enabled", True, source="test")
    settings_store.set_provider_policy(
        routing_mode="budgeted_fallback",
        preferred_openai_model="gpt-5.4-mini",
        source="test",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")

    class _FakeNetwork:
        def request(self, capability_id, method, url, json_payload=None, headers=None, **_kwargs):
            assert capability_id == 62
            assert method == "POST"
            assert url == "https://api.openai.com/v1/responses"
            assert "Authorization" in (headers or {})
            assert json_payload["model"] == "gpt-5.4-mini"
            return {
                "status_code": 200,
                "data": {
                    "output": [
                        {
                            "content": [
                                {"type": "output_text", "text": "Here is the final task report."}
                            ]
                        }
                    ],
                    "usage": {
                        "input_tokens": 120,
                        "output_tokens": 40,
                        "total_tokens": 160,
                    },
                },
            }

    lane = OpenAIResponsesLane(network=_FakeNetwork())
    result = lane.summarize_task_report(
        prompt="Summarize the morning context.",
        system_prompt="You are Nova.",
        model="gpt-5.4-mini",
        request_id="req-openai-1",
        task_label="Morning Brief",
    )

    assert result["text"] == "Here is the final task report."
    assert result["usage_meta"]["route"] == "openai_metered"
    assert result["usage_meta"]["exact_total_tokens"] == 160
    assert result["usage_meta"]["estimated_cost_usd"] > 0
    assert usage_store.snapshot()["event_count"] == 1


def test_openai_lane_permission_off_denies_before_network(monkeypatch, tmp_path):
    settings_store, _usage_store = _install_stores(monkeypatch, tmp_path)
    settings_store.set_permission("metered_openai_enabled", False, source="test")
    settings_store.set_provider_policy(
        routing_mode="budgeted_fallback",
        preferred_openai_model="gpt-5.4-mini",
        source="test",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-transmitted")
    network_calls = []

    class _NetworkSpy:
        def request(self, *args, **kwargs):
            network_calls.append((args, kwargs))
            return {
                "status_code": 200,
                "data": {"output_text": "This response must not be reachable."},
            }

    lane = OpenAIResponsesLane(network=_NetworkSpy())

    with pytest.raises(OpenAIResponsesLaneError, match="paused in Settings"):
        lane.summarize_task_report(
            prompt="Private task context",
            system_prompt="Private system context",
            model="gpt-5.4-mini",
            request_id="provider-off-direct-call",
        )

    assert network_calls == []


def test_openai_lane_rejects_model_changed_after_plan(monkeypatch, tmp_path):
    settings_store, _usage_store = _install_stores(monkeypatch, tmp_path)
    settings_store.set_permission("metered_openai_enabled", True, source="test")
    settings_store.set_provider_policy(
        routing_mode="budgeted_fallback",
        preferred_openai_model="gpt-5.4-mini",
        source="test",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-transmitted")
    network_calls = []

    class _NetworkSpy:
        def request(self, *args, **kwargs):
            network_calls.append((args, kwargs))
            return {
                "status_code": 200,
                "data": {"output_text": "This response must not be reachable."},
            }

    lane = OpenAIResponsesLane(network=_NetworkSpy())

    with pytest.raises(OpenAIResponsesLaneError, match="changed after routing approval"):
        lane.summarize_task_report(
            prompt="Private task context",
            system_prompt="Private system context",
            model="gpt-5.4",
            request_id="changed-model-direct-call",
        )

    assert network_calls == []

@pytest.mark.parametrize("outcome", ["empty_response", "missing_usage", "uncertain_send"])
def test_pilot_accounts_for_mocked_response_outcomes(monkeypatch, tmp_path, outcome):
    from src.governor.network_mediator import NetworkMediatorError

    settings, usage = _install_stores(monkeypatch, tmp_path)
    settings.set_permission("metered_openai_enabled", True, source="test")
    settings.set_provider_policy(routing_mode="budgeted_fallback", source="test")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    _authorize_synthetic_pilot(usage, ceiling=244000)
    calls = []

    class Network:
        def request(self, *args, **kwargs):
            calls.append(kwargs)
            if outcome == "uncertain_send":
                raise NetworkMediatorError("Synthetic timeout after possible send.")
            if outcome == "missing_usage":
                return {"data": {"output_text": "synthetic"}}
            return {"data": {"usage": {"input_tokens": 2, "output_tokens": 1}}}

    lane = OpenAIResponsesLane(network=Network())
    params = dict(prompt="Synthetic prompt", system_prompt="", model="gpt-5.4-mini")
    with pytest.raises(OpenAIResponsesLaneError):
        lane.summarize_task_report(**params, request_id="first")
    assert len(calls) == 1
    if outcome == "empty_response":
        assert usage.snapshot()["event_count"] == 1
    # The first attempt ID cannot transmit again, even if its usage settled.
    with pytest.raises(OpenAIResponsesLaneError, match="already been used"):
        lane.summarize_task_report(**params, request_id="first")
    with pytest.raises(OpenAIResponsesLaneError, match="ceiling"):
        lane.summarize_task_report(**params, request_id="retry")
    assert len(calls) == 1


def test_reservation_is_required_before_transport(monkeypatch, tmp_path):
    settings, _usage = _install_stores(monkeypatch, tmp_path)
    settings.set_permission("metered_openai_enabled", True, source="test")
    settings.set_provider_policy(routing_mode="budgeted_fallback", source="test")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    lane = OpenAIResponsesLane(network=object())
    with pytest.raises(OpenAIResponsesLaneError, match="accounting requires reconciliation"):
        lane.summarize_task_report(
            prompt="Synthetic", system_prompt="", model="gpt-5.4-mini", request_id="unfunded"
        )

class _TaskReportTransport:
    def __init__(self):
        self.attempt_ids = []

    def request(self, *args, request_id, **kwargs):
        self.attempt_ids.append(request_id)
        return {
            "data": {
                "output_text": "Synthetic task report.",
                "usage": {"input_tokens": 2, "output_tokens": 1},
            },
        }


def _task_report_runner(monkeypatch, tmp_path, transport):
    runner = OpenClawAgentRunner(
        store=OpenClawAgentRuntimeStore(tmp_path / "agent_runtime.json"),
        openai_lane=OpenAIResponsesLane(network=transport),
    )

    async def collect(_template_id):
        return {"market_summary": "Synthetic market update."}

    monkeypatch.setattr(runner, "_collect_payload", collect)
    monkeypatch.setattr(runner, "_summarize_with_local_model", lambda *_: "")
    return runner


@pytest.mark.asyncio
async def test_task_report_attempt_is_scoped_to_run_and_survives_reopen(monkeypatch, tmp_path):
    settings, usage = _install_stores(monkeypatch, tmp_path)
    settings.set_permission("metered_openai_enabled", True, source="test")
    settings.set_provider_policy(routing_mode="budgeted_fallback", source="test")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    _authorize_synthetic_pilot(usage)
    transport = _TaskReportTransport()
    runner = _task_report_runner(monkeypatch, tmp_path, transport)
    first = await runner.run_template("market_watch", triggered_by="test")
    first_id = first["run_record"]["envelope_id"]
    assert first["summary_route"] == "openai_metered"
    assert transport.attempt_ids == [f"openclaw_{first_id}_openai"]

    _, reopened_usage = _install_stores(monkeypatch, tmp_path)
    reopened_usage.reauthorize_pilot()
    runner = _task_report_runner(monkeypatch, tmp_path, transport)
    assert runner._summarize_with_metered_openai(first_id, first["template"], "Synthetic retry") is None
    assert transport.attempt_ids == [f"openclaw_{first_id}_openai"]

    second = await runner.run_template("market_watch", triggered_by="test")
    second_id = second["run_record"]["envelope_id"]
    assert second["summary_route"] == "openai_metered"
    assert second_id != first_id
    assert transport.attempt_ids == [f"openclaw_{first_id}_openai", f"openclaw_{second_id}_openai"]
    assert reopened_usage.snapshot()["event_count"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("denial", ["corrupt", "locked", "ceiling"])
async def test_task_report_completes_locally_when_accounting_denies(monkeypatch, tmp_path, denial):
    settings, usage = _install_stores(monkeypatch, tmp_path)
    settings.set_permission("metered_openai_enabled", True, source="test")
    settings.set_provider_policy(routing_mode="budgeted_fallback", source="test")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    _authorize_synthetic_pilot(usage, ceiling=1)
    path = tmp_path / "provider_usage.json"
    if denial == "corrupt":
        path.write_text("{invalid", encoding="utf-8")
    lock = exclusive_control_lock(path.with_suffix(".write.lock")) if denial == "locked" else nullcontext()
    transport = _TaskReportTransport()
    runner = _task_report_runner(monkeypatch, tmp_path, transport)

    with lock:
        result = await runner.run_template("market_watch", triggered_by="test")

    assert transport.attempt_ids == []
    assert result["run_record"]["status"] == "completed"
    assert result["summary_route"] == "deterministic_fallback"
    assert "could not use a hosted summary" in result["usage_meta"]["summary"]


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["empty", "invalid_text", "missing_usage", "timeout", "disclosure_denied"])
async def test_task_report_fallback_preserves_hosted_execution_history(monkeypatch, tmp_path, outcome):
    from src.governor.exceptions import DisclosureDeniedError, NetworkTransportError

    settings, usage = _install_stores(monkeypatch, tmp_path)
    settings.set_permission("metered_openai_enabled", True, source="test")
    settings.set_provider_policy(routing_mode="budgeted_fallback", source="test")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    _authorize_synthetic_pilot(usage, ceiling=244000)
    sent = []

    class Transport:
        def request(self, *args, request_id, **kwargs):
            if outcome == "disclosure_denied":
                raise DisclosureDeniedError("Synthetic disclosure denial.")
            sent.append(request_id)
            if outcome == "timeout":
                raise NetworkTransportError("Synthetic timeout.")
            if outcome == "missing_usage":
                return {"data": {}}
            return {
                "data": {
                    "output": 12 if outcome == "invalid_text" else [],
                    "usage": {"input_tokens": 2, "output_tokens": 1},
                }
            }

    runner = _task_report_runner(monkeypatch, tmp_path, Transport())
    result = await runner.run_template("market_watch", triggered_by="test")
    meta = result["usage_meta"]
    assert result["run_record"]["status"] == "completed"
    assert result["summary_route"] == meta["route"] == "deterministic_fallback"
    assert result["llm_summary_used"] is False
    store = OpenClawAgentRuntimeStore(tmp_path / "agent_runtime.json")
    assert store.snapshot()["recent_runs"][0]["usage_meta"] == meta
    if outcome == "disclosure_denied":
        assert sent == []
        assert meta["local_only"] is True
        assert meta["metered"] is False
        assert meta["estimated_cost_usd"] == 0
        return

    assert sent == [meta["request_id"]]
    assert meta["local_only"] is False
    assert meta["metered"] is True
    if outcome in {"empty", "invalid_text"}:
        assert meta["hosted_attempt_state"] == "settled"
        assert meta["exact_total_tokens"] == 3
        assert meta["estimated_cost_usd"] == 0.0000004
        assert "Estimated hosted cost" in meta["summary"]
    else:
        assert meta["hosted_attempt_state"] == "uncertain"
        assert meta["estimated_cost_usd"] is None
        assert "Cost is unknown" in meta["summary"]
