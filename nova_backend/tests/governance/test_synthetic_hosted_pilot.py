import hashlib
import json
import os
import socket
from types import SimpleNamespace

import pytest
import requests
from src.connections.connections_store import ConnectionsStore
from src.governor.disclosure_policy import (
    DisclosurePolicy,
    JsonlDisclosureEvidenceSink,
    VerifiedLocalEvidenceTarget,
)
from src.governor.disclosure_transport import disclosure_facts
from src.governor.network_mediator import NetworkMediator, OfflineNetworkMediator
from src.ledger.writer import LedgerWriter
from src.providers.synthetic_hosted_pilot import (
    CALLER,
    FIXTURES,
    MODEL,
    PROPOSED_MODEL,
    PURPOSE,
    SYNTHETIC_KEY,
    SyntheticHostedPilot,
    prepare_live_pilot,
    prepare_proposed_pilot,
)
from src.settings.runtime_settings_store import RuntimeSettingsStore
from src.usage.provider_usage_store import ProviderUsageStore
from starlette.testclient import TestClient
from tests.governance.test_hosted_conversation_disclosure_boundary import (
    DATA,
    INFERENCE,
    TransportClass,
    _grant,
)
from tests.phase45._synthetic_credential_protector import SyntheticCredentialProtector


def receipt_fingerprint(value):
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()[:16]


