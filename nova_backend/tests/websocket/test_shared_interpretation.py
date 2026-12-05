from dataclasses import asdict

from src.conversation import shared_interpretation
from src.conversation.shared_interpretation import (
    Intent,
    ObservationBuffer,
    ShadowSession,
    correlation_id,
)


def test_shadow_correlates_completed_foreground_evidence_only():
    rows = ObservationBuffer()
    session = ShadowSession(rows)
    session.start("What's on my calendar today?", "ui-turn-1-1")
    session.mark(Intent.CALENDAR, emitted=True)
    session.completion_attempt("ui-turn-1-9")
    assert not rows.snapshot()
    session.completion_attempt("ui-turn-1-1")
    session.start("Which is my earliest event?", "ui-turn-1-2")
    session.mark(Intent.FIRST_EVENT, retain=True)
    session.completion_attempt("ui-turn-1-2")
    assert rows.snapshot()[-1].proposed.reference == rows.snapshot()[0].foreground_candidate == rows.snapshot()[-1].foreground_candidate

    session.start("What goals am I tracking?", "ui-turn-1-3")
    session.completion_attempt("ui-turn-1-3")
    session.start("Which is my earliest one?", "ui-turn-1-4")
    session.completion_attempt("ui-turn-1-4")
    assert rows.snapshot()[-1].proposed.intent == Intent.CLARIFY
    assert rows.snapshot()[-1].proposed.reference is None


def test_shadow_never_retains_prompts_or_arbitrary_client_ids():
    rows = ObservationBuffer()
    session = ShadowSession(rows)
    session.start("search public information about TEST-PROMPT", "TEST-CLIENT-SECRET")
    session.completion_attempt("TEST-CLIENT-SECRET")
    assert rows.snapshot()[0].turn_id == correlation_id("TEST-CLIENT-SECRET")
    assert "TEST-" not in repr(asdict(rows.snapshot()[0]))


def test_shadow_interpretation_and_sink_failures_are_contained(monkeypatch):
    def fail(*args):
        raise RuntimeError("isolated fixture")

    rows = ObservationBuffer()
    monkeypatch.setattr(rows, "append", fail)
    session = ShadowSession(rows)
    session.start("calendar", "ui-turn-1-1")
    session.mark(Intent.CALENDAR, emitted=True)
    session.completion_attempt(session.turn_id or "")
    assert session.foreground.turn_id == "ui-turn-1-1"

    monkeypatch.setattr(shared_interpretation, "interpret", fail)
    session.start("calendar", "ui-turn-1-2")
    session.completion_attempt(session.turn_id or "")
    assert session.foreground is None


def test_missing_instrumentation_is_distinct_from_deliberate_defer():
    rows = ObservationBuffer()
    session = ShadowSession(rows)
    session.start("A topic", "ui-turn-1-1")
    session.completion_attempt("ui-turn-1-1")
    session.start("Where did that come from?", "ui-turn-1-2")
    session.mark(Intent.DEFER)
    session.completion_attempt("ui-turn-1-2")
    assert [row.actual for row in rows.snapshot()] == [None, Intent.DEFER]


def test_silent_refresh_and_abandonment_keep_distinct_evidence():
    rows = ObservationBuffer()
    session = ShadowSession(rows)
    session.start("calendar", "ui-turn-1-1")
    session.mark(Intent.CALENDAR, emitted=True)
    session.completion_attempt("ui-turn-1-1")
    session.skip()
    session.mark(Intent.CALENDAR, emitted=True)
    session.completion_attempt("ui-turn-1-2")
    session.start("The next day?", "ui-turn-1-3")
    session.completion_attempt("ui-turn-1-3")
    assert len(rows.snapshot()) == 2
    assert rows.snapshot()[-1].proposed.reference == rows.snapshot()[0].foreground_candidate

    session.start("calendar", "ui-turn-1-4")
    session.mark(Intent.CALENDAR, emitted=True)
    session.completion_attempt("ui-turn-1-4")
    session.abandon("ui-turn-1-4")
    session.start("The next day?", "ui-turn-1-5")
    session.completion_attempt("ui-turn-1-5")
    assert rows.snapshot()[-1].proposed.intent == Intent.CLARIFY


