"""Fixed fictional hosted-conversation requests use the existing offline governed path."""

from __future__ import annotations

import asyncio
import json
import socket
from types import SimpleNamespace

import pytest
from src import brain_server
from src.actions.action_result import ActionResult
from src.connections.connections_store import ConnectionsStore
from src.governor.disclosure_policy import JsonlDisclosureEvidenceSink, VerifiedLocalEvidenceTarget
from src.governor.exceptions import NetworkMediatorError
from src.governor.governor_mediator import GovernorMediator
from src.governor.network_mediator import OfflineNetworkMediator
from src.ledger.writer import LedgerWriter
from src.providers.synthetic_hosted_pilot import (
    CONVERSATION_CALLER,
    CONVERSATION_FIXTURES,
    CONVERSATION_PURPOSE,
    CONVERSATION_RETURN_PROMPT,
    CONVERSATION_SCIENCE_PROMPT,
    CONVERSATION_STORY_PROMPT,
    FICTIONAL_STORIES,
    PROPOSED_MODEL,
    SYNTHETIC_KEY,
    prepare_offline_conversation_pilot,
)
from src.settings.runtime_settings_store import RuntimeSettingsStore
from src.usage.provider_usage_store import ProviderUsageStore
from src.websocket.session_handler import _offline_hosted_usage_meta
from tests.phase45._synthetic_credential_protector import SyntheticCredentialProtector
from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket


@pytest.fixture
def conversation_pilot(monkeypatch, tmp_path):
    monkeypatch.delenv("NOVA_RUNTIME_PROFILE", raising=False)
    settings = RuntimeSettingsStore(tmp_path / "settings.json")
    settings.set_permission("external_reasoning_enabled", True, source="test")
    settings.set_permission("metered_openai_enabled", True, source="test")
    monkeypatch.setattr("src.executors.external_reasoning_executor.runtime_settings_store", settings)

    credentials = ConnectionsStore(
        tmp_path / "credentials.json", protector=SyntheticCredentialProtector(),
        inject_environment=False,
    )
    credentials.save_key("openai", SYNTHETIC_KEY)
    usage = ProviderUsageStore(tmp_path / "usage.json", pilot_container=tmp_path / "container")
    usage.initialize_pilot(
        ceiling_nanos=610_000_000, model=PROPOSED_MODEL,
        context_token_bound=400_000, output_token_bound=64,
        input_nanos_per_token=750, output_nanos_per_token=4_500,
    )

    evidence_path = tmp_path / "disclosure.jsonl"
    evidence = JsonlDisclosureEvidenceSink(
        VerifiedLocalEvidenceTarget(evidence_path, locality_verified=True)
    )
    sends = []
    dns_calls = []

    def dns(*args, **kwargs):
        dns_calls.append(args)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def send(**kwargs):
        assert kwargs["allow_redirects"] is False
        assert kwargs["json"]["model"] == PROPOSED_MODEL
        assert kwargs["json"]["store"] is False
        assert kwargs["json"]["max_output_tokens"] == 64
        assert kwargs["json"]["reasoning"] == {"effort": "none"}
        assert kwargs["headers"]["Authorization"] == f"Bearer {SYNTHETIC_KEY}"
        sends.append(kwargs["json"])
        text = (
            "Photosynthesis converts light into stored chemical energy in plants."
            if len(sends) == 1
            else "The Fictional Harbor Gazette said the library will close at 6 PM on Saturdays during January."
        )
        data = {
            "model": PROPOSED_MODEL, "service_tier": "default", "status": "completed",
            "error": None, "incomplete_details": None, "output_text": text,
            "usage": {"input_tokens": 40, "output_tokens": 12, "total_tokens": 52},
        }
        return SimpleNamespace(
            status_code=200, content=b"{}", text="{}", is_redirect=False,
            is_permanent_redirect=False, raise_for_status=lambda: None,
            json=lambda: data,
        )

    pilot = prepare_offline_conversation_pilot(
        enabled=True, credentials=credentials, usage=usage, evidence_sink=evidence,
        mock_session_factory=lambda: SimpleNamespace(request=send), mock_resolve_host=dns,
    )
    assert pilot is not None
    assert isinstance(pilot._mediator, OfflineNetworkMediator)
    pilot._mediator.ledger = LedgerWriter(tmp_path / "network.jsonl")
    monkeypatch.setattr(brain_server.RUNTIME_GOVERNOR, "_ledger", LedgerWriter(tmp_path / "governor.jsonl"))
    monkeypatch.setattr(brain_server.RUNTIME_GOVERNOR, "synthetic_hosted_pilot", pilot)
    return SimpleNamespace(
        pilot=pilot, credentials=credentials, usage=usage, sends=sends,
        dns_calls=dns_calls, evidence_path=evidence_path, root=tmp_path,
        governor=brain_server.RUNTIME_GOVERNOR,
    )


