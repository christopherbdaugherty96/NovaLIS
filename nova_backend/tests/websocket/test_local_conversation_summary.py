from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from src import brain_server
from src.actions.action_result import ActionResult
from src.conversation.session_router import GateResult
from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket

pytestmark = pytest.mark.slow


def _disable_unrelated_gate(monkeypatch) -> None:
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(
        "src.memory.governed_memory_store.GovernedMemoryStore.list_items",
        lambda self, **kwargs: [],
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "Summarize our discussion.",
        "Recap what we discussed.",
        "Summarize our conversation so far.",
    ],
)
def test_conversation_summary_is_local_and_does_not_promote_model_text(monkeypatch, phrase):
    _disable_unrelated_gate(monkeypatch)
    invoked: list[int] = []

    async def _invoke(_governor, capability_id, params, **kwargs):
        invoked.append(capability_id)
        return ActionResult.failure("External research must not run.", capability_id=capability_id)

    monkeypatch.setattr(brain_server, "invoke_governed_capability", _invoke)
    ws = _ScriptedWebSocket(["Photosynthesis is interesting.", phrase])

    with patch(
        "src.skills.general_chat.generate_chat",
        return_value="Reuters verified a fabricated photosynthesis claim.",
    ) as model:
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert model.call_count == 1
    assert 48 not in invoked
    summary = _chat_messages(ws)[-1]
    assert "history currently available" in summary.lower()
    assert "photosynthesis" in summary.lower()
    assert "Reuters verified" not in summary
    assert "not independently verified" in summary.lower()