def test_memory_topic_follows_only_an_unconsumed_clarification():
    rows = ObservationBuffer()
    session = ShadowSession(rows)
    session.start("What else did I tell you about that?", "ui-turn-1-1")
    session.mark(Intent.CLARIFY, memory_topic=True)
    session.completion_attempt("ui-turn-1-1")
    session.skip()
    session.start("insurance studies", "ui-turn-1-2")
    session.completion_attempt("ui-turn-1-2")
    decision = rows.snapshot()[-1].proposed
    assert decision.intent == Intent.MEMORY
    assert decision.reference.turn_id == "ui-turn-1-1"
    session.start("another subject", "ui-turn-1-3")
    session.completion_attempt("ui-turn-1-3")
    assert rows.snapshot()[-1].proposed.intent == Intent.DEFER


def test_observation_buffer_evicts_oldest_without_interrupting_turns():
    rows = ObservationBuffer()
    session = ShadowSession(rows)
    for sequence in range(140):
        turn = f"ui-turn-1-{sequence}"
        session.start("calendar", turn)
        session.completion_attempt(turn)
    assert len(rows.snapshot()) == 128
    assert rows.snapshot()[0].turn_id == "ui-turn-1-12"
    assert rows.snapshot()[-1].turn_id == "ui-turn-1-139"


async def _calendar_fixture(_governor, _command, _session, **kwargs):
    from src.actions.action_result import ActionResult

    return None, ActionResult.ok("Synthetic calendar", data={
        "widget": {"type": "calendar", "status": "ok", "connected": True, "date": "2026-12-05", "events": []},
    })


def test_disconnect_suppression_does_not_claim_rendered_completion(monkeypatch):
    import asyncio
    import json

    from fastapi import WebSocketDisconnect
    from src import brain_server
    from src.websocket.session_handler import run_websocket_session
    from tests.phase45._websocket_test_helpers import _ScriptedWebSocket

    class DisconnectedSocket(_ScriptedWebSocket):
        async def send_text(self, payload):
            if json.loads(payload).get("turn_id") == "ui-turn-1-1":
                raise WebSocketDisconnect()
            await super().send_text(payload)

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", _calendar_fixture)
    rows = ObservationBuffer()
    ws = DisconnectedSocket([{"type": "chat", "text": "calendar", "turn_id": "ui-turn-1-1"}])
    asyncio.run(run_websocket_session(ws, brain_server, shadow_observer=rows))
    assert not any(frame.get("turn_id") == "ui-turn-1-1" for frame in ws.sent_messages)
    observation, = rows.snapshot()
    assert observation.turn_id == "ui-turn-1-1"
    assert observation.completion_attempt_ns >= observation.interpretation_ns
    assert observation.actual == Intent.CALENDAR


def test_handler_observer_failure_preserves_foreground_answer_and_completion(monkeypatch):
    import asyncio

    from src import brain_server
    from src.websocket.session_handler import run_websocket_session
    from tests.phase45._websocket_test_helpers import _ScriptedWebSocket

    def fail(_observation):
        raise RuntimeError("simulated full or unavailable observer")

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", _calendar_fixture)
    prompts = [
        {"type": "chat", "text": text, "turn_id": f"ui-turn-1-{index}"}
        for index, text in enumerate(["calendar", "The next day?"], start=1)
    ]
    buffer = ObservationBuffer()
    monkeypatch.setattr(buffer, "append", fail)
    results = []
    for observer in (None, buffer):
        ws = _ScriptedWebSocket(prompts)
        asyncio.run(run_websocket_session(ws, brain_server, shadow_observer=observer))
        results.append([
            (frame["type"], frame.get("message"), frame["turn_id"])
            for frame in ws.sent_messages
            if frame.get("turn_id") and frame["type"] in {"chat", "chat_done"}
        ])
    assert results[0] == results[1]
    assert [frame[2] for frame in results[1] if frame[0] == "chat_done"] == ["ui-turn-1-1", "ui-turn-1-2"]