def _invoke(state, fixture, sequence):
    return GovernorMediator.invoke_synthetic_hosted_turn(
        state.governor, fixture, session_id="fictional-session",
        turn_id=f"ui-turn-1-{sequence}", activity_origin="user_action",
    )


def _install_fictional_news_context(monkeypatch):
    async def fictional_news(_governor, command, _session_id, **_kwargs):
        assert command == "news"
        return 56, ActionResult.ok(
            "Two fictional headlines loaded.", capability_id=56,
            data={"widget": {"type": "news", "items": list(FICTIONAL_STORIES)}},
        )

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", fictional_news)
    monkeypatch.setattr("src.llm.llm_manager.llm_manager.health_check", lambda: False)
    monkeypatch.setattr(
        "src.memory.governed_memory_store.GovernedMemoryStore.list_items",
        lambda self, **kwargs: [],
    )


def _turn_frames(ws, sequence):
    return [
        frame for frame in ws.sent_messages
        if frame.get("turn_id") == f"ui-turn-1-{sequence}"
        and frame.get("type") in {"chat", "chat_done"}
    ]


def _run_normal_science_turn():
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "news", "turn_id": "ui-turn-1-1"},
        {"type": "chat", "text": CONVERSATION_STORY_PROMPT, "turn_id": "ui-turn-1-2"},
        {"type": "chat", "text": CONVERSATION_SCIENCE_PROMPT, "turn_id": "ui-turn-1-3"},
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))
    return ws


def test_conversation_factory_is_default_off_and_accepts_only_isolated_inputs():
    assert prepare_offline_conversation_pilot() is None
    with pytest.raises(ValueError, match="isolated credentials"):
        prepare_offline_conversation_pilot(enabled=True)


def test_two_fixed_conversation_turns_use_governor_and_durable_accounting(conversation_pilot):
    state = conversation_pilot
    assert state.pilot.is_offline_conversation_pilot is True
    assert state.pilot.allowed_fixtures == frozenset({"fictional_science", "fictional_story_return"})
    assert FICTIONAL_STORIES[1]["source"] == "Fictional Harbor Gazette"

    science = _invoke(state, "fictional_science", 1)
    returned = _invoke(state, "fictional_story_return", 2)
    third = _invoke(state, "fictional_science", 3)
    assert science is not None and science.success
    assert returned is not None and returned.success
    assert third is not None and third.success is False
    assert third.structured_data["hosted_attempt_state"] == "denied"
    assert len(state.sends) == len(state.dns_calls) == 2
    assert [len(payload["input"]) for payload in state.sends] == [3, 4]
    assert state.sends[0]["input"][-1]["content"][0]["text"] == CONVERSATION_FIXTURES["fictional_science"][-1]
    assert state.sends[1]["input"][-1]["content"][0]["text"] == CONVERSATION_FIXTURES["fictional_story_return"][-1]
    assert "Fictional Harbor Gazette" in json.dumps(state.sends[1])

    attempts = json.loads((state.root / "usage.json").read_text())["pilot"]["attempts"]
    assert len(attempts) == 2
    assert all(entry["settled"] == 84_000 for entry in attempts.values())
    disclosure = [json.loads(line) for line in state.evidence_path.read_text().splitlines()]
    assert [row["decision"] for row in disclosure] == ["allow", "allow"]
    assert all(row["caller"] == CONVERSATION_CALLER for row in disclosure)
    assert all(row["purpose"] == CONVERSATION_PURPOSE for row in disclosure)
    assert SYNTHETIC_KEY not in state.evidence_path.read_text()


