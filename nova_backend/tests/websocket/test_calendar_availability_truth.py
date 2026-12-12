from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from src import brain_server
from src.conversation.session_router import GateResult
from tests.phase45._websocket_test_helpers import _ScriptedWebSocket, _chat_messages


@pytest.mark.parametrize(
    'status,success,summary,expected',
    [
        ('not_connected',False,'Not connected.','Your calendar is not connected'),
        ('unavailable',False,'Unavailable.','Calendar data is currently unavailable'),
        ('ok',True,'Nothing on your calendar today.','Nothing on your calendar today.'),
        ('ok',True,'2:00 PM Synthetic Workshop','2:00 PM Synthetic Workshop'),
    ],
)
def test_calendar_status_is_truthful_in_chat(monkeypatch,status,success,summary,expected):
    monkeypatch.setattr(brain_server.SessionRouter,'evaluate_gate',staticmethod(lambda *a,**k: GateResult(handled=False)))

    async def invoke(governor,command,session_id,**kwargs):
        assert command=='calendar update'
        widget={'type':'calendar','status':status,'connected':success,'summary':summary,'events':[]}
        return None,SimpleNamespace(success=success,message=summary,data={'widget':widget})

    monkeypatch.setattr(brain_server,'invoke_governed_text_command',invoke)
    ws=_ScriptedWebSocket(['calendar update'])
    asyncio.run(brain_server.websocket_endpoint(ws))
    messages=_chat_messages(ws)
    assert any(expected in message for message in messages)
    if not success:
        assert not any('Nothing on your calendar' in message for message in messages)
    assert any(frame.get('type')=='chat_done' for frame in ws.sent_messages)
