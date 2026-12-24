"""Opt-in dashboard regression.

Install with `python -m pip install -e ".[dev,browser-test]"`
and `python -m playwright install chromium`.
"""

import json
from contextlib import suppress

import pytest
from tests.browser.dashboard_routes import ORIGIN, greet, install_dashboard_routes

playwright = pytest.importorskip("playwright.sync_api")

SETUP_NOTICE = "Weather is available, but no provider key is configured yet."


def test_weather_refresh_renders_setup_without_forecast(tmp_path):
    sent_frames = []
    received_frames = []
    browser_errors = []
    console_errors = []
    external_requests = []

    def dashboard_socket(socket):
        if socket.url != "ws://nova-dashboard.test/ws":
            external_requests.append(socket.url)
            socket.close()
            return

        def respond(raw):
            command = json.loads(raw)
            sent_frames.append(command)
            if command.get("text") == "weather" and command.get("silent_widget_refresh"):
                frame = {
                    "type": "weather",
                    "data": {
                        "status": "not_configured",
                        "connected": False,
                        "summary": SETUP_NOTICE,
                        "setup_hint": "Add WEATHER_API_KEY to enable live weather.",
                        "alerts": [],
                        "forecast": "",
                    },
                }
                if command.get("turn_id"):
                    frame["turn_id"] = command["turn_id"]
                received_frames.append(frame)
                socket.send(json.dumps(frame))

        greet(socket)
        socket.on_message(respond)

    def record_console(message):
        if message.type == "error":
            console_errors.append(message.text)

    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True)
        try:
            context = browser.new_context(service_workers="block")
            install_dashboard_routes(context, external_requests)
            context.route_web_socket("**/*", dashboard_socket)
            page = context.new_page()
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.on("console", record_console)
            try:
                page.goto(ORIGIN)
                page.wait_for_function("chatSessionReady()")
                page.locator("#btn-weather-refresh").dispatch_event("click")
                widget = page.locator("#weather-widget")
                playwright.expect(widget.locator(".weather-line")).to_have_text(SETUP_NOTICE)
                playwright.expect(widget.locator(".weather-forecast, .weather-alerts, .confidence-badge")).to_have_count(0)
                assert received_frames
                assert not browser_errors
                assert not console_errors
                assert not external_requests
            except (AssertionError, playwright.Error):
                (tmp_path / "dashboard-observations.json").write_text(
                    json.dumps({
                        "sent": sent_frames,
                        "received": received_frames,
                        "errors": browser_errors,
                        "console_errors": console_errors,
                        "external_requests": external_requests,
                    }, indent=2),
                    encoding="utf-8",
                )
                with suppress(playwright.Error):
                    page.screenshot(path=tmp_path / "dashboard.png", timeout=3000)
                raise
        finally:
            browser.close()
