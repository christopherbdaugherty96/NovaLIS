import json

import pytest
from tests.browser.dashboard_routes import ORIGIN, greet, install_dashboard_routes

playwright = pytest.importorskip("playwright.sync_api")


def test_system_panel_refresh():
    external = []
    sends = []
    readings = [
        {"cpu_percent": 0, "memory_percent": 42, "disk_percent": 71},
        {"cpu_percent": 18, "memory_percent": None, "disk_percent": 72},
        {},
        {"cpu_percent": 10, "memory_percent": 0, "disk_percent": 0},
    ]

    def socket_handler(socket):
        assert socket.url == "ws://nova-dashboard.test/ws"
        greet(socket)

        def receive(raw):
            message = json.loads(raw)
            if message.get("text") == "system status":
                assert message["silent_widget_refresh"]
                sends.append(message)
                if len(sends) > len(readings):
                    socket.close()
                    return
                socket.send(json.dumps({"type": "system", "data": readings[len(sends) - 1]}))

        socket.on_message(receive)

    with playwright.sync_playwright() as driver, driver.chromium.launch(headless=True) as browser:
        context = browser.new_context(service_workers="block")
        install_dashboard_routes(context, external)
        context.route_web_socket("**/*", socket_handler)
        page = context.new_page()
        page.set_default_timeout(5000)
        page.goto(ORIGIN)
        page.wait_for_function("chatSessionReady()")
        panel = page.locator("#morning-system")
        for index, parts in enumerate([
            ["CPU 0%", "Memory 42%", "Disk 71%"],
            ["CPU 18%", "Memory unavailable", "Disk 72%"],
            ["System status unavailable"],
            ["CPU 10%", "Memory 0%", "Disk 0%"],
            ["System status unavailable"],
        ], 1):
            page.locator("#btn-trust-center-refresh").dispatch_event("click")
            for part in parts:
                playwright.expect(panel).to_contain_text(part, timeout=2000)
            assert len(sends) == index
        assert "%" not in panel.text_content()
        assert not external
