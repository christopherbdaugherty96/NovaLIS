"""Offline normal-chat journey for a fictional sourced conversation.

The local model answer is mocked. This checks WebSocket routing and source
continuity, not hosted transport, model quality, or live provider readiness.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from src import brain_server
from src.actions.action_result import ActionResult
from src.websocket import session_handler
from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket

pytestmark = pytest.mark.slow


FICTIONAL_STORIES = [
    {
        "title": "Fictional Cedar council opens a bridge survey",
        "source": "Fictional Cedar Bulletin",
        "url": "https://example.test/cedar-bridge",
        "summary": "The council opened a public survey about bridge repairs; no repair decision was made.",
    },
    {
        "title": "Fictional Harbor Library extends Saturday hours",
        "source": "Fictional Harbor Gazette",
        "url": "https://example.test/harbor-library",
        "summary": "The library will close at 6 PM on Saturdays during January.",
    },
]


def test_fictional_news_science_and_explicit_story_return_stays_grounded(monkeypatch):
    """Four user turns need no provider access and only one mocked model turn."""

    monkeypatch.setattr(
        "src.governor.network_mediator.NetworkMediator._resolve_host",
        lambda *_: pytest.fail("The fictional conversation attempted DNS"),
    )
    monkeypatch.setattr(
        "src.governor.network_mediator.NetworkMediator._new_session",
        lambda *_: pytest.fail("The fictional conversation attempted HTTP"),
    )
    timelines = []
    trim = session_handler._trim_session_context

    def capture_timeline(context, state):
        trim(context, state)
        timelines.append([dict(row) for row in context])

    monkeypatch.setattr(session_handler, "_trim_session_context", capture_timeline)

    async def fictional_news(_governor, command, _session_id, **_kwargs):
        assert command == "news"
        return 56, ActionResult.ok(
            "Two fictional headlines loaded.",
            capability_id=56,
            data={"widget": {"type": "news", "items": FICTIONAL_STORIES}},
        )

    monkeypatch.setattr(brain_server, "invoke_governed_text_command", fictional_news)
    monkeypatch.setattr(
        "src.memory.governed_memory_store.GovernedMemoryStore.list_items",
        lambda self, **kwargs: [],
    )
    ws = _ScriptedWebSocket(
        [
            "news",
            "What did the second story say?",
            "Explain photosynthesis in one sentence.",
            "Back to story 2: what did the source actually say?",
        ]
    )

    with patch(
        "src.skills.general_chat.generate_chat",
        return_value="Photosynthesis converts light into chemical energy in plants.",
    ) as model:
        asyncio.run(brain_server.websocket_endpoint(ws))

    replies = _chat_messages(ws)
    assert len(replies) >= 4, replies
    story_reply, science_reply, return_reply = replies[-3:]

    assert "Fictional Harbor Library extends Saturday hours" in story_reply
    assert "Fictional Harbor Gazette" in story_reply
    assert "6 PM on Saturdays during January" in story_reply
    assert "Photosynthesis converts light into chemical energy" in science_reply
    assert "Fictional Harbor" not in science_reply
    assert "Fictional Cedar" not in science_reply
    assert "Fictional Harbor Library extends Saturday hours" in return_reply
    assert "Fictional Harbor Gazette" in return_reply
    assert "6 PM on Saturdays during January" in return_reply
    assert "bridge" not in return_reply.lower()
    assert "Fictional Cedar" not in return_reply
    assert model.call_count == 1

    user_turns = [row["content"] for row in timelines[-1] if row["role"] == "user"]
    assert user_turns == [
        "What did the second story say?",
        "Explain photosynthesis in one sentence.",
        "Back to story 2: what did the source actually say?",
    ], timelines[-1]