@pytest.fixture
def pilot_app(monkeypatch, tmp_path, request):
    mode = getattr(request, "param", "original")
    proposed = mode.startswith("proposed")
    from src import brain_server
    from src.llm.llm_manager import llm_manager

    monkeypatch.delenv("NOVA_RUNTIME_PROFILE", raising=False)
    monkeypatch.delenv("SSLKEYLOGFILE", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-key")
    monkeypatch.setattr(brain_server.RUNTIME_GOVERNOR, "_ledger", LedgerWriter(tmp_path / "governor.jsonl"))
    settings = RuntimeSettingsStore(tmp_path / "settings.json")
    settings.set_permission("external_reasoning_enabled", True, source="test")
    settings.set_permission("metered_openai_enabled", True, source="test")
    monkeypatch.setattr("src.executors.external_reasoning_executor.runtime_settings_store", settings)
    credentials = ConnectionsStore(
        tmp_path / "credentials.json", protector=SyntheticCredentialProtector(),
        inject_environment=False,
    )
    credentials.save_key("openai", SYNTHETIC_KEY)
    assert os.environ["OPENAI_API_KEY"] == "unrelated-key"
    usage_path = tmp_path / "usage.json"
    usage = ProviderUsageStore(usage_path, pilot_container=tmp_path / "container")
    usage.initialize_pilot(
        ceiling_nanos=610_000_000 if mode == "proposed" else 100_000,
        model=PROPOSED_MODEL if proposed else MODEL,
        context_token_bound=400_000 if proposed else 500,
        output_token_bound=64,
        input_nanos_per_token=750 if proposed else 10,
        output_nanos_per_token=4_500 if proposed else 20,
    )
    headers = {"Authorization": f"Bearer {SYNTHETIC_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": MODEL, "store": False, "max_output_tokens": 64,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": text}]} for text in FIXTURES["cedar"]],
    }
    facts = disclosure_facts(
        transport=TransportClass.HTTP, method="POST", url=INFERENCE,
        headers=headers, json_payload=payload, capability_id=62,
    )
    policy = DisclosurePolicy(version="step4-mock", grants=(_grant(
        facts=facts, caller=CALLER, purpose=PURPOSE, data=DATA,
    ),))
    evidence = tmp_path / "disclosure.jsonl"
    sends = []
    dns_calls = []
    turn_ids = []
    transport_outcome = SimpleNamespace(kind="normal")

    def dns(*args, **kwargs):
        dns_calls.append(args)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def send(**kwargs):
        assert kwargs["url"] == INFERENCE
        assert kwargs["headers"] == headers
        assert kwargs["allow_redirects"] is False
        assert kwargs["json"]["store"] is False
        receipt = evidence.read_text(encoding="utf-8").splitlines()[-1]
        assert json.loads(receipt)["decision"] == "allow"
        assert SYNTHETIC_KEY not in receipt
        assert "Fictional project" not in receipt
        action = next(
            item
            for item in reversed([json.loads(line) for line in (tmp_path / "governor.jsonl").read_text().splitlines()])
            if item["event_type"] == "ACTION_ATTEMPTED"
        )
        session = action["session_id"]
        pending_turn = turn_ids[len(sends)]
        attempts = json.loads(usage_path.read_text())["pilot"]["attempts"]
        attempt = hashlib.sha256(f"{session}:{pending_turn}".encode()).hexdigest()
        assert "settled" not in attempts[attempt]
        assert attempts[attempt]["reserved"] == (300_288_000 if proposed else 6280)
        if proposed:
            payload = kwargs["json"]
            assert payload["model"] == PROPOSED_MODEL
            assert payload["service_tier"] == "default"
            assert payload["reasoning"] == {"effort": "none"}
            assert payload["truncation"] == "disabled"
            assert payload["max_output_tokens"] == 64
            assert set(payload) == {"model", "input", "store", "service_tier", "reasoning", "truncation", "max_output_tokens"}
        record = json.loads(receipt)
        assert record["request_id"] == receipt_fingerprint(attempt)
        assert record["session_id"] == receipt_fingerprint(session)
        assert record["action_id"] == receipt_fingerprint(action["request_id"])
        sends.append(kwargs["json"])
        if transport_outcome.kind == "timeout":
            raise requests.Timeout("Synthetic timeout.")
        data = {"output_text": "Synthetic advisory reply.", "usage": {"input_tokens": 3, "output_tokens": 2}}
        if proposed:
            data.update(model=PROPOSED_MODEL, service_tier="default", status="completed",
                        error=None, incomplete_details=None)
            data["usage"]["total_tokens"] = 5
            if transport_outcome.kind == "wrong_model":
                data["model"] = MODEL
            elif transport_outcome.kind == "wrong_tier":
                data["service_tier"] = "priority"
            elif transport_outcome.kind == "inconsistent_usage":
                data["usage"]["total_tokens"] = 100
            elif transport_outcome.kind == "out_of_bounds":
                data["usage"].update(output_tokens=65, total_tokens=68)
            elif transport_outcome.kind == "incomplete":
                data.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
            elif transport_outcome.kind == "failed":
                data.update(status="failed", error={"message": "Synthetic provider failure."})
            elif transport_outcome.kind == "cancelled":
                data["status"] = "cancelled"
            elif transport_outcome.kind == "completed_with_error":
                data["error"] = {"message": "Synthetic provider error."}
            elif transport_outcome.kind == "completed_with_incomplete_details":
                data["incomplete_details"] = {"reason": "max_output_tokens"}
            elif transport_outcome.kind in {"queued", "in_progress", "unexpected_status"}:
                data["status"] = transport_outcome.kind
            elif transport_outcome.kind == "missing_status":
                del data["status"]
            elif transport_outcome.kind == "status_list":
                data["status"] = []
            elif transport_outcome.kind == "status_dict":
                data["status"] = {}
        if transport_outcome.kind == "empty":
            data["output_text"] = ""
        elif transport_outcome.kind == "missing_usage":
            del data["usage"]
        return SimpleNamespace(
            status_code=200, content=b"{}", text="{}", is_redirect=False, is_permanent_redirect=False,
            raise_for_status=lambda: None,
            json=lambda: data,
        )

    sink = JsonlDisclosureEvidenceSink(VerifiedLocalEvidenceTarget(evidence, locality_verified=True))
    def mock_session_factory():
        return SimpleNamespace(request=send)

    def build_proposed(accounting):
        composition = prepare_proposed_pilot(
            enabled=True, credentials=credentials, usage=accounting, evidence_sink=sink,
            mock_session_factory=mock_session_factory, mock_resolve_host=dns,
        )
        composition._mediator.ledger = LedgerWriter(tmp_path / "network.jsonl")
        return composition

    if proposed:
        pilot = build_proposed(usage)
        mediator = pilot._mediator
    else:
        mediator = OfflineNetworkMediator(
            session_factory=mock_session_factory, resolve_host=dns,
            disclosure_policy=policy, disclosure_evidence_sink=sink,
        )
        pilot = SyntheticHostedPilot(credentials, usage, mediator)
    mediator.ledger = LedgerWriter(tmp_path / "network.jsonl")

    def unexpected_io(*args, **kwargs):
        pytest.fail("Real DNS or HTTP session attempted during offline acceptance.")

    # Trust-status startup probes the local Ollama loopback endpoint in a
    # background task. It is outside this hosted pilot and must not race the
    # global external-I/O guard after a WebSocket test closes.
    monkeypatch.setattr(llm_manager, "health_check", lambda: False)
    monkeypatch.setattr("src.governor.network_mediator.socket.getaddrinfo", unexpected_io)
    monkeypatch.setattr("src.governor.network_mediator.requests.Session", unexpected_io)
    monkeypatch.setattr(brain_server.RUNTIME_GOVERNOR, "synthetic_hosted_pilot", pilot)
    return SimpleNamespace(
        client=TestClient(brain_server.app), credentials=credentials, mediator=mediator, settings=settings,
        sends=sends, dns_calls=dns_calls, usage_path=usage_path, governor=brain_server.RUNTIME_GOVERNOR,
        turn_ids=turn_ids, outcomes=transport_outcome, usage=usage,
        build_proposed=build_proposed, pilot=pilot, container=tmp_path / "container",
    )


def receive_type(ws, kind):
    for _ in range(50):
        frame = ws.receive_json()
        if frame["type"] == kind:
            return frame
    pytest.fail(f"Missing {kind} frame")


def send_turn(ws, *, turn_id="ui-turn-1-1", fixture="cedar", **extra):
    ws.send_json({"type": "synthetic_hosted_chat", "fixture": fixture, "turn_id": turn_id, **extra})
    return receive_type(ws, "synthetic_hosted_result")


def test_websocket_hosted_first_turn_and_fixture_followup(pilot_app):
    pilot_app.turn_ids[:] = ["ui-turn-1-1", "ui-turn-1-2"]
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        first = send_turn(ws)
        followup = send_turn(ws, turn_id="ui-turn-1-2", fixture="cedar_followup")
        retry = send_turn(ws)
    assert first["success"] and followup["success"], (first, followup)
    assert first["turn_id"] == "ui-turn-1-1" and followup["turn_id"] == "ui-turn-1-2"
    assert retry["success"] is False
    assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 2
    assert pilot_app.sends[-1]["input"][-1]["content"][0]["text"] == FIXTURES["cedar_followup"][1]
    attempts = json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"]
    assert [entry["settled"] for entry in attempts.values()] == [70, 70]


@pytest.mark.parametrize("denial", ["unknown_fixture", "forged_authority", "missing_evidence", "stale_key", "permission"])
def test_websocket_hosted_denial_never_reaches_network(pilot_app, denial):
    params = {}
    if denial == "unknown_fixture":
        params["fixture"] = "Unapproved prompt"
    elif denial == "forged_authority":
        params["activity_origin"] = "user_action"
    elif denial == "missing_evidence":
        pilot_app.mediator._disclosure_evidence_sink = None
    elif denial == "stale_key":
        pilot_app.credentials.save_key("openai", SYNTHETIC_KEY)
    else:
        pilot_app.settings.set_permission("metered_openai_enabled", False, source="test")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        result = send_turn(ws, **params)
        assert result["success"] is False
        assert result["hosted_attempt_state"] == "denied" and result["cost_nanos"] == 0
    assert pilot_app.sends == pilot_app.dns_calls == []


@pytest.mark.parametrize("alteration", ["payload", "destination", "method", "health_only"])
def test_altered_transport_facts_fail_closed(pilot_app, monkeypatch, alteration):
    request = pilot_app.mediator.request

    def altered(capability, method, url, **kwargs):
        if alteration == "payload":
            kwargs["json_payload"]["input"][0]["content"][0]["text"] = "Unapproved content"
        if alteration == "method":
            method = "PUT"
        if alteration == "destination":
            url = "https://api.openai.com/v1/other"
        return request(capability, method, url, **kwargs)

    if alteration == "health_only":
        from tests.governance.test_hosted_conversation_disclosure_boundary import _policy

        monkeypatch.setattr(pilot_app.mediator, "_disclosure_policy", _policy(inference=False))
    monkeypatch.setattr(pilot_app.mediator, "request", altered)
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["success"] is False
    assert pilot_app.sends == pilot_app.dns_calls == []


def test_capability_rejects_background_and_missing_trusted_binding(pilot_app):
    params = {"operation": "synthetic_hosted_chat", "fixture": "cedar"}
    result = pilot_app.governor.handle_governed_invocation(
        62, params, session_id="session", hosted_turn_id="turn", activity_origin="silent_refresh"
    )
    assert not result.success
    result = pilot_app.governor.handle_governed_invocation(
        62, {**params, "hosted_turn_id": "spoof", "session_id": "spoof"},
    )
    assert not result.success
    assert pilot_app.sends == pilot_app.dns_calls == []



def test_synthetic_route_denies_when_pilot_budget_cannot_cover_attempt(pilot_app, monkeypatch, tmp_path):
    usage = ProviderUsageStore(tmp_path / "insufficient.json", pilot_container=tmp_path / "insufficient-container")
    usage.initialize_pilot(
        ceiling_nanos=1, model=MODEL, context_token_bound=500,
        output_token_bound=64, input_nanos_per_token=10, output_nanos_per_token=20,
    )
    pilot = SyntheticHostedPilot(pilot_app.credentials, usage, pilot_app.mediator)
    monkeypatch.setattr(pilot_app.governor, "synthetic_hosted_pilot", pilot)
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["success"] is False
    assert pilot_app.sends == pilot_app.dns_calls == []


def test_synthetic_route_denies_in_trial(pilot_app, monkeypatch):
    monkeypatch.setenv("NOVA_RUNTIME_PROFILE", "trial")
    with pilot_app.client.websocket_connect("/ws") as ws:
        assert send_turn(ws)["success"] is False
    assert pilot_app.sends == pilot_app.dns_calls == []


def test_disconnected_turn_still_settles(pilot_app, monkeypatch):
    pilot_app.turn_ids.append("ui-turn-1-1")
    from threading import Event, Timer
    from time import monotonic, sleep

    entered = Event()
    release = Event()
    real_session = pilot_app.mediator._new_session

    def delayed_session():
        session = real_session()
        real_request = session.request

        def delayed_send(**kwargs):
            entered.set()
            assert release.wait(timeout=5)
            return real_request(**kwargs)

        session.request = delayed_send
        return session

    monkeypatch.setattr(pilot_app.mediator, "_new_session", delayed_session)
    timer = Timer(2, release.set)
    try:
        with pilot_app.client.websocket_connect("/ws") as ws:
            receive_type(ws, "synthetic_hosted_ready")
            ws.send_json({"type": "synthetic_hosted_chat", "fixture": "cedar", "turn_id": "ui-turn-1-1"})
            assert entered.wait(timeout=5)
            ws.send_json({"type": "abandon", "turn_id": "ui-turn-1-1"})
            ws.close()
            timer.start()
    finally:
        release.set()
        timer.cancel()

    deadline = monotonic() + 5
    while monotonic() < deadline:
        attempts = json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"]
        if any(entry.get("settled") == 70 for entry in attempts.values()):
            break
        sleep(0.02)
    else:
        pytest.fail("Abandoned provider attempt did not settle")
    assert len(pilot_app.sends) == 1


@pytest.mark.parametrize("pilot_app", ["original", "proposed"], indirect=True)
def test_dashboard_buttons_run_real_synthetic_turns(pilot_app):
    import anyio
    from tests.browser.dashboard_routes import ORIGIN, install_dashboard_routes

    playwright = pytest.importorskip("playwright.sync_api")
    external_requests = []
    browser_frames = []
    pending = []
    ready_frame = []
    with (
        pilot_app.client.websocket_connect("/ws") as backend,
        playwright.sync_playwright() as driver,
        driver.chromium.launch(headless=True) as browser,
    ):
        context = browser.new_context(service_workers="block")
        install_dashboard_routes(context, external_requests)

        def connect(socket):
            async def matching(kind, turn=None):
                with anyio.fail_after(8):
                    while True:
                        message = await backend._send_rx.receive()
                        backend._raise_on_close(message)
                        frame = json.loads(message["text"])
                        if frame["type"] == kind and frame.get("turn_id") == turn:
                            return json.dumps(frame)

            def forward(raw):
                command = json.loads(raw)
                if command.get("type") != "synthetic_hosted_chat":
                    return
                browser_frames.append(command)
                pilot_app.turn_ids.append(command["turn_id"])
                backend.send_text(raw)
                result = backend.portal.call(matching, "synthetic_hosted_result", command["turn_id"])
                if len(browser_frames) == 3:
                    pending.append(result)
                else:
                    socket.send(result)

            if not ready_frame:
                ready_frame.append(backend.portal.call(matching, "synthetic_hosted_ready"))
            socket.send(ready_frame[0])
            if pending:
                socket.send(pending.pop())
            socket.on_message(forward)

        context.route_web_socket("**/*", connect)
        page = context.new_page()
        page.add_init_script("""
            localStorage.setItem("nova_first_run_done", "1");
            localStorage.setItem("nova_active_page", "chat");
        """)
        page.goto(ORIGIN)
        replies = page.locator("#chat-log .chat-assistant").filter(has_text="Synthetic advisory reply.")
        page.get_by_role("button", name="Hosted pilot: Cedar scenario").click(timeout=8000)
        playwright.expect(replies).to_have_count(1)
        assert replies.last.get_by_role("button").count() == 0
        playwright.expect(replies.last).to_contain_text("Estimated hosted cost")

        pilot_app.outcomes.kind = "timeout"
        page.get_by_role("button", name="Hosted pilot: Cedar follow-up").click()
        playwright.expect(page.locator("#chat-log .chat-assistant").last).to_contain_text("Hosted cost unknown")
        assert [frame["fixture"] for frame in browser_frames] == ["cedar", "cedar_followup"]

        # Hold the third turn's denial until Stop reconnects. No extra provider
        # call is made, and the abandoned reply stays out of the visible chat.
        page.get_by_role("button", name="Hosted pilot: Cedar scenario").click()
        playwright.expect(page.locator("#stop-btn")).to_be_visible()
        page.locator("#stop-btn").click()
        playwright.expect(page.get_by_role("button", name="Hosted pilot: Cedar scenario")).to_be_visible()
        playwright.expect(replies).to_have_count(1)
        playwright.expect(page.locator("#chat-log .chat-assistant").last).to_contain_text("Stopped waiting")

        page.get_by_role("button", name="Hosted pilot: Cedar scenario").click()
        playwright.expect(page.locator("#chat-log .chat-assistant").last).to_contain_text("No provider request sent")
        assert len(pilot_app.sends) == 2
        assert external_requests == []


@pytest.mark.parametrize(
    ("outcome", "state", "cost"),
    [("empty", "settled", 70), ("missing_usage", "uncertain", None), ("timeout", "uncertain", None)],
)
def test_end_to_end_hosted_failure_accounting(pilot_app, outcome, state, cost):
    pilot_app.outcomes.kind = outcome
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        result = send_turn(ws)
    assert not result["success"]
    assert result["hosted_attempt_state"] == state
    assert result["cost_nanos"] == cost
    assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 1
    [reservation] = json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"].values()
    assert reservation.get("settled") == cost
    if cost is None:
        assert "settled" not in reservation


def test_durable_evidence_write_failure_denies_before_io(pilot_app, monkeypatch):
    def broken_append(_):
        raise OSError("Synthetic evidence disk write failure.")

    monkeypatch.setattr(pilot_app.mediator._disclosure_evidence_sink, "append", broken_append)
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        result = send_turn(ws)
    assert not result["success"]
    assert result["hosted_attempt_state"] == "denied"
    assert result["cost_nanos"] == 0
    assert pilot_app.sends == pilot_app.dns_calls == []


def test_synthetic_pilot_rejects_live_mediator(pilot_app):
    with pytest.raises(TypeError, match="offline NetworkMediator"):
        SyntheticHostedPilot(pilot_app.credentials, pilot_app.usage, NetworkMediator())


def test_approved_websocket_turn_enters_governor_mediator(pilot_app, monkeypatch):
    from src.governor.governor_mediator import GovernorMediator

    admit = GovernorMediator.invoke_synthetic_hosted_turn
    calls = []

    def observe(governor, fixture, **authority):
        calls.append((governor, fixture, authority))
        return admit(governor, fixture, **authority)

    monkeypatch.setattr(GovernorMediator, "invoke_synthetic_hosted_turn", staticmethod(observe))
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["success"]
    [(governor, fixture, authority)] = calls
    assert governor is pilot_app.governor
    assert fixture == "cedar"
    assert authority["session_id"]
    assert authority["turn_id"] == "ui-turn-1-1"
    assert authority["activity_origin"] == "user_action"


@pytest.mark.parametrize("denial", ["unknown_fixture", "disabled", "trial", "client_authority"])
def test_mediation_denial_precedes_governor_and_reservation(pilot_app, monkeypatch, denial):
    def reject_dispatch(*args, **kwargs):
        pytest.fail("Rejected synthetic invocation reached the Governor.")

    monkeypatch.setattr(pilot_app.governor, "handle_governed_invocation", reject_dispatch)
    params = {}
    if denial == "unknown_fixture":
        params["fixture"] = "unknown"
    elif denial == "disabled":
        enabled = pilot_app.governor.registry.is_enabled
        monkeypatch.setattr(pilot_app.governor.registry, "is_enabled", lambda cap: cap != 62 and enabled(cap))
    elif denial == "trial":
        monkeypatch.setenv("NOVA_RUNTIME_PROFILE", "trial")
    else:
        params["session_id"] = "forged"

    with pilot_app.client.websocket_connect("/ws") as ws:
        result = send_turn(ws, **params)
    assert not result["success"]
    assert result["hosted_attempt_state"] == "denied"
    assert result["cost_nanos"] == 0
    assert json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"] == {}
    assert pilot_app.dns_calls == pilot_app.sends == []


def test_synthetic_hosted_invocation_requires_explicit_foreground_source(pilot_app, monkeypatch):
    from src.governor.governor_mediator import GovernorMediator

    def reject_dispatch(*args, **kwargs):
        pytest.fail("Background synthetic invocation reached the Governor.")

    monkeypatch.setattr(pilot_app.governor, "handle_governed_invocation", reject_dispatch)
    assert GovernorMediator.invoke_synthetic_hosted_turn(
        pilot_app.governor, "cedar", session_id="session", turn_id="ui-turn-1-1",
        activity_origin="background_read",
    ) is None
    for text in ("synthetic_hosted_chat cedar", '{"type":"synthetic_hosted_chat","fixture":"cedar"}'):
        parsed = GovernorMediator.parse_governed_invocation(text)
        assert getattr(parsed, "capability_id", None) != 62
    assert json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"] == {}
    assert pilot_app.dns_calls == pilot_app.sends == []


def test_rolled_back_accounting_pair_is_denied_before_transport(pilot_app):
    checkpoint = pilot_app.usage_path.with_suffix(".pilot-checkpoint.json")
    old_state = pilot_app.usage_path.read_bytes()
    old_checkpoint = checkpoint.read_bytes()
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["success"]
        latest_state = pilot_app.usage_path.read_bytes()
        latest_checkpoint = checkpoint.read_bytes()
        pilot_app.usage_path.write_bytes(old_state)
        checkpoint.write_bytes(old_checkpoint)
        result = send_turn(ws, turn_id="ui-turn-1-2", fixture="cedar_followup")
        assert result["hosted_attempt_state"] == "denied"
        assert result["cost_nanos"] == 0

        pilot_app.usage_path.write_bytes(latest_state)
        checkpoint.write_bytes(latest_checkpoint)
        pilot_app.turn_ids.append("ui-turn-1-3")
        still_denied = send_turn(ws, turn_id="ui-turn-1-3", fixture="cedar_followup")
        assert still_denied["hosted_attempt_state"] == "denied"
        assert len(pilot_app.dns_calls) == len(pilot_app.sends) == 1

        pilot_app.usage.reauthorize_pilot()
        pilot_app.turn_ids[-1] = "ui-turn-1-4"
        assert send_turn(ws, turn_id="ui-turn-1-4", fixture="cedar_followup")["success"]
        assert len(pilot_app.dns_calls) == len(pilot_app.sends) == 2


def test_network_mediator_http_adapters_do_not_retry():
    with NetworkMediator._new_session() as session:
        for scheme in ("http://", "https://"):
            assert session.get_adapter(scheme).max_retries.total == 0


def test_proposed_composition_has_no_implicit_activation(monkeypatch):
    monkeypatch.setenv("NOVA_HOSTED_PILOT_ENABLED", "1")
    assert prepare_proposed_pilot() is None
    with pytest.raises(ValueError, match="requires isolated"):
        prepare_proposed_pilot(enabled=True)


def test_live_composition_is_default_off_and_requires_isolation(monkeypatch):
    monkeypatch.setenv("NOVA_HOSTED_PILOT_ENABLED", "1")
    assert prepare_live_pilot() is None
    with pytest.raises(ValueError, match="requires isolated"):
        prepare_live_pilot(enabled=True)


@pytest.mark.parametrize("pilot_app", ["proposed"], indirect=True)
def test_live_transport_seam_uses_isolated_key_and_mocked_network(pilot_app, monkeypatch):
    from src.governor.network_mediator import NetworkMediator

    key = "isolated-live-test-key"
    pilot_app.credentials.save_key("openai", key)
    pilot = prepare_live_pilot(
        enabled=True, credentials=pilot_app.credentials, usage=pilot_app.usage,
        evidence_sink=pilot_app.mediator._disclosure_evidence_sink,
        ledger=LedgerWriter(pilot_app.usage_path.parent / "live-network.jsonl"),
    )
    assert type(pilot._mediator) is NetworkMediator
    assert os.environ["OPENAI_API_KEY"] == "unrelated-key"
    assert pilot_app.governor.synthetic_hosted_pilot is pilot_app.pilot
    sends = []

    def send(**kwargs):
        sends.append(kwargs)
        assert kwargs["url"] == "https://api.openai.com/v1/responses"
        assert kwargs["headers"]["Authorization"] == f"Bearer {key}"
        assert kwargs["allow_redirects"] is False
        return SimpleNamespace(
            status_code=200, content=b"{}", is_redirect=False, is_permanent_redirect=False,
            raise_for_status=lambda: None,
            json=lambda: {"model": PROPOSED_MODEL, "service_tier": "default",
                          "status": "completed", "error": None, "incomplete_details": None,
                          "output_text": "Synthetic advisory reply.",
                          "usage": {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5}},
        )

    monkeypatch.setattr(pilot._mediator, "_new_session", lambda: SimpleNamespace(
        request=send, cookies=SimpleNamespace(clear=lambda: None),
    ))
    monkeypatch.setattr(pilot._mediator, "_resolve_host", pilot_app.mediator._resolve_host)
    pilot_app.governor.synthetic_hosted_pilot = pilot
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["cost_nanos"] == 11_250
    assert len(sends) == len(pilot_app.dns_calls) == 1


@pytest.mark.parametrize("pilot_app", ["proposed"], indirect=True)
def test_live_transport_seam_denies_stale_credential_before_io(pilot_app, monkeypatch):
    pilot_app.credentials.save_key("openai", "isolated-live-test-key")
    pilot = prepare_live_pilot(
        enabled=True, credentials=pilot_app.credentials, usage=pilot_app.usage,
        evidence_sink=pilot_app.mediator._disclosure_evidence_sink,
        ledger=LedgerWriter(pilot_app.usage_path.parent / "live-network.jsonl"),
    )
    pilot_app.credentials.save_key("openai", "rotated-test-key")
    monkeypatch.setattr(pilot._mediator, "_new_session", lambda: pytest.fail("HTTP attempted"))
    monkeypatch.setattr(pilot._mediator, "_resolve_host", lambda host: pytest.fail("DNS attempted"))
    pilot_app.governor.synthetic_hosted_pilot = pilot
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["hosted_attempt_state"] == "denied"
    assert json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"] == {}


@pytest.mark.parametrize("pilot_app", ["proposed"], indirect=True)
def test_proposed_contract_only_sends_two_exact_mock_requests(pilot_app):
    pilot_app.turn_ids[:] = ["ui-turn-1-1", "ui-turn-1-2"]
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["cost_nanos"] == 11_250
        assert send_turn(ws, turn_id="ui-turn-1-2", fixture="cedar_followup")["cost_nanos"] == 11_250
        assert send_turn(ws, turn_id="ui-turn-1-3")["hosted_attempt_state"] == "denied"
    assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 2
    assert [
        tuple(item["content"][0]["text"] for item in payload["input"])
        for payload in pilot_app.sends
    ] == [FIXTURES["cedar"], FIXTURES["cedar_followup"]]


@pytest.mark.parametrize("pilot_app", ["proposed"], indirect=True)
@pytest.mark.parametrize("outcome", [
    "incomplete", "failed", "cancelled", "completed_with_error",
    "completed_with_incomplete_details",
])
def test_proposed_terminal_non_success_settles_cost_without_showing_partial_text(pilot_app, outcome):
    pilot_app.outcomes.kind = outcome
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        result = send_turn(ws)

    assert result["success"] is False
    assert result["hosted_attempt_state"] == "settled"
    assert result["cost_nanos"] == 11_250
    assert "Synthetic advisory reply." not in result["message"]
    assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 1
    [attempt] = json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"].values()
    assert attempt["settled"] == 11_250
    completions = [
        json.loads(line) for line in (pilot_app.usage_path.parent / "governor.jsonl").read_text().splitlines()
        if json.loads(line)["event_type"] == "ACTION_COMPLETED"
    ]
    assert len(completions) == 1 and completions[0]["success"] is False


@pytest.mark.parametrize("pilot_app", ["proposed"], indirect=True)
@pytest.mark.parametrize("outcome", [
    "wrong_model", "wrong_tier", "missing_usage", "inconsistent_usage",
    "out_of_bounds", "timeout", "queued", "in_progress", "missing_status",
    "unexpected_status", "status_list", "status_dict",
])
def test_proposed_contract_holds_reservation_and_suspends_on_uncertainty(pilot_app, outcome):
    pilot_app.outcomes.kind = outcome
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        first = send_turn(ws)
        assert first["hosted_attempt_state"] == "uncertain" and first["cost_nanos"] is None
        assert send_turn(ws, turn_id="ui-turn-1-2")["hosted_attempt_state"] == "denied"
    assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 1
    [attempt] = json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"].values()
    assert attempt["reserved"] == 300_288_000 and "settled" not in attempt
    assert (pilot_app.usage_path.parent / "container/control/provider-pilot/authorization-revoked.json").exists()


@pytest.mark.parametrize("pilot_app", ["proposed_wrong_budget"], indirect=True)
def test_proposed_contract_rejects_different_budget_before_reservation(pilot_app):
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["hosted_attempt_state"] == "denied"
    assert pilot_app.sends == pilot_app.dns_calls == []
    assert json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"] == {}


@pytest.mark.parametrize("pilot_app", ["proposed"], indirect=True)
@pytest.mark.parametrize("failure", ["timeout", "failed_suspension", "interrupted_before_suspension"])
def test_proposed_contract_restart_cannot_send_until_pending_attempt_settles(pilot_app, monkeypatch, failure):
    from src.usage.provider_usage_store import PilotBudgetError

    def unavailable(*args):
        raise PilotBudgetError("Synthetic suspension commit failed.")

    def interrupted(*args):
        raise RuntimeError("Synthetic interruption before suspension.")

    if failure == "failed_suspension":
        monkeypatch.setattr(pilot_app.usage, "suspend_pilot", unavailable)
    elif failure == "interrupted_before_suspension":
        monkeypatch.setattr(pilot_app.pilot, "_suspend_on_uncertainty", interrupted)

    pilot_app.outcomes.kind = "timeout"
    pilot_app.turn_ids.append("ui-turn-1-1")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws)["hosted_attempt_state"] == "uncertain"
    assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 1
    attempts = json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"]
    [attempt_id] = attempts
    assert attempts[attempt_id]["reserved"] == 300_288_000
    assert "settled" not in attempts[attempt_id]

    reopened = ProviderUsageStore(pilot_app.usage_path, pilot_container=pilot_app.container)
    reopened.reauthorize_pilot()
    monkeypatch.setattr(pilot_app.governor, "synthetic_hosted_pilot", pilot_app.build_proposed(reopened))
    pilot_app.outcomes.kind = "success"
    pilot_app.turn_ids.append("ui-turn-1-2")
    with pilot_app.client.websocket_connect("/ws") as ws:
        receive_type(ws, "synthetic_hosted_ready")
        assert send_turn(ws, turn_id="ui-turn-1-2")["hosted_attempt_state"] == "denied"
        assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 1
        assert json.loads(pilot_app.usage_path.read_text())["pilot"]["attempts"] == attempts

        assert reopened.settle_pilot_attempt(attempt_id, input_tokens=3, output_tokens=2) == 11_250
        pilot_app.turn_ids[-1] = "ui-turn-1-3"
        assert send_turn(ws, turn_id="ui-turn-1-3")["hosted_attempt_state"] == "settled"
        assert len(pilot_app.sends) == len(pilot_app.dns_calls) == 2
        assert send_turn(ws, turn_id="ui-turn-1-4")["hosted_attempt_state"] == "denied"