def test_unlisted_fixture_and_rotated_credential_do_not_reach_network(conversation_pilot):
    state = conversation_pilot
    assert _invoke(state, "unlisted", 1) is None
    state.credentials.save_key("openai", SYNTHETIC_KEY)
    refused = _invoke(state, "fictional_science", 2)
    assert refused is not None and refused.success is False
    assert refused.structured_data["hosted_attempt_state"] == "denied"
    assert state.sends == state.dns_calls == []


@pytest.mark.parametrize("alteration", ["context", "prompt", "model", "store"])
def test_altered_conversation_payload_is_denied_before_io(
    conversation_pilot, monkeypatch, alteration,
):
    """The admitted fixture must still match the bytes selected for this turn."""

    state = conversation_pilot
    original_request = state.pilot._mediator.request

    def altered_request(capability, method, url, **kwargs):
        payload = kwargs["json_payload"]
        if alteration == "context":
            payload["input"][0]["content"][0]["text"] = "Unapproved context."
        elif alteration == "prompt":
            payload["input"][-1]["content"][0]["text"] = "Unapproved prompt."
        elif alteration == "model":
            payload["model"] = "unapproved-model"
        else:
            payload["store"] = True
        return original_request(capability, method, url, **kwargs)

    monkeypatch.setattr(state.pilot._mediator, "request", altered_request)
    denied = _invoke(state, "fictional_science", 1)
    assert denied is not None and denied.success is False
    assert denied.structured_data["hosted_attempt_state"] == "denied"
    assert state.sends == state.dns_calls == []


def test_conversation_receipts_exclude_fixture_text_and_credential(conversation_pilot):
    state = conversation_pilot
    assert _invoke(state, "fictional_science", 1).success
    assert _invoke(state, "fictional_story_return", 2).success

    receipts = "\n".join(
        (state.root / name).read_text(encoding="utf-8")
        for name in ("disclosure.jsonl", "network.jsonl", "governor.jsonl")
    )
    sensitive_values = (
        SYNTHETIC_KEY,
        CONVERSATION_STORY_PROMPT,
        CONVERSATION_SCIENCE_PROMPT,
        CONVERSATION_RETURN_PROMPT,
        FICTIONAL_STORIES[0]["title"],
        FICTIONAL_STORIES[1]["title"],
        FICTIONAL_STORIES[1]["summary"],
    )
    assert all(value not in receipts for value in sensitive_values)


def test_normal_websocket_conversation_uses_only_two_fixed_offline_requests(
    conversation_pilot, monkeypatch,
):
    state = conversation_pilot
    _install_fictional_news_context(monkeypatch)
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "news", "turn_id": "ui-turn-1-1"},
        {"type": "chat", "text": CONVERSATION_STORY_PROMPT, "turn_id": "ui-turn-1-2"},
        {"type": "chat", "text": CONVERSATION_SCIENCE_PROMPT, "turn_id": "ui-turn-1-3"},
        {"type": "chat", "text": CONVERSATION_RETURN_PROMPT, "turn_id": "ui-turn-1-4"},
        {"type": "chat", "text": CONVERSATION_RETURN_PROMPT, "turn_id": "ui-turn-1-5"},
        {"type": "synthetic_hosted_chat", "fixture": "fictional_science", "turn_id": "ui-turn-1-6"},
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))

    replies = _chat_messages(ws)
    assert len(replies) >= 6, replies
    story, science, returned, third = replies[-4:]
    assert FICTIONAL_STORIES[1]["title"] in story
    assert FICTIONAL_STORIES[1]["source"] in story
    assert "Photosynthesis converts light" in science
    assert "Fictional Harbor Gazette said" in returned
    assert "January" in returned
    assert "denied before transmission" in third
    assert len(state.sends) == len(state.dns_calls) == 2
    assert CONVERSATION_SCIENCE_PROMPT in json.dumps(state.sends[0])
    assert CONVERSATION_RETURN_PROMPT in json.dumps(state.sends[1])
    assert "Fictional Harbor Gazette" in json.dumps(state.sends[1])
    denial = [frame for frame in ws.sent_messages if frame.get("type") == "synthetic_hosted_result"]
    assert len(denial) == 1 and denial[0]["hosted_attempt_state"] == "denied"
    assert denial[0]["cost_nanos"] == 0
    for sequence, attempt_state, success, cost in (
        (3, "settled", True, 84_000),
        (4, "settled", True, 84_000),
        (5, "denied", False, 0),
    ):
        frames = _turn_frames(ws, sequence)
        assert [frame["type"] for frame in frames] == ["chat", "chat_done"]
        assert frames[0]["usage_meta"] == frames[1]["usage_meta"]
        meta = frames[0]["usage_meta"]
        assert meta["route_label"] == "Offline hosted simulation"
        assert meta["hosted_attempt_state"] == attempt_state
        assert meta["hosted_response_success"] is success
        assert meta["cost_nanos"] == cost
        assert "estimated_cost_usd" not in meta
        if success:
            assert "modeled usage $0.000084000" in meta["summary"]
            assert "not a provider billing receipt" in meta["summary"]
        else:
            assert "no settled usage" in meta["summary"]


