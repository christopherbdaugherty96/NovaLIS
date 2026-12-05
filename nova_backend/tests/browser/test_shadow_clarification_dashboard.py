"""Render the frozen clarification cases in a test-only WebSocket adapter."""

import json
import traceback

import anyio
import pytest
from fastapi import FastAPI
from src.conversation.shared_interpretation import Intent, ObservationBuffer
from starlette.testclient import TestClient
from tests.browser.dashboard_routes import ORIGIN, install_dashboard_routes

playwright = pytest.importorskip("playwright.sync_api")

CASES = (
    ("What’s on my calendar today?", "Show my active reminders", "When is the first thing?"),
    ("What should I check first?",),
    ("What’s on my calendar today?", "What goals am I tracking?", "What about the first one?"),
    ("What’s happening with it today?",),
)
CLARIFICATION = "Which event, list, or topic are you referring to?"


def test_shadow_clarifications_render_and_complete(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("NOVA_RUNTIME_PROFILE", "trial")
    from src import brain_server
    from src.actions.action_result import ActionResult
    from src.llm import llm_gateway
    from src.websocket.session_handler import run_websocket_session

    attempts = []
    external = []
    observed = ObservationBuffer()

    def deny(*args, **kwargs):
        attempts.append([frame.name for frame in traceback.extract_stack(limit=12)])
        raise AssertionError("Offline test rejected transport")

    async def fixture(_governor, capability_id, params, **kwargs):
        if capability_id == 57:
            return ActionResult.ok("Calendar fixture.", data={
                "widget": {"type": "calendar", "events": [], "summary": "Empty calendar fixture."},
            })
        # The existing router may select public research for the ambiguous prompt.
        # Intercept it before the capability and transport layers.
        assert capability_id == 16
        return ActionResult.ok("Stub public research result.")

    monkeypatch.setattr(brain_server, "invoke_governed_capability", fixture)
    monkeypatch.setattr("src.governor.network_mediator.NetworkMediator.request", deny)
    monkeypatch.setattr("src.llm.model_network_mediator.ModelNetworkMediator.request_json", deny)
    monkeypatch.setattr("src.llm.model_network_mediator.ModelNetworkMediator.request_stream", deny)
    monkeypatch.setattr("src.llm.llm_manager.llm_manager.health_check", lambda: False)
    monkeypatch.setattr(llm_gateway.llm_manager, "inference_blocked", True)

    app = FastAPI()

    @app.websocket("/ws")
    async def isolated(ws: brain_server.WebSocket):
        await run_websocket_session(ws, brain_server, shadow_observer=observed)

    with playwright.sync_playwright() as driver, driver.chromium.launch(headless=True) as browser:
        for prompts in CASES:
            observed.clear()
            with TestClient(app).websocket_connect("/ws") as backend:
                with browser.new_context(service_workers="block") as context:
                    install_dashboard_routes(context, external)
                    sent = []

                    async def receive(turn_id):
                        frames = []
                        with anyio.fail_after(8):
                            while True:
                                message = await backend._send_rx.receive()
                                backend._raise_on_close(message)
                                frame = json.loads(message["text"])
                                if frame.get("turn_id") != turn_id:
                                    continue
                                if frame["type"] in {"chat", "chat_done"}:
                                    frames.append(frame)
                                if frame["type"] == "chat_done":
                                    return frames

                    def connect(socket):
                        assert socket.url == "ws://nova-dashboard.test/ws"
                        for frame in backend.portal.call(receive, None):
                            socket.send(json.dumps(frame))

                        def forward(raw):
                            command = json.loads(raw)
                            if command.get("text") not in prompts:
                                return
                            turn = command["turn_id"]
                            sent.append(turn)
                            backend.send_text(raw)
                            frames = backend.portal.call(receive, turn)
                            assert frames[-1]["turn_id"] == turn
                            if command["text"] == prompts[-1]:
                                assert observed.snapshot()[-1].turn_id == turn
                                assert observed.snapshot()[-1].proposed.intent == Intent.CLARIFY
                                # Render the proposal only in this test adapter, after
                                # the real handler has completed its authoritative turn.
                                frames = [
                                    {"type": "chat", "turn_id": turn, "message": CLARIFICATION},
                                    frames[-1],
                                ]
                            for frame in frames:
                                socket.send(json.dumps(frame))

                        socket.on_message(forward)

                    context.route_web_socket("**/*", connect)
                    page = context.new_page()
                    page.add_init_script(
                        'localStorage.setItem("nova_first_run_done","1");'
                        'localStorage.setItem("nova_active_page","chat");'
                    )
                    page.goto(ORIGIN)
                    composer = page.locator("#chat-input")
                    replies = page.locator("#chat-log .chat-assistant")
                    stop = page.locator("#stop-btn")
                    playwright.expect(composer).to_be_visible()
                    for prompt in prompts:
                        count = replies.count()
                        composer.fill(prompt)
                        composer.press("Enter")
                        playwright.expect(replies).to_have_count(count + 1)
                        playwright.expect(stop).to_be_hidden()
                    playwright.expect(replies.last).to_contain_text(CLARIFICATION)
                    assert len(sent) == len(set(sent)) == len(prompts)

    assert not attempts, attempts
    assert not external