def test_conversation_summary_without_history_reports_insufficient_context(monkeypatch):
    _disable_unrelated_gate(monkeypatch)

    async def _must_not_invoke(*args, **kwargs):
        raise AssertionError("Empty local summary must not invoke a capability.")

    monkeypatch.setattr(brain_server, "invoke_governed_capability", _must_not_invoke)
    ws = _ScriptedWebSocket(["Summarize our discussion."])

    with patch(
        "src.skills.general_chat.generate_chat",
        side_effect=AssertionError("Empty local summary must not invoke GeneralChat"),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert "do not have enough prior conversation" in _chat_messages(ws)[-1].lower()


def test_failed_news_retrieval_is_preserved_in_local_summary(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    invoked: list[int] = []

    async def _invoke(_governor, capability_id, params, **kwargs):
        invoked.append(capability_id)
        if capability_id == 16:
            return ActionResult.failure(
                "I'm checking online. I couldn't complete the search due to a network issue.",
                capability_id=16,
                authority_class="read_only_network",
            )
        return ActionResult.failure("Unexpected capability.", capability_id=capability_id)

    monkeypatch.setattr(brain_server, "invoke_governed_capability", _invoke)
    ws = _ScriptedWebSocket(
        [
            "What's happening with Russia?",
            "Tell me more about that.",
            "What are other sources reporting?",
            "Do those sources agree?",
            "Explain why this matters.",
            "Summarize our discussion.",
        ]
    )

    with patch(
        "src.skills.general_chat.generate_chat",
        side_effect=AssertionError("Grounded failure workflow must not invoke GeneralChat"),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert invoked == [16]
    summary = _chat_messages(ws)[-1].lower()
    assert "russia" in summary
    assert "retrieval failed" in summary
    assert "no current sources were retrieved" in summary
    assert "source agreement" in summary
    assert "unverified" in summary
    assert "\n- - " not in summary


def test_seven_turn_news_workflow_ends_in_local_evidence_aware_summary(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    invoked: list[int] = []

    async def _invoke(_governor, capability_id, params, **kwargs):
        invoked.append(capability_id)
        if capability_id == 16:
            return ActionResult.failure(
                "I'm checking online. I couldn't complete the search due to a network issue.",
                capability_id=16,
                authority_class="read_only_network",
            )
        return ActionResult.failure("Unexpected capability.", capability_id=capability_id)

    async def _unavailable_read(*args, **kwargs):
        return None, None

    monkeypatch.setattr(brain_server, "invoke_governed_capability", _invoke)
    monkeypatch.setattr(brain_server, "invoke_governed_text_command", _unavailable_read)

    brief = SimpleNamespace(
        text="Weather unavailable. News unavailable. Calendar unavailable.",
        run=SimpleNamespace(run_id="run_summary_acceptance", outputs={}),
        receipt=SimpleNamespace(
            receipt_id="receipt_summary_acceptance",
            graph_name="daily_brief",
            sources_consulted=frozenset({"session_state"}),
        ),
        has_content=False,
    )
    ws = _ScriptedWebSocket(
        [
            "Give me my daily briefing.",
            "What's happening with Russia?",
            "Tell me more about that.",
            "What are other sources reporting?",
            "Do those sources agree?",
            "Explain why this matters.",
            "Summarize our discussion.",
        ]
    )

    with (
        patch(
            "src.conversation.morning_brief_handler.compose_governed_morning_brief",
            return_value=brief,
        ),
        patch(
            "src.skills.general_chat.generate_chat",
            side_effect=AssertionError("The governed seven-turn workflow must not use GeneralChat"),
        ),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert invoked == [16]
    summary = _chat_messages(ws)[-1].lower()
    assert "history currently available" in summary
    assert "russia" in summary
    assert "retrieval failed" in summary
    assert "no current sources were retrieved" in summary
    assert "source agreement" in summary
    assert "unverified" in summary
    assert "\n- - " not in summary

@pytest.mark.parametrize("schedule", [
    "What do I have going on today?",
    "What do I have planned tomorrow?",
])
@pytest.mark.parametrize("events", [[], [
    {"title": "Later fictional event", "date": "2026-12-05", "time": "4:00 PM"},
    {"title": "First fictional event", "date": "2026-12-05", "time": "9:00 AM"},
]])
def test_personal_schedule_and_recap_never_enter_external_research(monkeypatch, schedule, events):
    _disable_unrelated_gate(monkeypatch)
    from src.llm import llm_gateway

    monkeypatch.setattr(llm_gateway.llm_manager, "inference_blocked", True)
    # Diagnostics imports the current instance after tests that reload the model module.
    monkeypatch.setattr("src.llm.llm_manager.llm_manager.health_check", lambda: False)
    attempts = []
    invocations = []

    def deny_io(*args, **kwargs):
        attempts.append("network or model")
        raise AssertionError(attempts[-1])

    async def invoke(_governor, capability_id, params, **kwargs):
        invocations.append((capability_id, params.get("scope")))
        if capability_id != 57:
            return ActionResult.failure("Unexpected capability", capability_id=capability_id)
        return ActionResult.ok(
            "Calendar is loaded.", data={"widget": {
                "type": "calendar", "status": "ok", "connected": True,
                "date": "2026-12-05", "summary": "Calendar is loaded.", "events": events,
            }},
        )

    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)
    monkeypatch.setattr("src.governor.network_mediator.NetworkMediator.request", deny_io)
    monkeypatch.setattr("src.llm.model_network_mediator.ModelNetworkMediator.request_json", deny_io)
    monkeypatch.setattr("src.skills.general_chat.generate_chat", deny_io)
    prompts = (schedule, "When is the first thing?", "Can you summarize everything we just discussed?")
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": text, "turn_id": f"ui-turn-900-{index}"}
        for index, text in enumerate(prompts, 1)
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))
    answers = {}
    for index in range(1, 4):
        correlated = [
            frame for frame in ws.sent_messages
            if frame.get("turn_id") == f"ui-turn-900-{index}" and frame["type"] in {"chat", "chat_done"}
        ]
        assert [frame["type"] for frame in correlated] == ["chat", "chat_done"]
        answers[index] = correlated[0]["message"].lower()

    assert invocations == [(57, "today" if "today" in schedule else "tomorrow")]
    assert "calendar is loaded" in answers[1]
    if events:
        assert "first fictional event" in answers[2]
        assert "later fictional event" not in answers[2]
    else:
        assert "no first event" in answers[2]
    assert "history currently available" in answers[3] or "enough prior conversation" in answers[3]
    assert not any("external services" in answer or "approve this exact request" in answer for answer in answers.values())
    assert attempts == []

@pytest.mark.parametrize(("intervening", "expected"), [
    ({"text": "calendar", "silent_widget_refresh": True}, "Original fictional event"),
    ({"text": "What's on my calendar tomorrow?", "silent_widget_refresh": True}, "Original fictional event"),
    ({"text": "Show my active reminders"}, "ordinary fallback"),
])
def test_first_event_uses_foreground_calendar_until_topic_changes(monkeypatch, intervening, expected):
    _disable_unrelated_gate(monkeypatch)
    calendar_reads = 0

    async def invoke(_governor, capability_id, params, **kwargs):
        nonlocal calendar_reads
        assert capability_id == 57
        calendar_reads += 1
        title = "Original fictional event" if calendar_reads == 1 else "Background fictional event"
        return ActionResult.ok("Calendar is loaded.", data={"widget": {
            "type": "calendar", "status": "ok", "connected": True, "date": "2026-12-05",
            "summary": "Calendar is loaded.",
            "source_label": "foreground.ics" if calendar_reads == 1 else "background.ics",
            "events": [
                {"title": title, "date": "2026-12-05", "time": "9:00 AM"},
            ],
        }})

    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "calendar", "turn_id": "ui-turn-910-1"},
        {"type": "chat", "turn_id": "ui-turn-910-2", **intervening},
        {"type": "chat", "text": "When is the first thing?", "turn_id": "ui-turn-910-3"},
        {"type": "chat", "text": "Where did that information come from?", "turn_id": "ui-turn-910-4"},
    ])
    with patch("src.skills.general_chat.generate_chat", return_value="ordinary fallback"):
        asyncio.run(brain_server.websocket_endpoint(ws))
    replies = [
        frame["message"] for frame in ws.sent_messages
        if frame.get("turn_id") == "ui-turn-910-3" and frame["type"] == "chat"
    ]
    assert len(replies) == 1
    assert expected in replies[0]
    assert "Background fictional event" not in replies[0]
    provenance = [
        frame["message"] for frame in ws.sent_messages
        if frame.get("turn_id") == "ui-turn-910-4" and frame["type"] == "chat"
    ]
    assert len(provenance) == 1
    assert "background.ics" not in provenance[0]
    if intervening.get("silent_widget_refresh"):
        assert calendar_reads == 2
        assert "Calendar source: foreground.ics." in provenance[0]
    else:
        assert calendar_reads == 1
        assert "foreground.ics" not in provenance[0]