def test_normal_websocket_marks_uncertain_hosted_outcome_without_cost_claim(
    conversation_pilot, monkeypatch,
):
    state = conversation_pilot
    _install_fictional_news_context(monkeypatch)

    def interrupted(*_args, **_kwargs):
        raise NetworkMediatorError("Mock transport interrupted after attempt reservation.")

    monkeypatch.setattr(state.pilot._mediator, "request", interrupted)
    ws = _run_normal_science_turn()

    frames = _turn_frames(ws, 3)
    assert [frame["type"] for frame in frames] == ["chat", "chat_done"]
    assert "unknown" in frames[0]["message"].lower()
    assert frames[0]["usage_meta"] == frames[1]["usage_meta"]
    meta = frames[0]["usage_meta"]
    assert meta["hosted_attempt_state"] == "uncertain"
    assert meta["hosted_response_success"] is False
    assert "unknown" in meta["summary"]
    assert "cost_nanos" not in meta
    assert "estimated_cost_usd" not in meta
    assert state.sends == state.dns_calls == []


def test_normal_websocket_withholds_incomplete_reply_but_shows_settled_modeled_usage(
    conversation_pilot, monkeypatch,
):
    state = conversation_pilot
    _install_fictional_news_context(monkeypatch)

    def incomplete_response(**_kwargs):
        data = {
            "model": PROPOSED_MODEL, "service_tier": "default", "status": "incomplete",
            "error": None, "incomplete_details": {"reason": "max_output_tokens"},
            "output_text": "Unusable partial answer",
            "usage": {"input_tokens": 40, "output_tokens": 12, "total_tokens": 52},
        }
        return SimpleNamespace(
            status_code=200, content=b"{}", text="{}", is_redirect=False,
            is_permanent_redirect=False, raise_for_status=lambda: None, json=lambda: data,
        )

    monkeypatch.setattr(
        state.pilot._mediator, "_session_factory",
        lambda: SimpleNamespace(request=incomplete_response),
    )
    ws = _run_normal_science_turn()

    frames = _turn_frames(ws, 3)
    assert [frame["type"] for frame in frames] == ["chat", "chat_done"]
    assert "did not complete" in frames[0]["message"]
    assert "Unusable partial answer" not in json.dumps(ws.sent_messages)
    assert frames[0]["usage_meta"] == frames[1]["usage_meta"]
    meta = frames[0]["usage_meta"]
    assert meta["hosted_attempt_state"] == "settled"
    assert meta["hosted_response_success"] is False
    assert meta["cost_nanos"] == 84_000
    assert "failed after accounting" in meta["summary"]
    assert "not a provider billing receipt" in meta["summary"]


def test_missing_settlement_cost_cannot_be_presented_as_completed():
    meta = _offline_hosted_usage_meta("settled", None, success=True)
    assert meta["hosted_attempt_state"] == "uncertain"
    assert meta["hosted_response_success"] is False
    assert "cost_nanos" not in meta
