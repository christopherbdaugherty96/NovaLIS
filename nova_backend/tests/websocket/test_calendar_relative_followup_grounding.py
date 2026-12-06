from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from src import brain_server
from src.conversation.session_router import GateResult
from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket

pytestmark = pytest.mark.slow


def _result(message: str, widget: dict, *, success: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        success=success,
        message=message,
        data={"widget": widget},
    )


def _disable_unrelated_gate(monkeypatch) -> None:
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )


def test_calendar_tomorrow_followup_reuses_governed_calendar_read(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    commands: list[str] = []

    async def _invoke(governor, command, session_id, **kwargs):
        commands.append(command)
        if command == "calendar":
            return None, _result(
                "Today's schedule: 2:00 PM Planning.",
                {
                    "type": "calendar",
                    "status": "ok",
                    "connected": True,
                    "scope": "today",
                    "summary": "2:00 PM Planning",
                    "events": [
                        {
                            "title": "Planning",
                            "date": "2026-11-04",
                            "time": "2:00 PM",
                            "day_label": "Wednesday",
                        }
                    ],
                },
            )
        if command == "what do i have tomorrow":
            return None, _result(
                "Tomorrow looks like this: 10:00 AM Review.",
                {
                    "type": "calendar",
                    "status": "ok",
                    "connected": True,
                    "scope": "tomorrow",
                    "summary": "10:00 AM Review",
                    "events": [
                        {
                            "title": "Review",
                            "date": "2026-11-05",
                            "time": "10:00 AM",
                            "day_label": "Thursday",
                        }
                    ],
                },
            )
        raise AssertionError(f"Unexpected governed command: {command}")

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", _invoke)
    ws = _ScriptedWebSocket(["calendar", "What about tomorrow?"])

    with patch(
        "src.skills.general_chat.generate_chat",
        side_effect=AssertionError("Calendar follow-up must not reach GeneralChat"),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert commands == ["calendar", "what do i have tomorrow"]
    chat = _chat_messages(ws)
    assert any("Today's schedule" in message for message in chat)
    assert any("Tomorrow looks like this: 10:00 AM Review" in message for message in chat)
    assert not any("dentist" in message.lower() for message in chat)


def test_calendar_tomorrow_followup_fails_closed_when_source_unavailable(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    commands: list[str] = []

    async def _invoke(governor, command, session_id, **kwargs):
        commands.append(command)
        return None, _result(
            "Calendar data is currently unavailable.",
            {
                "type": "calendar",
                "status": "unavailable",
                "connected": True,
                "scope": "today",
                "summary": "Unavailable.",
                "events": [],
            },
            success=False,
        )

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", _invoke)
    ws = _ScriptedWebSocket(["calendar", "What about tomorrow?"])

    with patch(
        "src.skills.general_chat.generate_chat",
        side_effect=AssertionError("Unavailable calendar follow-up must not reach GeneralChat"),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert commands == ["calendar"]
    assert any(
        "calendar" in message.lower() and "unavailable" in message.lower()
        for message in _chat_messages(ws)
    )


def test_tomorrow_followup_without_active_domain_requests_clarification(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    ws = _ScriptedWebSocket(["What about tomorrow?"])

    with patch(
        "src.skills.general_chat.generate_chat",
        side_effect=AssertionError("Ambiguous tomorrow follow-up must not reach GeneralChat"),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert any(
        "tomorrow" in message.lower()
        and "calendar" in message.lower()
        and "weather" in message.lower()
        for message in _chat_messages(ws)
    )


@pytest.mark.parametrize("active_domain", ["weather", "news", "awareness_brief"])
def test_calendar_followup_binding_does_not_capture_other_active_domains(active_domain):
    from src.websocket.session_handler import calendar_relative_followup_action

    state = {
        "active_brief_item": active_domain,
        "brief_calendar": {
            "type": "calendar",
            "status": "ok",
            "connected": True,
        },
    }

    assert calendar_relative_followup_action("What about tomorrow?", state) == ""


def test_next_day_uses_foreground_calendar_date_instead_of_today(monkeypatch, tmp_path):
    from src.skills.calendar import CalendarSkill

    _disable_unrelated_gate(monkeypatch)
    calendar = tmp_path / "calendar.ics"
    calendar.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    monkeypatch.setenv("NOVA_CALENDAR_ICS_PATH", str(calendar))
    scope = CalendarSkill._scope_from_query
    monkeypatch.setattr(
        CalendarSkill, "_scope_from_query",
        staticmethod(lambda query: scope(query, local_now=datetime(2026, 12, 30))),
    )
    ws = _ScriptedWebSocket([
        "And the day after that?",
        "What's on my calendar tomorrow?",
        "Am I free after that?",
        "And the day after that?",
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))

    chat = _chat_messages(ws)[-4:]
    assert "starting point" in chat[0]
    assert "tomorrow" in chat[1].lower()
    assert "what date and time range" in chat[2].lower()
    assert "2027-01-01" in chat[3]

@pytest.mark.parametrize("silent_refresh", [False, True])
def test_missing_calendar_result_only_invalidates_foreground_date(monkeypatch, silent_refresh):
    _disable_unrelated_gate(monkeypatch)
    commands: list[str] = []

    async def invoke(governor, command, session_id, **kwargs):
        commands.append(command)
        if command == "calendar update":
            return None, None
        day = "2026-12-31" if command == "calendar" else "2027-01-01"
        return None, _result(
            f"Calendar for {day}.",
            {"type": "calendar", "status": "ok", "connected": True, "date": day, "events": []},
        )

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", invoke)
    ws = _ScriptedWebSocket([
        "calendar",
        {"type": "chat", "text": "calendar update", "silent_widget_refresh": silent_refresh},
        "And the day after that?",
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))

    chat = _chat_messages(ws)
    assert any("2026-12-31" in message for message in chat)
    if silent_refresh:
        assert commands == ["calendar", "calendar update", "calendar on 2027-01-01"]
        assert "2027-01-01" in chat[-1]
    else:
        assert "starting point" in chat[-1]
        assert commands == ["calendar", "calendar update"]

def test_silent_calendar_refresh_keeps_interval_clarification_and_source(monkeypatch, tmp_path):
    from src.skills.calendar import CalendarSkill

    _disable_unrelated_gate(monkeypatch)
    calendar = tmp_path / "foreground.ics"
    refresh = tmp_path / "hydration.ics"
    calendar.write_text(
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20261208T100000\n"
        "DTEND:20261208T110000\nSUMMARY:Hold\nEND:VEVENT\nEND:VCALENDAR\n",
        encoding="utf-8",
    )
    refresh.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    monkeypatch.setenv("NOVA_CALENDAR_ICS_PATH", str(calendar))
    scope = CalendarSkill._scope_from_query
    monkeypatch.setattr(CalendarSkill, "_scope_from_query", staticmethod(
        lambda query: scope(query, local_now=datetime(2026, 12, 7)),
    ))

    class RefreshWebSocket(_ScriptedWebSocket):
        async def receive_text(self):
            if self._messages and isinstance(self._messages[0], dict):
                monkeypatch.setenv("NOVA_CALENDAR_ICS_PATH", str(refresh))
            return await super().receive_text()

    ws = RefreshWebSocket([
        "Do I have a two-hour gap tomorrow?",
        {"type": "chat", "text": "calendar update", "silent_widget_refresh": True},
        "Between 8 AM and 12 PM",
        "Where did that information come from?",
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))
    chat = _chat_messages(ws)
    assert any("What hours" in answer for answer in chat)
    assert any("8:00 AM" in answer and "10:00 AM (2 hours)" in answer for answer in chat)
    assert chat[-1] == "Calendar source: foreground.ics."