@pytest.mark.parametrize(("prompt", "capability_id"), [
    ("Search the web for public events today", 16),
    ("Can you summarize the public grid storage report today?", 48),
    ("Can you summarize everything we just discussed?", None),
])
def test_local_recap_precedence_preserves_public_research(prompt, capability_id):
    from src.governor.governor_mediator import GovernorMediator

    invocation = GovernorMediator.parse_governed_invocation(prompt)
    assert getattr(invocation, "capability_id", None) == capability_id

@pytest.mark.parametrize(("available", "expected"), [
    (True, "There is no first event"),
    (False, "the preceding calendar result was unavailable"),
])
def test_first_event_distinguishes_empty_and_unavailable_calendar(monkeypatch, available, expected):
    _disable_unrelated_gate(monkeypatch)
    reads = []

    async def invoke(_governor, capability_id, params, **kwargs):
        reads.append(capability_id)
        widget = {"type": "calendar", "status": "ok" if available else "unavailable",
                  "connected": available, "date": "2026-12-05", "events": []}
        make_result = ActionResult.ok if available else ActionResult.failure
        return make_result("Calendar result.", data={"widget": widget})

    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "What's on my calendar today?", "turn_id": "ui-turn-920-1"},
        {"type": "chat", "text": "When is the first thing?", "turn_id": "ui-turn-920-2"},
    ])
    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("No model needed")):
        asyncio.run(brain_server.websocket_endpoint(ws))
    second = [frame for frame in ws.sent_messages
              if frame.get("turn_id") == "ui-turn-920-2" and frame["type"] in {"chat", "chat_done"}]
    assert [frame["type"] for frame in second] == ["chat", "chat_done"]
    assert expected in second[0]["message"]
    assert reads == [57]


def test_repeated_recaps_preserve_pending_approval_and_exclude_hydration(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    invoked = []

    async def _invoke(_governor, capability_id, params, **kwargs):
        invoked.append(capability_id)
        assert capability_id == 61 and params["action"] == "overview"
        return ActionResult.ok("Silent summary must not appear.", request_id="silent-memory")

    monkeypatch.setattr(brain_server, "invoke_governed_capability", _invoke)
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "memory overview", "silent_widget_refresh": True},
        {"type": "chat", "text": "Research public grid storage", "turn_id": "ui-turn-92-1"},
        {"type": "chat", "text": "Summarize our discussion.", "turn_id": "ui-turn-92-2"},
        {"type": "chat", "text": "Recap what we discussed.", "turn_id": "ui-turn-92-3"},
        {"type": "chat", "text": "no", "turn_id": "ui-turn-92-4"},
        {"type": "chat", "text": "Recap what we discussed.", "turn_id": "ui-turn-92-5"},
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))

    def response(index):
        frames = [f for f in ws.sent_messages if f.get("turn_id") == f"ui-turn-92-{index}"
                  and f["type"] in {"chat", "chat_done"}]
        assert [f["type"] for f in frames] == ["chat", "chat_done"]
        return frames[0]["message"]

    assert invoked == [61]
    assert "approve this exact request" in response(1)
    first = response(2)
    assert first == response(3)
    assert "Still pending" in first
    assert "Silent summary" not in first and "memory overview" not in first
    assert "Summarize our discussion." not in first
    assert "Cancelled pending action" in response(4)
    assert "user cancelled the pending governed action" in response(5)
    assert "Still pending" not in response(5)


