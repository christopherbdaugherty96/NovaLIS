"""Opt-in rendered pending-approval recovery with Nova's ASGI WebSocket."""

import json

import anyio
import pytest
from starlette.testclient import TestClient
from tests.browser.dashboard_routes import ORIGIN, install_dashboard_routes

playwright = pytest.importorskip("playwright.sync_api")

TURNS = ("Research renewable grid storage", "Show my active reminders")


def test_pending_approval_browser_recovery(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_RUNTIME_DIR", str(tmp_path / "runtime"))
    from src import brain_server
    from src.llm import llm_gateway

    attempts = []

    def deny_io(*args, **kwargs):
        attempts.append("provider or inference call")
        raise AssertionError(attempts[-1])

    monkeypatch.setattr("src.governor.network_mediator.NetworkMediator.request", deny_io)
    monkeypatch.setattr("src.llm.model_network_mediator.ModelNetworkMediator.request_json", deny_io)
    monkeypatch.setattr("src.llm.model_network_mediator.ModelNetworkMediator.request_stream", deny_io)
    monkeypatch.setattr("src.skills.general_chat.generate_chat", deny_io)
    monkeypatch.setattr(llm_gateway.llm_manager, "inference_blocked", True)
    monkeypatch.setattr("src.llm.llm_manager.llm_manager.health_check", lambda: False)

    browser_frames = []
    backend_frames = []
    external_requests = []

    with (
        TestClient(brain_server.app).websocket_connect("/ws") as backend,
        playwright.sync_playwright() as driver,
        driver.chromium.launch(headless=True) as browser,
    ):
        context = browser.new_context(service_workers="block")
        install_dashboard_routes(context, external_requests)

        def connect(socket):
            if socket.url != "ws://nova-dashboard.test/ws":
                external_requests.append(socket.url)
                socket.close()
                return

            async def receive_through_turn(turn_id):
                with anyio.fail_after(5):
                    while True:
                        message = await backend._send_rx.receive()
                        backend._raise_on_close(message)
                        frame = json.loads(message["text"])
                        backend_frames.append(frame)
                        socket_messages.append(frame)
                        if frame.get("turn_id") == turn_id and frame["type"] == "chat_done":
                            return

            def forward(raw):
                command = json.loads(raw)
                browser_frames.append(command)
                # Keep provider and startup behavior outside this manual-turn regression.
                if command.get("text") not in TURNS:
                    return
                socket_messages.clear()
                backend.send_text(raw)
                backend.portal.call(receive_through_turn, command["turn_id"])
                for frame in socket_messages:
                    socket.send(json.dumps(frame))

            socket_messages = []
            backend.portal.call(receive_through_turn, None)
            for frame in socket_messages:
                socket.send(json.dumps(frame))
            socket.on_message(forward)

        context.route_web_socket("**/*", connect)
        page = context.new_page()
        page.add_init_script("""localStorage.setItem("nova_first_run_done", "1");
            localStorage.setItem("nova_active_page", "chat");""")
        displayed = []
        try:
            page.goto(ORIGIN)
            page.set_default_timeout(5000)
            composer = page.locator("#chat-input")
            replies = page.locator("#chat-log .chat-assistant")
            playwright.expect(composer).to_be_visible()
            for prompt in TURNS:
                count = replies.count()
                composer.fill(prompt)
                composer.press("Enter")
                playwright.expect(page.locator("#send-btn")).to_be_visible()
                playwright.expect(replies.nth(count)).to_be_visible()
                displayed.append([replies.nth(i).inner_text() for i in range(count, replies.count())])
            sent = [frame for frame in browser_frames if frame.get("text") in TURNS]
            assert [frame["text"] for frame in sent] == list(TURNS)
            request_id, recovery_id = (frame["turn_id"] for frame in sent)
            assert request_id and recovery_id and request_id != recovery_id
            followup = [
                frame for frame in backend_frames
                if frame.get("turn_id") == recovery_id and frame["type"] in {"chat", "chat_done"}
            ]
            assert [frame["type"] for frame in followup] == ["chat", "chat", "chat_done"]
            assert "approve this exact request" in displayed[0][0]
            assert "Cancelled the pending action" in followup[0]["message"]
            assert followup[1]["message"] == "No active reminders."
            assert len(displayed[1]) == 2
            assert followup[0]["message"] in displayed[1][0]
            assert followup[1]["message"] in displayed[1][1]
            assert not attempts
            assert not external_requests
        finally:
            context.close()
