import asyncio
import json
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import WebSocket
from src import brain_server
from src.ledger import writer
from src.websocket.session_handler import _ACTIVE_WS_SESSIONS
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedError


@pytest.fixture
def session_ledger(monkeypatch, tmp_path):
    ledger = writer.LedgerWriter(tmp_path / "ledger.jsonl")
    ledger.path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(brain_server.RUNTIME_GOVERNOR, "_ledger", ledger)
    return ledger


def _initialization_events(ledger):
    return [
        row for line in ledger.path.read_text(encoding="utf-8").splitlines()
        if (row := json.loads(line)).get("event_type") == "WORKING_CONTEXT_CREATED"
    ]


def test_silent_widget_frames_do_not_record_user_turns(session_ledger, monkeypatch):
    from starlette.testclient import TestClient

    monkeypatch.setattr("src.llm.llm_manager.llm_manager.inference_blocked", True)
    monkeypatch.setattr("src.llm.llm_manager.llm_manager.health_check", lambda: False)
    with TestClient(brain_server.app).websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "chat"
        assert ws.receive_json()["type"] == "chat_done"
        for text in ("operational context", "workspace home"):
            ws.send_json({"text": text, "silent_widget_refresh": True, "channel": "text", "invocation_source": "ui"})
        ws.send_json({"text": "2 + 2", "turn_id": "manual"})
        result = []
        for _ in range(30):
            frame = ws.receive_json()
            if frame.get("turn_id") == "manual":
                result.append(frame)
                if frame["type"] == "chat_done":
                    break
        assert [item["type"] for item in result] == ["chat", "chat_done"]
        assert result[0]["message"] == "4."
    records = [json.loads(line) for line in session_ledger.path.read_text().splitlines()]
    assert [row.get("source") for row in records if row.get("source") == "user_turn"] == ["user_turn"]


def test_immediate_disconnect_after_accept_finishes_without_portal_cancellation(session_ledger):
    """Exercise the real route. Queue the disconnect in the same tick as accept."""
    start_records = list(_ACTIVE_WS_SESSIONS)

    async def exercise():
        incoming = asyncio.Queue()
        incoming.put_nowait({"type": "websocket.connect"})
        sent = []

        async def send(frame):
            sent.append(frame["type"])
            if frame["type"] == "websocket.accept":
                incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})

        scope = {
            "type": "websocket", "path": "/ws", "scheme": "ws", "query_string": b"",
            "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 80),
            "headers": [(b"host", b"localhost"), (b"origin", b"http://localhost")],
        }
        await asyncio.wait_for(brain_server.app(scope, incoming.get, send), timeout=5)
        assert sent == ["websocket.accept"]
        assert incoming.empty()

    # Join any in-flight startup audit before inspecting the ledger or ending the fixture.
    asyncio.run(exercise())
    assert _ACTIVE_WS_SESSIONS == start_records
    assert len(_initialization_events(session_ledger)) <= 1