def test_recap_shows_only_foreground_correlated_receipts_and_keeps_explicit_diagnostics(monkeypatch):
    _disable_unrelated_gate(monkeypatch)

    async def _invoke(_governor, _command, _session_id, **kwargs):
        return 57, ActionResult.ok("Fictional study session at 2 PM.", request_id="foreground-study", data={
            "widget": {"type": "calendar", "status": "ok", "connected": True, "events": []},
        })

    def receipts(session_id):
        rows = []
        for request, origin, label, owner in [
            ("foreground-study", "user_action", "calendar_snapshot", session_id),
            ("silent-memory", "user_action", "memory_hydration", session_id),
            ("diagnostic", "background_read", "os_diagnostics", session_id),
            ("foreground-study", "user_action", "other_session_secret", "another-session"),
        ]:
            common = {
                "request_id": request, "session_id": owner, "activity_origin": origin,
                "capability_id": 57, "capability_name": label, "timestamp_utc": "2026-12-06T12:00:00Z",
            }
            rows.extend([
                {"event_type": "ACTION_ATTEMPTED", **common},
                {"event_type": "ACTION_COMPLETED", "success": True, "status": "completed",
                 "outcome_state": "read_succeeded",
                 "authority_class": "read_only_local", "external_effect": False, **common},
            ])
        return rows

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", _invoke)
    monkeypatch.setattr("src.trust.session_activity.get_session_action_receipts", receipts)
    ws = _ScriptedWebSocket(["calendar", "Summarize our discussion", "What did you actually do?"])
    asyncio.run(brain_server.websocket_endpoint(ws))
    summary, diagnostics = _chat_messages(ws)[-2:]
    assert "Fictional study session at 2 PM" in summary
    assert "Action evidence:" in summary
    assert "Calendar snapshot (Cap 57): read completed successfully" in summary
    assert "Memory hydration" not in summary and "Os diagnostics" not in summary
    assert "Other session secret" not in summary
    assert "Os diagnostics" in diagnostics
    assert "Other session secret" not in diagnostics


def test_recap_window_is_bounded_and_session_scoped():
    first = _ScriptedWebSocket(["hello"] * 9 + ["Summarize our discussion"])
    second = _ScriptedWebSocket(["Summarize our discussion"])
    asyncio.run(brain_server.websocket_endpoint(first))
    asyncio.run(brain_server.websocket_endpoint(second))
    assert "Earlier turns were omitted" in _chat_messages(first)[-1]
    assert "do not have enough prior conversation" in _chat_messages(second)[-1].lower()


def test_recap_omits_credential_bearing_excerpts(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    synthetic_secret = "fictional-credential-for-recap-regression"
    ws = _ScriptedWebSocket([
        f"My API key is {synthetic_secret}",
        "Summarize our discussion.",
    ])
    with patch("src.skills.general_chat.generate_chat", return_value="I heard you."):
        asyncio.run(brain_server.websocket_endpoint(ws))
    assert synthetic_secret not in _chat_messages(ws)[-1]


def test_recap_does_not_repeat_saved_memory_contents(monkeypatch):
    _disable_unrelated_gate(monkeypatch)
    protected = "Fictional private saved value"

    async def _invoke(_governor, capability_id, params, **kwargs):
        assert capability_id == 61 and params["action"] == "show"
        return ActionResult.ok(protected, data={
            "memory_item": {"id": "MEM-RECAP-PRIVATE", "content_display": protected},
        })

    monkeypatch.setattr(brain_server, "invoke_governed_capability", _invoke)
    ws = _ScriptedWebSocket(["memory show MEM-RECAP-PRIVATE", "Summarize our discussion."])
    asyncio.run(brain_server.websocket_endpoint(ws))
    original, recap = _chat_messages(ws)[-2:]
    assert protected in original
    assert protected not in recap
    assert "saved-memory details" in recap
