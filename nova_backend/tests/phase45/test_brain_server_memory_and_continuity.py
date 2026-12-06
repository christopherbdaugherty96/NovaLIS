from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import patch

import pytest
from src import brain_server
from src.actions.action_result import ActionResult
from src.conversation.session_router import GateResult

pytestmark = pytest.mark.slow

from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket


def test_silent_memory_overview_refresh_updates_widget_without_chat_noise(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket([{"type": "chat", "text": "memory overview", "silent_widget_refresh": True}])

    async def _fake_invoke_governed_capability(_governor, capability_id, params, **authority):
        assert capability_id == 61
        assert params.get("action") == "overview"
        return ActionResult.ok(
            "Governed Memory Overview\n\nTotal items: 0",
            data={
                "memory_overview": {
                    "total_count": 0,
                    "tier_counts": {"active": 0, "locked": 0, "deferred": 0},
                    "scope_counts": {"general": 0, "project": 0, "ops": 0},
                    "recent_items": [],
                    "linked_threads": [],
                }
            },
            request_id="mem-overview-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert not any("Governed Memory Overview" in msg for msg in chat_messages)
    assert any(msg.get("type") == "memory_overview" for msg in ws.sent_messages)


def test_silent_memory_list_refresh_updates_widget_without_chat_noise(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket([{"type": "chat", "text": "list memories", "silent_widget_refresh": True}])

    async def _fake_invoke_governed_capability(_governor, capability_id, params, **authority):
        assert capability_id == 61
        assert params.get("action") == "list"
        return ActionResult.ok(
            "Memory Items (1)",
            data={
                "memory_items": [
                    {
                        "id": "MEM-00001",
                        "title": "Pour Social alcohol rule",
                        "tier": "active",
                        "status": "active",
                        "scope": "project",
                        "updated_at": "2026-03-25T12:00:00+00:00",
                        "links": {"project_thread_name": "Pour Social"},
                        "content_display": "Client supplies alcohol; Pour Social does not sell alcohol.",
                    }
                ]
            },
            request_id="mem-list-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert not any("Memory Items (1)" in msg for msg in chat_messages)
    assert any(msg.get("type") == "memory_list" for msg in ws.sent_messages)


def test_silent_memory_show_refresh_updates_widget_without_chat_noise(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket([{"type": "chat", "text": "memory show MEM-00001", "silent_widget_refresh": True}])

    async def _fake_invoke_governed_capability(_governor, capability_id, params):
        assert capability_id == 61
        assert params.get("action") == "show"
        assert params.get("item_id") == "MEM-00001"
        return ActionResult.ok(
            "MEM-00001 (active)",
            data={
                "memory_item": {
                    "id": "MEM-00001",
                    "title": "Pour Social alcohol rule",
                    "body": "Client supplies alcohol; Pour Social does not sell alcohol.",
                    "tier": "active",
                    "status": "active",
                    "scope": "project",
                    "source": "explicit_user_save",
                    "updated_at": "2026-03-25T12:00:00+00:00",
                    "version": 1,
                }
            },
            request_id="mem-show-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert not any("MEM-00001 (active)" in msg for msg in chat_messages)
    assert any(msg.get("type") == "memory_item" for msg in ws.sent_messages)


def test_silent_workspace_home_refresh_updates_widget_without_chat_noise(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket([{"type": "chat", "text": "workspace home", "silent_widget_refresh": True}])

    observed_state = {}

    async def _fake_send_workspace_home_widget(_ws, session_state, project_threads):
        observed_state["session_state"] = session_state
        payload = {
            "type": "workspace_home",
            "summary": "Active workspace: Pour Social.",
            "focus_thread": {"name": "Pour Social", "health_state": "on-track"},
            "recommended_actions": [{"label": "Continue Pour Social", "command": "continue my Pour Social"}],
        }
        session_state["last_workspace_home"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_workspace_home_widget",
        side_effect=_fake_send_workspace_home_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert not any("Workspace Home" in msg for msg in chat_messages)
    assert any(msg.get("type") == "workspace_home" for msg in ws.sent_messages)
    assert int(observed_state["session_state"].get("turn_count") or 0) == 0


def test_silent_operational_context_refresh_updates_widget_without_advancing_turn_count(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    observed_state = {}
    ws = _ScriptedWebSocket([{"type": "chat", "text": "operational context", "silent_widget_refresh": True}])

    async def _fake_send_operational_context_widget(_ws, session_state, project_threads):
        observed_state["session_state"] = session_state
        payload = {
            "type": "operational_context",
            "summary": "Current goal: tighten continuity handling.",
            "continuity_note": "This is session continuity, not durable personal memory.",
            "recommended_actions": [{"label": "Refresh continuity", "command": "operational context"}],
        }
        session_state["last_operational_context"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_operational_context_widget",
        side_effect=_fake_send_operational_context_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert not any("Operational Context" in msg for msg in chat_messages)
    assert any(msg.get("type") == "operational_context" for msg in ws.sent_messages)
    assert int(observed_state["session_state"].get("turn_count") or 0) == 0


def test_workspace_home_command_returns_widget_and_summary(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["workspace home"])

    async def _fake_send_workspace_home_widget(_ws, session_state, project_threads):
        payload = {
            "type": "workspace_home",
            "summary": "Active workspace: Pour Social.",
            "focus_thread": {
                "name": "Pour Social",
                "health_state": "on-track",
                "latest_blocker": "Vendor reply pending",
                "latest_next_action": "Confirm event package",
            },
            "recommended_actions": [{"label": "Continue Pour Social", "command": "continue my Pour Social"}],
        }
        session_state["last_workspace_home"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_workspace_home_widget",
        side_effect=_fake_send_workspace_home_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Workspace Home" in msg for msg in chat_messages)
    assert any("Focus project: Pour Social" in msg for msg in chat_messages)
    assert any(msg.get("type") == "workspace_home" for msg in ws.sent_messages)


def test_analysis_document_flow_refreshes_workspace_and_operational_widgets(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["create analysis report on AI geopolitics"])
    refresh_calls = {"workspace": 0, "operational": 0}

    async def _fake_invoke_governed_capability(_governor, capability_id, params):
        assert capability_id == 54
        return ActionResult.ok(
            "Analysis document created: Doc 1",
            data={
                "analysis_documents": [
                    {
                        "id": 1,
                        "title": "AI geopolitics",
                        "topic": "AI geopolitics",
                        "summary": "Export controls and compute alliances are tightening.",
                    }
                ],
                "document_id": 1,
                "document_title": "AI geopolitics",
                "document_summary": "Export controls and compute alliances are tightening.",
            },
            request_id="analysis-doc-test",
        )

    async def _fake_send_workspace_home_widget(_ws, session_state, project_threads):
        refresh_calls["workspace"] += 1
        payload = {
            "type": "workspace_home",
            "summary": "Active workspace: AI geopolitics.",
            "recent_documents": list(session_state.get("analysis_documents") or []),
        }
        session_state["last_workspace_home"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    async def _fake_send_operational_context_widget(_ws, session_state, project_threads):
        refresh_calls["operational"] += 1
        payload = {
            "type": "operational_context",
            "summary": "Operational context refreshed.",
            "open_report_id": session_state.get("last_analysis_doc_id"),
        }
        session_state["last_operational_context"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ), patch(
        "src.brain_server.send_workspace_home_widget",
        side_effect=_fake_send_workspace_home_widget,
    ), patch(
        "src.brain_server.send_operational_context_widget",
        side_effect=_fake_send_operational_context_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    sent_types = [msg.get("type") for msg in ws.sent_messages]
    assert refresh_calls["workspace"] == 1
    assert refresh_calls["operational"] == 1
    assert "workspace_home" in sent_types
    assert "operational_context" in sent_types
    assert any(msg.get("type") == "chat" and "Analysis document created" in msg.get("message", "") for msg in ws.sent_messages)


def test_operational_context_command_returns_widget_and_summary(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(
        brain_server,
        "_build_trust_review_snapshot",
        lambda: {
            "recent_runtime_activity": [{"title": "Workspace refresh", "detail": "Context updated"}],
            "blocked_conditions": [{"label": "Autonomy", "status": "disabled", "reason": "Invocation-bound"}],
        },
    )

    ws = _ScriptedWebSocket(["create thread Deployment Issue", "operational context"])

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Operational Context" in msg for msg in chat_messages)
    assert any(msg.get("type") == "operational_context" for msg in ws.sent_messages)


def test_reset_operational_context_clears_session_continuity_without_touching_memory(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(
        brain_server,
        "_build_trust_review_snapshot",
        lambda: {
            "trust_review_summary": "Recent actions stay visible here.",
            "recent_runtime_activity": [{"title": "Continuity reset", "detail": "Session continuity cleared"}],
            "blocked_conditions": [{"label": "Autonomy", "status": "disabled", "reason": "Invocation-bound"}],
        },
    )

    ws = _ScriptedWebSocket(["create thread Deployment Issue", "reset operational context"])

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Operational context reset." in msg for msg in chat_messages)
    assert any("Durable governed memory was preserved." in msg for msg in chat_messages)
    assert any(msg.get("type") == "operational_context" for msg in ws.sent_messages)
    assert any(msg.get("type") == "workspace_home" for msg in ws.sent_messages)
    assert any(msg.get("type") == "thread_map" for msg in ws.sent_messages)
    assert any(msg.get("type") == "trust_status" for msg in ws.sent_messages)


def test_assistive_notices_command_returns_widget_and_summary(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["assistive notices"])

    async def _fake_send_assistive_notices_widget(_ws, session_state, project_threads, *, explicit_request=False):
        assert explicit_request is True
        payload = {
            "type": "assistive_notices",
            "summary": "2 assistive notices are worth a quick review.",
            "governance_note": "Notice, ask, then assist.",
            "notices": [
                {
                    "id": "blocked_without_next_step::nova_runtime",
                    "type": "blocked_without_next_step",
                    "title": "A blocker is recorded without a next step",
                    "summary": "Nova Runtime is blocked on: Runtime truth drift",
                    "why_now": "Nova can see a blocker, but there is no follow-up step recorded yet.",
                    "risk_level": "low",
                    "requires_permission": True,
                    "dismiss_command": "dismiss assistive notice blocked_without_next_step::nova_runtime",
                    "resolve_command": "resolve assistive notice blocked_without_next_step::nova_runtime",
                }
            ],
            "recommended_actions": [{"label": "Trust center", "command": "trust center"}],
        }
        session_state["last_assistive_notices"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_assistive_notices_widget",
        side_effect=_fake_send_assistive_notices_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Assistive Notices" in msg for msg in chat_messages)
    assert any(msg.get("type") == "assistive_notices" for msg in ws.sent_messages)


def test_silent_assistive_notice_refresh_updates_widget_without_chat_noise(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    observed_state = {}
    ws = _ScriptedWebSocket([{"type": "chat", "text": "assistive notices", "silent_widget_refresh": True}])

    async def _fake_send_assistive_notices_widget(_ws, session_state, project_threads, *, explicit_request=False):
        observed_state["session_state"] = session_state
        assert explicit_request is False
        payload = {
            "type": "assistive_notices",
            "summary": "1 assistive notice is worth a quick review.",
            "governance_note": "Notice, ask, then assist.",
            "notices": [
                {
                    "id": "repeated_runtime_issue",
                    "type": "repeated_runtime_issue",
                    "title": "Recent runtime issues are repeating",
                    "summary": "Action needs attention, Action needs attention",
                    "why_now": "Calendar unavailable",
                    "risk_level": "low",
                    "requires_permission": False,
                    "dismiss_command": "dismiss assistive notice repeated_runtime_issue",
                    "resolve_command": "resolve assistive notice repeated_runtime_issue",
                }
            ],
            "recommended_actions": [{"label": "System status", "command": "system status"}],
        }
        session_state["last_assistive_notices"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_assistive_notices_widget",
        side_effect=_fake_send_assistive_notices_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert not any("Assistive Notices" in msg for msg in chat_messages)
    assert any(msg.get("type") == "assistive_notices" for msg in ws.sent_messages)
    assert int(observed_state["session_state"].get("turn_count") or 0) == 0


def test_dismiss_assistive_notice_updates_state_and_reports_confirmation(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["assistive notices", "dismiss assistive notice repeated_runtime_issue"])

    async def _fake_send_assistive_notices_widget(_ws, session_state, project_threads, *, explicit_request=False):
        payload = {
            "type": "assistive_notices",
            "summary": "1 assistive notice is worth a quick review.",
            "governance_note": "Notice, ask, then assist.",
            "notices": [],
            "recommended_actions": [{"label": "Assistive notices", "command": "assistive notices"}],
        }
        if not session_state.get("assistive_notice_state", {}).get("items", {}).get("repeated_runtime_issue"):
            payload["notices"] = [
                {
                    "id": "repeated_runtime_issue",
                    "type": "repeated_runtime_issue",
                    "title": "Recent runtime issues are repeating",
                    "summary": "Action needs attention, Action needs attention",
                    "why_now": "Calendar unavailable",
                    "risk_level": "low",
                    "requires_permission": False,
                    "dismiss_command": "dismiss assistive notice repeated_runtime_issue",
                    "resolve_command": "resolve assistive notice repeated_runtime_issue",
                }
            ]
        else:
            payload["summary"] = "No active assistive notices are surfaced right now. 1 handled notice remains hidden until conditions change."
        session_state["last_assistive_notices"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_assistive_notices_widget",
        side_effect=_fake_send_assistive_notices_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("dismissed for this continuity window" in msg for msg in chat_messages)
    assert any(msg.get("type") == "assistive_notices" for msg in ws.sent_messages)


def test_resolve_assistive_notice_updates_state_and_reports_confirmation(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["assistive notices", "resolve assistive notice repeated_runtime_issue"])

    async def _fake_send_assistive_notices_widget(_ws, session_state, project_threads, *, explicit_request=False):
        payload = {
            "type": "assistive_notices",
            "summary": "1 assistive notice is worth a quick review.",
            "governance_note": "Notice, ask, then assist.",
            "notices": [],
            "recommended_actions": [{"label": "Assistive notices", "command": "assistive notices"}],
        }
        if not session_state.get("assistive_notice_state", {}).get("items", {}).get("repeated_runtime_issue"):
            payload["notices"] = [
                {
                    "id": "repeated_runtime_issue",
                    "type": "repeated_runtime_issue",
                    "title": "Recent runtime issues are repeating",
                    "summary": "Action needs attention, Action needs attention",
                    "why_now": "Calendar unavailable",
                    "risk_level": "low",
                    "requires_permission": False,
                    "dismiss_command": "dismiss assistive notice repeated_runtime_issue",
                    "resolve_command": "resolve assistive notice repeated_runtime_issue",
                }
            ]
        else:
            payload["summary"] = "No active assistive notices are surfaced right now. 1 handled notice remains hidden until conditions change."
        session_state["last_assistive_notices"] = payload
        await brain_server.ws_send(_ws, payload)
        return payload

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.send_assistive_notices_widget",
        side_effect=_fake_send_assistive_notices_widget,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("marked resolved for this continuity window" in msg for msg in chat_messages)
    assert any(msg.get("type") == "assistive_notices" for msg in ws.sent_messages)


def test_save_this_uses_last_response_and_routes_to_governed_memory(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(
        brain_server,
        "_local_now",
        lambda: datetime(2026, 3, 21, 10, 15),
    )

    ws = _ScriptedWebSocket(["what time is it", "save this"])

    async def _fake_invoke_governed_capability(_governor, capability_id, params):
        assert capability_id == 61
        assert params.get("action") == "save"
        assert params.get("body") == "It's 10:15 AM on Saturday, March 21."
        assert params.get("source") == "explicit_user_save"
        assert params.get("user_visible") is True
        return ActionResult.ok(
            'Saved. Memory MEM-00001: "It\'s 10:15 AM on Saturday, March 21.".',
            data={"memory_item": {"id": "MEM-00001", "content_display": "It's 10:15 AM on Saturday, March 21."}},
            request_id="memory-save-this-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any('Saved. Memory MEM-00001: "It\'s 10:15 AM on Saturday, March 21.".' in msg for msg in chat_messages)


def test_remember_this_with_inline_text_routes_directly_to_memory(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["remember this: Client supplies alcohol; Pour Social does not sell alcohol."])

    async def _fake_invoke_governed_capability(_governor, capability_id, params):
        assert capability_id == 61
        assert params.get("action") == "save"
        assert params.get("body") == "Client supplies alcohol; Pour Social does not sell alcohol."
        assert params.get("title").startswith("Client supplies alcohol")
        return ActionResult.ok(
            'Saved. Memory MEM-00002: "Client supplies alcohol; Pour Social does not sell alcohol.".',
            data={
                "memory_item": {
                    "id": "MEM-00002",
                    "content_display": "Client supplies alcohol; Pour Social does not sell alcohol.",
                }
            },
            request_id="memory-inline-save-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("MEM-00002" in msg for msg in chat_messages)


def test_save_this_without_prior_content_fails_safe(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["save this"])

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=AssertionError("memory save should not run"),
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("I can save something explicitly, but I need the content first." in msg for msg in chat_messages)


def test_list_memories_alias_routes_to_governed_memory(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["list memories"])

    async def _fake_invoke_governed_capability(_governor, capability_id, params):
        assert capability_id == 61
        assert params.get("action") == "list"
        return ActionResult.ok(
            "Memory Items (1)\n- MEM-00003 | active | Example",
            data={"memory_items": [{"id": "MEM-00003", "title": "Example", "tier": "active"}]},
            request_id="memory-list-alias-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Memory Items (1)" in msg for msg in chat_messages)


def test_show_that_memory_uses_last_saved_memory_reference(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(
        [
            "remember this: Client supplies alcohol; Pour Social does not sell alcohol.",
            "show that memory",
        ]
    )
    calls: list[tuple[int, dict]] = []

    async def _fake_invoke_governed_capability(_governor, capability_id, params):
        calls.append((capability_id, dict(params)))
        if len(calls) == 1:
            return ActionResult.ok(
                'Saved. Memory MEM-00010: "Client supplies alcohol; Pour Social does not sell alcohol.".',
                data={"memory_item": {"id": "MEM-00010", "content_display": "Client supplies alcohol; Pour Social does not sell alcohol."}},
                request_id="memory-save-test",
            )
        assert capability_id == 61
        assert params.get("action") == "show"
        assert params.get("item_id") == "MEM-00010"
        return ActionResult.ok(
            "MEM-00010 (active)\nTitle: Pour Social alcohol policy\nScope: project\nStatus: active\nSource: explicit_user_save\n\nClient supplies alcohol; Pour Social does not sell alcohol.",
            data={"memory_item": {"id": "MEM-00010", "title": "Pour Social alcohol policy", "status": "active"}},
            request_id="memory-show-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("MEM-00010 (active)" in msg for msg in chat_messages)


def test_delete_that_memory_requires_confirmation_then_executes(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(
        [
            "remember this: Client supplies alcohol; Pour Social does not sell alcohol.",
            "delete that memory",
            "yes",
        ]
    )
    calls: list[tuple[int, dict]] = []

    async def _fake_invoke_governed_capability(_governor, capability_id, params, **authority):
        calls.append((capability_id, dict(params)))
        if len(calls) == 1:
            return ActionResult.ok(
                'Saved. Memory MEM-00011: "Client supplies alcohol; Pour Social does not sell alcohol.".',
                data={"memory_item": {"id": "MEM-00011", "title": "Pour Social alcohol policy"}},
                request_id="memory-save-test",
            )
        assert capability_id == 61
        assert params.get("action") == "delete"
        assert params.get("item_id") == "MEM-00011"
        assert "confirmed" not in params
        assert authority.get("approval_id")
        return ActionResult.ok(
            "Deleted memory MEM-00011.\nTry next:\n- list memories\n- memory overview",
            data={"memory_item": {"id": "MEM-00011"}},
            request_id="memory-delete-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Delete memory MEM-00011" in msg for msg in chat_messages)
    assert any("Deleted memory MEM-00011." in msg for msg in chat_messages)


def test_edit_that_memory_requires_confirmation_then_supersedes(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(
        [
            "remember this: Client supplies alcohol; Pour Social does not sell alcohol.",
            "edit that memory: Client supplies alcohol for private events only; Pour Social does not sell alcohol.",
            "yes",
        ]
    )
    calls: list[tuple[int, dict]] = []

    async def _fake_invoke_governed_capability(_governor, capability_id, params, **authority):
        calls.append((capability_id, dict(params)))
        if len(calls) == 1:
            return ActionResult.ok(
                'Saved. Memory MEM-00012: "Client supplies alcohol; Pour Social does not sell alcohol.".',
                data={"memory_item": {"id": "MEM-00012", "title": "Pour Social alcohol policy"}},
                request_id="memory-save-test",
            )
        assert capability_id == 61
        assert params.get("action") == "supersede"
        assert params.get("item_id") == "MEM-00012"
        assert params.get("new_body") == "Client supplies alcohol for private events only; Pour Social does not sell alcohol."
        assert params.get("source") == "explicit_user_edit"
        assert "confirmed" not in params
        assert authority.get("approval_id")
        return ActionResult.ok(
            "Updated memory with replacement item MEM-00013.\nTry next:\n- memory show MEM-00013\n- list memories\n- memory unlock MEM-00013",
            data={"memory_item": {"id": "MEM-00013", "source": "explicit_user_edit"}},
            request_id="memory-edit-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Update memory MEM-00012" in msg for msg in chat_messages)
    assert any("Updated memory with replacement item MEM-00013." in msg for msg in chat_messages)


def test_natural_memory_correction_requires_grounding_and_confirmation(monkeypatch):
    from src.actions.action_result import ActionResult
    from src.websocket.session_handler import natural_memory_correction_command

    assert natural_memory_correction_command(
        "actually change my Wave C test color to green",
        "",
    ) == ""
    assert natural_memory_correction_command(
        "actually change my Wave C test color to green",
        "MEM-00014",
        {"title": "Wave C test color"},
    ) == "edit last memory: Wave C test color is green."
    assert natural_memory_correction_command(
        "actually change my phone number to 555-0100",
        "MEM-00014",
        {"title": "Wave C test color", "body": "My Wave C test color is blue."},
    ) == ""

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    ws = _ScriptedWebSocket(
        [
            "remember this: My Wave C test color is blue.",
            "actually change my Wave C test color to green",
            "yes",
        ]
    )
    calls: list[tuple[int, dict]] = []

    async def _fake_invoke_governed_capability(_governor, capability_id, params, **authority):
        calls.append((capability_id, dict(params)))
        if len(calls) == 1:
            return ActionResult.ok(
                "Saved memory MEM-00014.",
                data={"memory_item": {"id": "MEM-00014", "title": "Wave C test color"}},
                request_id="memory-save-test",
            )
        assert capability_id == 61
        assert params.get("action") == "supersede"
        assert params.get("item_id") == "MEM-00014"
        assert params.get("new_body") == "Wave C test color is green."
        assert authority.get("approval_id")
        return ActionResult.ok(
            "Updated memory with replacement item MEM-00015.",
            data={"memory_item": {"id": "MEM-00015", "source": "explicit_user_edit"}},
            request_id="memory-edit-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    chat_messages = _chat_messages(ws)
    assert any("Update memory MEM-00014" in msg for msg in chat_messages)
    assert any("Updated memory with replacement item MEM-00015." in msg for msg in chat_messages)


def test_natural_memory_correction_rejects_unrelated_last_memory_subject(monkeypatch):
    from src.actions.action_result import ActionResult

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    ws = _ScriptedWebSocket(
        [
            "remember this: My Wave C test color is blue.",
            "actually change my phone number to 555-0100",
        ]
    )
    calls: list[tuple[int, dict]] = []

    async def _fake_invoke_governed_capability(_governor, capability_id, params, **_authority):
        calls.append((capability_id, dict(params)))
        return ActionResult.ok(
            "Saved memory MEM-00016.",
            data={
                "memory_item": {
                    "id": "MEM-00016",
                    "title": "Wave C test color",
                    "body": "My Wave C test color is blue.",
                }
            },
            request_id="memory-save-mismatch-test",
        )

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")), patch(
        "src.brain_server.invoke_governed_capability",
        side_effect=_fake_invoke_governed_capability,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert len(calls) == 1
    assert calls[0][0] == 61
    chat_messages = _chat_messages(ws)
    assert any("couldn't tie that correction" in msg for msg in chat_messages)
    assert any("didn't change memory" in msg for msg in chat_messages)


def test_general_chat_receives_relevant_explicit_memory_context(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )

    ws = _ScriptedWebSocket(["What do we remember about Pour Social and alcohol service?"])
    prompts: list[str] = []

    def _fake_generate_chat(prompt: str, **kwargs):
        prompts.append(prompt)
        return "The saved note says the client supplies alcohol and Pour Social does not sell alcohol."

    monkeypatch.setattr(
        brain_server,
        "_select_relevant_memory_context",
        lambda *args, **kwargs: [
            {
                "id": "MEM-00020",
                "content": "Client supplies alcohol; Pour Social does not sell alcohol.",
                "thread_name": "Pour Social",
                "source": "explicit_user_save",
            }
        ],
    )

    with patch("src.skills.general_chat.generate_chat", side_effect=_fake_generate_chat):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert prompts
    assert "Relevant confirmed memory MEM-00020 (thread: Pour Social): Client supplies alcohol; Pour Social does not sell alcohol." in prompts[-1]


@pytest.mark.parametrize(
    ("question", "expected_action", "expected_query"),
    [
        ("What do you remember about me?", "overview", None),
        ("Show my saved memories", "list", None),
        ("What do you remember about my preferences?", "search", "my preferences"),
        ("What did I tell you about my insurance studies?", "search", "my insurance studies"),
        ("What am I currently working on?", None, None),
        ("What do I need to accomplish tomorrow?", None, None),
        ("How does insurance work?", None, None),
    ],
)
def test_natural_recall_mediation(question, expected_action, expected_query):
    from src.governor.governor_mediator import GovernorMediator

    result = GovernorMediator.parse_governed_invocation(question, memory_recall_topic="insurance studies")
    if expected_action is None:
        assert getattr(result, "capability_id", None) != 61
    else:
        assert result.capability_id == 61
        assert result.params["action"] == expected_action
        assert result.params.get("query") == expected_query


def test_natural_recall_followups_use_current_governed_memory(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from src.executors.memory_governance_executor import MemoryGovernanceExecutor
    from src.memory.governed_memory_store import GovernedMemoryStore
    from src.memory.memory_skill import MemorySkill

    store = GovernedMemoryStore(tmp_path / "memory.json")
    skill = MemorySkill(store=store)
    original = asyncio.run(skill.handle("remember that my insurance studies start Monday")).data["memory_item"]
    current = asyncio.run(skill.handle(
        f"update memory {original['id']}: my insurance studies start Thursday"
    )).data["memory_item"]
    executor = MemoryGovernanceExecutor(store=store)
    calls = []

    async def invoke(_governor, capability_id, params, **authority):
        assert capability_id == 61
        calls.append(params["action"])
        result = executor.execute(SimpleNamespace(params=params, request_id="recall-test"))
        if params["action"] == "search" and calls.count("search") == 1:
            store.delete_item(current["id"], confirmed=True)
        return result

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "What did I tell you about my insurance studies?"},
        {"type": "chat", "text": "list memories", "silent_widget_refresh": True},
        {"type": "chat", "text": "What else did I tell you about that?"},
        {"type": "chat", "text": "memory overview"},
        {"type": "chat", "text": "What else did I tell you about that?"},
    ])
    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        asyncio.run(brain_server.websocket_endpoint(ws))

    answers = _chat_messages(ws)
    assert calls == ["search", "list", "search", "overview"]
    assert any(current["id"] in answer and "Thursday" in answer for answer in answers)
    assert not any(original["id"] in answer or "Monday" in answer for answer in answers)
    assert any("could not find a strong governed memory match" in answer for answer in answers)
    assert any("What topic should I look for in your saved memories?" in answer for answer in answers)


def test_explicit_recall_with_research_terms_dispatches_only_to_governed_memory(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from src.executors.memory_governance_executor import MemoryGovernanceExecutor
    from src.governor.governor_mediator import GovernorMediator
    from src.memory.governed_memory_store import GovernedMemoryStore

    requests = [
        ("What did I tell you about my current insurance studies?", "my current insurance studies"),
        ("What do you remember about my stock portfolio?", "my stock portfolio"),
        ("What did I tell you about my health yesterday?", "my health yesterday"),
    ]
    calls = []
    executor = MemoryGovernanceExecutor(store=GovernedMemoryStore(tmp_path / "memory.json"))

    async def invoke(_governor, capability_id, params, **authority):
        calls.append((capability_id, params["action"], params["query"]))
        assert capability_id == 61
        return executor.execute(SimpleNamespace(params=params, request_id="recall"))

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)
    ws = _ScriptedWebSocket([{"type": "chat", "text": question} for question, _ in requests])
    with (
        patch("src.skills.general_chat.generate_chat") as model,
        patch("src.governor.network_mediator.NetworkMediator.request") as network,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    assert calls == [(61, "search", topic) for _, topic in requests]
    model.assert_not_called()
    network.assert_not_called()
    assert sum("could not find a strong governed memory match" in answer for answer in _chat_messages(ws)) == len(
        requests
    )
    assert GovernorMediator.parse_governed_invocation("look up today's stock market news").capability_id == 16
    assert GovernorMediator.parse_governed_invocation("research AI regulation trends").capability_id == 48


def test_memory_topic_clarification_is_single_turn_and_session_scoped(monkeypatch):
    calls = []

    async def invoke(_governor, capability_id, params, **authority):
        calls.append((capability_id, params.get("action"), params.get("query")))
        return ActionResult.ok("Isolated result.", data={}, request_id="clarification")

    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)

    def run(*messages):
        ws = _ScriptedWebSocket([
            {"type": "chat", "text": message} if isinstance(message, str) else message
            for message in messages
        ])
        asyncio.run(brain_server.websocket_endpoint(ws))
        return _chat_messages(ws)

    prompt = "What else did I tell you about that?"
    with patch("src.governor.network_mediator.NetworkMediator.request") as network:
        answers = run(
            prompt,
            {"type": "chat", "text": "list memories", "silent_widget_refresh": True},
            "my current stock portfolio?",
            "memory overview",
            prompt,
            "never mind",
            prompt,
            "What is on my calendar?",
            prompt,
            {"type": "cancel"},
            prompt,
        )
        run("calendar")
        network.assert_not_called()

    assert calls == [
        (61, "list", None),
        (61, "search", "my current stock portfolio"),
        (61, "overview", None),
        (57, None, None),
        (57, None, None),
    ]
    assert any("canceled the memory lookup" in answer for answer in answers)
    assert sum("What topic should I look for" in answer for answer in answers) == 5


def test_memory_cancellation_acknowledges_the_dashboard_turn(monkeypatch):
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    ws = _ScriptedWebSocket([
        {"type": "chat", "turn_id": "ui-turn-100-1", "text": "What else did I tell you about that?"},
        {"type": "chat", "turn_id": "ui-turn-100-2", "text": "never mind"},
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))

    prompt_index = next(
        i for i, msg in enumerate(ws.sent_messages)
        if "What topic should I look for" in msg.get("message", "")
    )
    frames = [msg for msg in ws.sent_messages[prompt_index:] if msg.get("type") in {"chat", "chat_done"}]
    assert [(frame["type"], frame["turn_id"]) for frame in frames] == [
        ("chat", "ui-turn-100-1"),
        ("chat_done", "ui-turn-100-1"),
        ("chat", "ui-turn-100-2"),
        ("chat_done", "ui-turn-100-2"),
    ]
    assert "canceled the memory lookup" in frames[2]["message"]


def test_memory_clarification_owns_its_turn_after_calendar_and_reminders(monkeypatch):
    async def calendar(_governor, command, _session_id, **kwargs):
        assert command.startswith("calendar")
        return None, ActionResult.ok(
            "Nothing on your calendar today.",
            data={"widget": {"type": "calendar", "connected": True, "events": [], "scope": "today"}},
        )

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", calendar)
    prompts = [
        "calendar",
        "And the day after that?",
        "What do you remember about me?",
        "What did I tell you about my insurance studies?",
        "Show my reminders",
        "What else did I tell you about that?",
        "my current stock portfolio?",
        "Show my reminders",
        "What else did I tell you about that?",
        "never mind",
    ]
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": text, "turn_id": f"ui-turn-100-{i}"}
        for i, text in enumerate(prompts, 1)
    ])
    with (
        patch("src.skills.general_chat.generate_chat") as model,
        patch("src.governor.network_mediator.NetworkMediator.request") as network,
    ):
        asyncio.run(brain_server.websocket_endpoint(ws))

    def answer(i):
        frames = [
            frame for frame in ws.sent_messages
            if frame.get("turn_id") == f"ui-turn-100-{i}" and frame["type"] in {"chat", "chat_done"}
        ]
        assert [frame["type"] for frame in frames] == ["chat", "chat_done"]
        return frames[0]["message"]

    assert "What topic should I look for" in answer(6)
    assert "governed memory match" in answer(7) or "Memory Search Matches" in answer(7)
    assert "What topic should I look for" in answer(9)
    assert "canceled the memory lookup" in answer(10)
    model.assert_not_called()
    network.assert_not_called()


def test_source_questions_follow_foreground_calendar_and_memory(monkeypatch):
    async def calendar(_governor, command, _session_id, **kwargs):
        if command.casefold() == "weather":
            return None, ActionResult.ok(
                "Cloudy.",
                data={"widget": {"type": "weather", "data": {"summary": "Cloudy.", "provider": "Fixture Weather"}}},
            )
        assert command == "calendar"
        return None, ActionResult.ok(
            "Nothing on your calendar today.",
            data={"widget": {"type": "calendar", "connected": True, "source_label": "example.ics"}},
        )

    async def memory(_governor, capability, params, **kwargs):
        assert capability == 61
        if params["action"] == "show":
            data = {"memory_item": {"id": "MEM-EXAMPLE", "source": "explicit_user_save"}}
        else:
            data = {"memory_items": []}
        return ActionResult.ok("Saved memory result.", data=data)

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", calendar)
    monkeypatch.setattr(brain_server, "invoke_governed_capability", memory)
    source = "Where did you get that information?"
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "weather"},
        {"type": "chat", "text": "calendar", "silent_widget_refresh": True},
        {"type": "chat", "text": source},
        {"type": "chat", "text": "calendar"},
        {"type": "chat", "text": "What did I tell you about my insurance studies?"},
        {"type": "chat", "text": "calendar", "silent_widget_refresh": True},
        {"type": "chat", "text": source},
        {"type": "chat", "text": "memory show MEM-EXAMPLE"},
        {"type": "chat", "text": "What is the source for that memory?"},
        {"type": "chat", "text": "calendar"},
        {"type": "chat", "text": source},
        {"type": "chat", "text": "Show my reminders"},
        {"type": "chat", "text": source},
        {"type": "chat", "text": "What is the source for the earlier calendar?"},
        {"type": "chat", "text": source},
        {"type": "chat", "text": "hello"},
        {"type": "chat", "text": source},
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))
    answers = _chat_messages(ws)
    assert any("Sourced weather facts" in answer and "Fixture Weather" in answer for answer in answers)
    assert any("no matching record" in answer for answer in answers)
    assert any("Saved memory records: MEM-EXAMPLE (explicit_user_save)" in answer for answer in answers)
    assert any("Calendar source: example.ics" in answer for answer in answers)
    reminder_source_indices = [i for i, answer in enumerate(answers) if "locally saved reminders" in answer]
    assert len(reminder_source_indices) == 2
    before, after = reminder_source_indices
    assert any("Calendar source: example.ics" in answer for answer in answers[before + 1:after])
    assert "I don't have source evidence" in answers[-1]


@pytest.mark.parametrize("saved_count", [0, 2])
def test_memory_overview_source_cites_displayed_records(monkeypatch, tmp_path, saved_count):
    from types import SimpleNamespace

    from src.executors.memory_governance_executor import MemoryGovernanceExecutor
    from src.memory.governed_memory_store import GovernedMemoryStore
    from src.memory.memory_skill import MemorySkill

    store = GovernedMemoryStore(tmp_path / "memory.json")
    skill = MemorySkill(store=store)
    for material in ("marine biology", "ceramics")[:saved_count]:
        result = asyncio.run(skill.handle(f"remember that I am studying {material}"))
        assert result.success
    executor = MemoryGovernanceExecutor(store=store)
    records = store.summarize_overview()["recent_items"]
    assert len(records) == saved_count

    async def invoke(_governor, capability_id, params, **authority):
        assert capability_id == 61
        assert params["action"] == "overview"
        return executor.execute(SimpleNamespace(params=params, request_id="overview-source"))

    monkeypatch.setattr(brain_server, "invoke_governed_capability", invoke)
    ws = _ScriptedWebSocket([
        {"type": "chat", "text": "What do you remember about me?", "turn_id": "ui-turn-100-1"},
        {"type": "chat", "text": "Where did that information come from?", "turn_id": "ui-turn-100-2"},
    ])
    asyncio.run(brain_server.websocket_endpoint(ws))
    replies = {
        frame["turn_id"]: frame["message"] for frame in ws.sent_messages
        if frame.get("type") == "chat" and frame.get("turn_id")
    }
    assert "Governed Memory Overview" in replies["ui-turn-100-1"]
    source_reply = replies["ui-turn-100-2"]
    if records:
        for record in records:
            assert record["id"] in replies["ui-turn-100-1"]
            assert f"{record['id']} ({record['source']})" in source_reply
    else:
        assert "no saved records to cite" in source_reply
        assert "MEM-" not in source_reply


@pytest.mark.parametrize(("question", "expected"), [
    ("Do I have any reminders I should handle?", "active"),
    ("Are there any reminders I need to take care of?", "active"),
    ("Do I have any upcoming reminders?", "upcoming"),
    ("Are there any reminders due right now?", "due"),
    ("Show my overdue reminders", "overdue"),
    ("List my completed reminders", "completed"),
    ("Delete my completed reminders", None),
    ("What should I do about my reminders?", None),
])
def test_read_only_reminder_intent(question, expected):
    from src.websocket.intent_patterns import reminder_read_scope

    assert reminder_read_scope(question) == expected


@pytest.mark.parametrize(("prompt", "expected"), [
    ("Do I have any reminders I should handle?", "active"),
    ("Show my active reminders", "active"),
    ("Any overdue reminders?", "overdue"),
    ("Do I have any upcoming reminders?", "upcoming"),
    ("Are there any reminders due right now?", "due"),
    ("List my completed reminders", "completed"),
    ("Show my active reminders overdue", None),
    ("Delete my completed reminders", None),
])
def test_scoped_reminder_reply_is_correlated_and_read_only(monkeypatch, tmp_path, prompt, expected):
    from src.tasks.notification_schedule_store import NotificationScheduleStore

    state = tmp_path / "schedules.json"
    store = NotificationScheduleStore(state)
    original = state.read_bytes()
    read = patch.object(store, "list_reminders", wraps=store.list_reminders)
    monkeypatch.setattr(brain_server, "NotificationScheduleStore", lambda: store)
    turn_id = "ui-turn-123-1"
    ws = _ScriptedWebSocket([{"type": "chat", "text": prompt, "turn_id": turn_id}])
    with read as list_reminders:
        asyncio.run(brain_server.websocket_endpoint(ws))
    replies = [
        message["message"] for message in ws.sent_messages
        if message.get("type") == "chat" and message.get("turn_id") == turn_id
    ]
    if expected is None:
        list_reminders.assert_not_called()
        assert not any("No completed reminders" in reply or "No active reminders" in reply for reply in replies)
    else:
        list_reminders.assert_called_once_with(expected)
        assert replies == [f"No {expected} reminders."]
        assert any(
            message.get("type") == "chat_done" and message.get("turn_id") == turn_id
            for message in ws.sent_messages
        )
    assert state.read_bytes() == original


@pytest.mark.parametrize("apostrophe", ["'", "\u2018", "\u2019", "\u02bc"])
def test_calendar_intent_accepts_typographic_apostrophes(apostrophe):
    from src.governor.governor_mediator import GovernorMediator

    result = GovernorMediator.parse_governed_invocation(f"What{apostrophe}s on my calendar tomorrow?")
    assert result.capability_id == 57
    assert result.params["scope"] == "tomorrow"


def test_calendar_matching_does_not_normalize_memory_payload():
    from src.governor.governor_mediator import GovernorMediator

    result = GovernorMediator.parse_governed_invocation("memory save Test: Chris’s umbrella")
    assert result.capability_id == 61
    assert "Chris’s umbrella" in result.params.values()


@pytest.mark.parametrize(("status", "expected"), [
    ("available", "Review practice exam (planning)"),
    ("empty", "No goals yet."),
    ("unavailable", "I can't read your goals right now."),
])
def test_goal_list_chat_reads_dashboard_store(monkeypatch, tmp_path, status, expected):
    from src.durability.corruption import StateCorruptError
    from src.goals.goal_store import GoalStore

    store = GoalStore(tmp_path / "goals.json")
    if status == "available":
        store.create_goal({"title": "Review practice exam"})

    def read_unavailable():
        raise StateCorruptError("goals", tmp_path / "goals.json", "fixture")

    if status == "unavailable":
        monkeypatch.setattr(store, "list_goals", read_unavailable)
    monkeypatch.setattr("src.goals.goal_store.goal_store", store)
    ws = _ScriptedWebSocket([{"type": "chat", "text": "What goals am I tracking?"}])
    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model should not run")):
        asyncio.run(brain_server.websocket_endpoint(ws))
    assert any(expected in reply for reply in _chat_messages(ws))


def test_reminder_status_reads_keep_completed_out_of_due(tmp_path):
    from datetime import timedelta, timezone

    from src.tasks.notification_schedule_store import NotificationScheduleStore

    now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    store = NotificationScheduleStore(tmp_path / "schedules.json")
    for title, offset in (("overdue", -2), ("due", 0), ("upcoming", 1), ("completed", -1)):
        row = store.create_schedule(
            kind="reminder", title=title, body="Fictional", recurrence="once",
            next_run_at=now + timedelta(minutes=offset),
        )
        if title == "completed":
            store.record_delivery_outcome(row["id"], outcome="delivered", now=now, surfaced=True)

    for scope, expected in {
        "active": {"overdue", "due", "upcoming"},
        "due": {"overdue", "due"},
        "overdue": {"overdue"},
        "upcoming": {"upcoming"},
        "completed": {"completed"},
    }.items():
        assert {row["title"] for row in store.list_reminders(scope, now=now)} == expected

@pytest.mark.parametrize(
    ("domain", "status", "expected"),
    [
        ("calendar", "populated", "Calendar source: foreground.ics"),
        ("calendar", "empty", "Calendar source: foreground.ics"),
        ("calendar", "unavailable", "calendar was unavailable"),
        ("memory", "populated", "MEM-CEDAR (explicit_user_save)"),
        ("memory", "empty", "no matching record"),
        ("memory", "unavailable", "memory result was unavailable"),
        ("reminders", "populated", "locally saved reminders"),
        ("reminders", "empty", "locally saved reminders"),
        ("reminders", "unavailable", "saved reminders were unavailable"),
        ("weather", "populated", "Fixture Weather"),
        ("weather", "unavailable", "Weather was unavailable"),
    ],
)
def test_foreground_sources_ignore_silent_calendar_refresh(monkeypatch, tmp_path, domain, status, expected):
    from src.durability.corruption import StateCorruptError

    command = {
        "calendar": "calendar",
        "memory": "memory search cedar",
        "reminders": "Show my active reminders",
        "weather": "weather",
    }[domain]
    calendar_reads = 0
    invocations = []

    async def widget(_governor, text, _sid, **kwargs):
        nonlocal calendar_reads
        invocations.append(text)
        if text.casefold() == "weather":
            if status == "unavailable":
                return None, None
            return None, ActionResult.ok("Cloudy.", data={
                "widget": {"type": "weather", "data": {"summary": "Cloudy.", "provider": "Fixture Weather"}},
            })
        assert text == "calendar"
        calendar_reads += 1
        if domain == "calendar" and calendar_reads == 1 and status == "unavailable":
            return None, None
        is_foreground = calendar_reads == 1
        return None, ActionResult.ok("Fixture calendar.", data={
            "widget": {
                "type": "calendar", "status": "ok", "connected": True, "date": "2026-12-05",
                "source_label": "foreground.ics" if is_foreground else "background.ics",
                "events": [{"title": "Cedar", "time": "9:00 AM"}] if status == "populated" else [],
            },
        })

    async def memory(_governor, capability, params, **kwargs):
        invocations.append(capability)
        assert capability == 61 and params["action"] == "search"
        if status == "unavailable":
            return ActionResult.failure("Saved memory unavailable.")
        records = [{"id": "MEM-CEDAR", "source": "explicit_user_save"}] if status == "populated" else []
        return ActionResult.ok("Fixture memory.", data={"memory_items": records})

    def reminders(_store, _scope):
        if status == "unavailable":
            raise StateCorruptError("reminders", tmp_path / "reminders.json", "synthetic unreadable state")
        return [{"title": "Cedar"}] if status == "populated" else []

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", widget)
    monkeypatch.setattr(brain_server, "invoke_governed_capability", memory)
    monkeypatch.setattr(brain_server.NotificationScheduleStore, "list_reminders", reminders)
    turns = [
        {"type": "chat", "text": command, "turn_id": "ui-turn-81-1"},
        {"type": "chat", "text": "calendar", "turn_id": "ui-turn-81-2", "silent_widget_refresh": True},
        {"type": "chat", "text": "Where did you get that information?", "turn_id": "ui-turn-81-3"},
    ]
    ws = _ScriptedWebSocket(turns)
    asyncio.run(brain_server.websocket_endpoint(ws))
    source_turn = [
        frame for frame in ws.sent_messages
        if frame.get("turn_id") == "ui-turn-81-3" and frame["type"] in {"chat", "chat_done"}
    ]
    assert [frame["type"] for frame in source_turn] == ["chat", "chat_done"]
    assert expected in source_turn[0]["message"]
    assert "background.ics" not in source_turn[0]["message"]
    assert len(invocations) == (1 if domain == "reminders" else 2)

@pytest.mark.parametrize(
    ("command", "followup", "expected_answer", "expected_source"),
    [
        ("calendar", "Tell me more about the second event", "Sourced calendar event", "calendar-fixture.ics"),
        ("weather", "What does that mean?", "Sourced weather facts", "Fixture Weather"),
    ],
)
def test_substantive_grounded_followup_owns_sources(monkeypatch, command, followup, expected_answer, expected_source):
    invoked = []

    async def invoke(_governor, text, _sid, **kwargs):
        invoked.append(text.casefold())
        assert text.casefold() == command
        widget = {
            "type": "calendar", "status": "ok", "connected": True, "source_label": "calendar-fixture.ics",
            "summary": "Two events.", "events": [
                {"title": "First", "time": "9:00 AM", "date": "2026-12-06"},
                {"title": "Second", "time": "2:00 PM", "date": "2026-12-06"},
            ],
        } if command == "calendar" else {
            "type": "weather", "data": {"summary": "Cloudy.", "provider": "Fixture Weather"},
        }
        return None, ActionResult.ok("Fixture.", data={"widget": widget})

    def deny(*args, **kwargs):
        raise AssertionError("Grounded follow-ups must not invoke another capability")

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", invoke)
    monkeypatch.setattr(brain_server, "invoke_governed_capability", deny)
    turns = [
        {"type": "chat", "text": text, "turn_id": f"ui-turn-82-{index}"}
        for index, text in enumerate((command, followup, "Show sources"), 1)
    ]
    ws = _ScriptedWebSocket(turns)
    asyncio.run(brain_server.websocket_endpoint(ws))
    assert invoked == [command]
    for index, expected in ((2, expected_answer), (3, expected_source)):
        frames = [
            f for f in ws.sent_messages
            if f.get("turn_id") == f"ui-turn-82-{index}" and f["type"] in {"chat", "chat_done"}
        ]
        assert [f["type"] for f in frames] == ["chat", "chat_done"]
        assert expected in frames[0]["message"]