@pytest.mark.asyncio
async def test_handshake_completes_while_cold_initialization_waits(monkeypatch, session_ledger):
    release = threading.Event()
    cold_entered = threading.Event()
    cache_hits = []
    original = writer._validate_existing_ledger

    def validate(path):
        hit = writer._VALIDATED_FILE_SIGNATURES.get(writer._path_key(path)) == writer._file_signature(path)
        cache_hits.append(hit)
        if not hit:
            cold_entered.set()
            assert release.wait(5)
        original(path)

    monkeypatch.setattr(writer, "_validate_existing_ledger", validate)
    monkeypatch.setenv("NOVA_MAX_DASHBOARD_WS_SESSIONS", "2")

    async def app(scope, receive, send):
        await brain_server.websocket_endpoint(WebSocket(scope, receive, send))

    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        running = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async def wait_started():
                while not server.started:
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_started(), 3)
            uri = f"ws://127.0.0.1:{port}/ws"
            start = time.monotonic()
            async with connect(uri, origin=f"http://127.0.0.1:{port}", open_timeout=2, proxy=None) as client:
                handshake = time.monotonic() - start
                assert await asyncio.to_thread(cold_entered.wait, 2)
                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(client.recv(), 0.1)
                assert not _initialization_events(session_ledger)
                await client.send("{")
                release.set()
                greeting = json.loads(await asyncio.wait_for(client.recv(), 2))
                assert greeting["type"] == "chat" and greeting["message"].strip()
                assert greeting.get("turn_id") is None
                assert len(_initialization_events(session_ledger)) == 1
                done = json.loads(await asyncio.wait_for(client.recv(), 2))
                assert done["type"] == "chat_done" and done.get("turn_id") is None
                print(f"loopback handshake={handshake:.6f}s, application ready={time.monotonic() - start:.3f}s")
                error = json.loads(await asyncio.wait_for(client.recv(), 2))
                assert error["code"] == "invalid_json"
            async with connect(uri, origin=f"http://127.0.0.1:{port}", proxy=None) as client:
                assert json.loads(await asyncio.wait_for(client.recv(), 2))["type"] == "chat"
            assert cache_hits == [False, True]
            events = _initialization_events(session_ledger)
            assert len(events) == len({row["session_id"] for row in events}) == 2
            session_ledger.path.write_text("malformed\n", encoding="utf-8")
            async with connect(uri, origin=f"http://127.0.0.1:{port}", proxy=None) as client:
                with pytest.raises(ConnectionClosedError) as closed:
                    await asyncio.wait_for(client.recv(), 2)
                assert closed.value.rcvd.code == 1011
            assert session_ledger.path.read_text(encoding="utf-8") == "malformed\n"
        finally:
            release.set()
            server.should_exit = True
            await running
    assert not _ACTIVE_WS_SESSIONS


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_abandoned_initialization_never_registers_or_appends_twice(monkeypatch, session_ledger, cancel):
    incoming = asyncio.Queue()
    await incoming.put({"type": "websocket.connect"})
    outgoing = []
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    append = session_ledger.log_event
    start_records = list(_ACTIVE_WS_SESSIONS)

    async def send(frame):
        outgoing.append(frame)

    def slow_append(event, metadata):
        entered.set()
        try:
            assert release.wait(5)
            append(event, metadata)
        finally:
            finished.set()

    monkeypatch.setattr(session_ledger, "log_event", slow_append)
    ws = WebSocket(
        {"type": "websocket", "client": ("127.0.0.1", 50000), "headers": [(b"host", b"localhost"), (b"origin", b"http://localhost")]},
        incoming.get,
        send,
    )
    task = asyncio.create_task(brain_server.websocket_endpoint(ws))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        else:
            await incoming.put({"type": "websocket.receive", "text": '{"type":"chat","text":"calendar"}'})
            await incoming.put({"type": "websocket.disconnect", "code": 1001})
            await asyncio.wait_for(task, 2)
        assert _ACTIVE_WS_SESSIONS == start_records
        assert [frame["type"] for frame in outgoing] == ["websocket.accept"]
    finally:
        release.set()
        assert await asyncio.to_thread(finished.wait, 2)
    assert _ACTIVE_WS_SESSIONS == start_records
    assert len(_initialization_events(session_ledger)) == 1

@pytest.mark.asyncio
async def test_disconnect_during_startup_handoff_discards_buffered_input(monkeypatch, session_ledger):
    incoming = asyncio.Queue()
    await incoming.put({"type": "websocket.connect"})
    await incoming.put({"type": "websocket.receive", "text": "{"})
    waiting_for_disconnect = asyncio.Event()
    disconnect_received = asyncio.Event()
    release = threading.Event()
    outgoing = []
    append = session_ledger.log_event
    send_chat_done = brain_server.send_chat_done

    async def receive():
        if incoming.empty():
            waiting_for_disconnect.set()
        frame = await incoming.get()
        if frame["type"] == "websocket.disconnect":
            disconnect_received.set()
        return frame

    async def send(frame):
        outgoing.append(frame)

    def slow_append(event, metadata):
        assert release.wait(5)
        append(event, metadata)

    async def finish_greeting(ws):
        await send_chat_done(ws)
        await incoming.put({"type": "websocket.disconnect", "code": 1001})
        await asyncio.wait_for(disconnect_received.wait(), 2)

    monkeypatch.setattr(session_ledger, "log_event", slow_append)
    monkeypatch.setattr(brain_server, "send_chat_done", finish_greeting)
    ws = WebSocket(
        {
            "type": "websocket",
            "client": ("127.0.0.1", 50000),
            "headers": [(b"host", b"localhost"), (b"origin", b"http://localhost")],
        },
        receive,
        send,
    )
    session = asyncio.create_task(brain_server.websocket_endpoint(ws))
    try:
        await asyncio.wait_for(waiting_for_disconnect.wait(), 2)
        release.set()
        await asyncio.wait_for(session, 2)
    finally:
        release.set()
        session.cancel()
        await asyncio.gather(session, return_exceptions=True)

    messages = [json.loads(frame["text"]) for frame in outgoing if frame["type"] == "websocket.send"]
    assert [message["type"] for message in messages] == ["chat", "chat_done"]
    assert len(_initialization_events(session_ledger)) == 1
    assert not _ACTIVE_WS_SESSIONS
