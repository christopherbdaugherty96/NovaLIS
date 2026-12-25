"""Drive the real dashboard with a deliberately delayed session greeting."""

import json

import pytest
from tests.browser.dashboard_routes import ORIGIN, greet, install_dashboard_routes

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def dashboard():
    sockets, sent, errors, external = [], [], [], []

    def connect(socket):
        assert socket.url == "ws://nova-dashboard.test/ws"
        sockets.append(socket)
        socket.on_message(lambda raw: sent.append(json.loads(raw)))

    with playwright.sync_playwright() as driver, driver.chromium.launch(headless=True) as browser:
        context = browser.new_context(service_workers="block")
        install_dashboard_routes(context, external)
        context.route_web_socket("**/*", connect)
        page = context.new_page()
        page.clock.install()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""localStorage.setItem("nova_first_run_done", "1");
            localStorage.setItem("nova_active_page", "chat");""")
        page.set_default_timeout(5000)
        page.goto(ORIGIN)
        page.wait_for_function("ws && ws.readyState === WebSocket.OPEN")
        yield page, sockets, sent, page.locator("#chat-input")
        assert not errors
        assert not external


def test_long_startup_does_not_trigger_widget_requests(dashboard):
    page, sockets, sent, composer = dashboard
    socket = sockets[0]
    composer.fill("2 + 2")
    composer.press("Enter")
    page.clock.fast_forward(47000)
    assert not sent
    greet(socket)
    page.wait_for_function("chatSessionReady()")
    playwright.expect(composer).to_be_disabled()
    assert len(sent) == 1 and sent[0]["text"] == "2 + 2"
    turn = sent[0]["turn_id"]
    with page.expect_response("**/api/trust/receipts*"):
        socket.send(json.dumps({"type": "chat", "message": "4.", "turn_id": turn}))
        socket.send(json.dumps({"type": "chat_done", "turn_id": turn}))
    playwright.expect(composer).to_be_enabled()
    socket.send(json.dumps({"type": "trust_status", "data": {"mode": "local"}}))
    playwright.expect(page.locator("#chat-log .chat-assistant").filter(has_text="4.")).to_have_count(1)
    page.clock.fast_forward(25000)
    page.wait_for_function("trustState.mode === 'local'")
    assert [frame for frame in sent if frame.get("type") != "ping"] == [sent[0]]
    page.locator("#btn-workspace-home-refresh").dispatch_event("click")
    assert sent[-1]["silent_widget_refresh"] and sent[-1]["text"] == "workspace home"


def test_delayed_greeting_and_normal_turn(dashboard):
    page, sockets, sent, composer = dashboard
    socket = sockets[0]
    composer.fill("first prompt")
    composer.press("Enter")
    page.keyboard.press("Enter")
    assert not sent
    playwright.expect(page.locator("#header-connection-label")).to_have_text("Initializing")
    socket.send(json.dumps({"type": "chat_done"}))
    socket.send(json.dumps({"type": "chat", "message": "Startup notice"}))
    socket.send(json.dumps({"type": "chat_done", "turn_id": "other"}))
    playwright.expect(page.locator("#chat-log")).to_contain_text("Startup notice")
    assert not sent
    socket.send(json.dumps({"type": "chat_done"}))
    socket.send(json.dumps({"type": "chat_done"}))
    playwright.expect(page.locator("#header-connection-label")).not_to_have_text("Initializing")
    assert [frame["text"] for frame in sent] == ["first prompt"]
    turn = sent[0]["turn_id"]
    socket.send(json.dumps({"type": "chat", "message": "Answer", "turn_id": turn}))
    socket.send(json.dumps({"type": "chat_done", "turn_id": turn}))
    playwright.expect(composer).to_be_enabled()
    composer.fill("second prompt")
    composer.press("Enter")
    playwright.expect(composer).to_be_disabled()
    assert [frame["text"] for frame in sent] == ["first prompt", "second prompt"]
    socket.close(code=1011, reason="lost after dispatch")
    playwright.expect(composer).to_be_enabled()
    playwright.expect(page.locator("#header-connection-label")).to_have_text("Initializing")
    greet(sockets[1])
    page.wait_for_function("chatSessionReady()")
    assert [frame["text"] for frame in sent] == ["first prompt", "second prompt"]


def test_initialization_failure_restores_draft_without_replay(dashboard):
    page, sockets, sent, composer = dashboard
    composer.fill("keep this draft")
    composer.press("Enter")
    sockets[0].close(code=1011, reason="startup failed")
    playwright.expect(composer).to_have_value("keep this draft")
    playwright.expect(composer).to_be_enabled()
    playwright.expect(page.locator("#header-connection-label")).to_have_text("Initializing")
    assert len(sockets) == 2
    greet(sockets[1])
    playwright.expect(page.locator("#chat-log")).to_contain_text("Welcome back")
    playwright.expect(composer).to_have_value("keep this draft")
    assert not sent


def test_stop_discards_queued_send_and_restarts_handshake(dashboard):
    page, sockets, sent, composer = dashboard
    composer.fill("do not send")
    composer.press("Enter")
    page.locator("#stop-btn").click()
    playwright.expect(composer).to_be_enabled()
    page.wait_for_function("ws.readyState === WebSocket.OPEN")
    assert len(sockets) == 2
    greet(sockets[1])
    page.wait_for_function("chatSessionReady()")
    assert not sent


def test_incomplete_greeting_times_out_without_sending(dashboard):
    page, sockets, sent, composer = dashboard
    page.evaluate("reconnectForStop()")
    page.wait_for_function("ws.readyState === WebSocket.OPEN")
    sockets[1].send(json.dumps({"type": "chat", "message": "Incomplete greeting"}))
    playwright.expect(page.locator("#chat-log")).to_contain_text("Incomplete greeting")
    composer.fill("still unsent")
    composer.press("Enter")
    page.clock.fast_forward(page.evaluate("MANUAL_TURN_TIMEOUT_MS"))
    playwright.expect(composer).to_be_enabled()
    playwright.expect(composer).to_have_value("still unsent")
    assert not sent
