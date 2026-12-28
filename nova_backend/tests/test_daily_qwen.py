import pytest
from src.llm import daily_qwen as q


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(q, "enabled", True)
    monkeypatch.setattr(q, "_halt", False)
    monkeypatch.setattr(q, "_sample", lambda: (2048, 70, 3072, 3072))


@pytest.mark.parametrize("sample", [
    (2047, 70, 4096, 4096), (2048, 70, 3071, 4096),
    (2048, 70, 4096, 3071), (None, 70, 4096, 4096),
    (2048, 70, None, 4096), (2048, float("nan"), 4096, 4096),
])
def test_fail_closed(monkeypatch, sample):
    monkeypatch.setattr(q, "_sample", lambda: sample)
    assert not q.safe(admission=True)


def test_options_and_route():
    assert q.OPTIONS["num_ctx"] == 2048
    assert q.OPTIONS["num_predict"] == 128
    assert q.MODEL == "qwen2.5:1.5b"
    assert not q.allowed("analysis", "deepseek_bridge")
    assert q.allowed("general_chat", "general_chat:casual")


def test_duplicate_and_shutdown():
    with q.turn() as guard:
        with pytest.raises(RuntimeError):
            with q.turn():
                pytest.fail()
        guard.claim(q.DIGEST)
        with pytest.raises(RuntimeError):
            guard.claim(q.DIGEST)
        q.shutdown()
        assert guard.cancelled.is_set()


def test_wrong_digest():
    with q.turn() as guard:
        with pytest.raises(RuntimeError):
            guard.claim("0"*64)


@pytest.mark.parametrize("sample", [(511, 80, 500, 4096), (600, 96, 500, 4096)])
def test_emergency(monkeypatch, sample):
    with q.turn() as guard:
        guard.claim(q.DIGEST)
        monkeypatch.setattr(q, "_sample", lambda: sample)
        assert not guard.check_runtime()
        assert guard.cancelled.is_set()

@pytest.mark.parametrize("case", ["ok", "partial", "timeout", "resident", "wrong", "low", "unload"])
def test_gateway(monkeypatch, case):
    from unittest.mock import Mock
    from src.llm import llm_gateway as gateway, local_ollama_bootstrap as bootstrap
    from src.llm.llm_manager import LLMManager

    monkeypatch.setattr(bootstrap, "_attest_ollama_listener", lambda: None)
    net = bootstrap.VerifiedLoopbackOllamaMediator(model=q.MODEL, evidence_sink=Mock())
    monkeypatch.setattr(net, "_ledger", Mock())
    monkeypatch.setattr(LLMManager, "_check_model_version", lambda self: None)
    monkeypatch.setattr("src.llm.llm_manager.build_local_ollama_mediator", lambda *args: net)
    manager = LLMManager(model="other", fallback_model="other", base_url="https://invalid")
    assert (manager.model, manager.base_url, manager.fallback_model) == (q.MODEL, q.URL, "")
    monkeypatch.setattr(gateway, "llm_manager", manager)
    manager._verified_model_digest = "x" if case == "wrong" else q.DIGEST
    monkeypatch.setattr(manager, "_confirmed_model_identity_current", lambda: True)
    calls = []
    session = Mock(trust_env=False, proxies={})
    monkeypatch.setattr(net, "_request_session", lambda: session)

    def status(**kwargs):
        assert kwargs["method"] == "GET" and kwargs["url"] == q.URL + "/api/ps"
        resident = case == "resident" or (case == "unload" and calls)
        response = Mock(status_code=200, content=b"json")
        response.json.return_value = {"models": [{}] if resident else []}
        return response

    def stream(url, **kwargs):
        assert url == q.URL + "/api/chat"
        calls.append(kwargs["json"])
        if case == "timeout":
            raise TimeoutError()
        response = Mock(status_code=200)
        response.iter_lines.return_value = [
            '{"message":{"content":"Hello."},"done":' + ("false" if case == "partial" else "true") + '}'
        ]
        return response

    session.request.side_effect = status
    session.post.side_effect = stream
    if case == "low":
        monkeypatch.setattr(q, "_sample", lambda: (500, 90, 4000, 4000))
    args = dict(mode="casual", safety_profile="general_chat", request_id="general_chat:casual")
    assert gateway.generate_chat("test", **dict(args, safety_profile="analysis")) is None
    assert not session.method_calls
    answer = gateway.generate_chat("test", **args)
    assert len(calls) == (0 if case in {"resident", "wrong", "low"} else 1)
    if calls:
        assert calls[0]["options"] == q.OPTIONS and calls[0]["keep_alive"] == 0
    assert answer == ("Hello." if case == "ok" else None)
    assert q._halt == (case == "unload")
    if case == "unload":
        assert gateway.generate_chat("second", **args) is None
        assert len(calls) == 1


def test_owned_connection_shutdown(monkeypatch):
    from unittest.mock import Mock
    from urllib3.connection import HTTPConnection
    from src.llm.model_network_mediator import ModelNetworkMediator

    sock = Mock()
    monkeypatch.setattr(HTTPConnection, "connect", lambda conn: setattr(conn, "sock", sock))
    with q.turn() as guard:
        guard.claim(q.DIGEST)
        session = guard.session(ModelNetworkMediator._new_session())
        pool = session.get_adapter(q.URL).poolmanager.connection_from_url(q.URL)
        conn = pool.ConnectionCls("127.0.0.1", 11434)
        conn.connect()
        q.shutdown()
        import socket
        sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)


def test_no_external_reasoning(monkeypatch):
    from src.conversation.deepseek_bridge import DeepSeekBridge
    bridge = object.__new__(DeepSeekBridge)
    assert "disabled" in bridge.analyze("test", [], 100)


def test_no_other_volume(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.undo()
    monkeypatch.setattr(q, "_windows_commit", lambda: (1, 2))
    monkeypatch.setenv("NOVA_RUNTIME_DIR", r"\\remote\share")
    disk = Mock()
    monkeypatch.setattr(q.shutil, "disk_usage", disk)
    assert not q.safe(admission=True)
    disk.assert_not_called()

@pytest.mark.parametrize("decision", ["ASK_USER", "ALLOW_ANALYSIS_ONLY"])
def test_daily_preserves_decision(monkeypatch, decision):
    import asyncio
    from unittest.mock import Mock
    from src.skills import general_chat

    skill = general_chat.GeneralChatSkill()
    monkeypatch.setattr(skill.policy, "decide", lambda *args: decision)
    hosted = Mock(side_effect=AssertionError("no escalation"))
    local = Mock(side_effect=AssertionError("no silent substitution"))
    monkeypatch.setattr(skill.deepseek, "analyze", hosted)
    monkeypatch.setattr(general_chat, "generate_chat", local)
    result = asyncio.run(skill.handle("Compare trains and buses.", context=[], session_state={}))
    assert not hosted.called and not local.called
    if decision == "ASK_USER":
        assert result.data["escalation"]["ask_user"] is True
    else:
        assert "disabled" in result.message and not result.success


@pytest.mark.parametrize("phase", ["headers", "chunks", "pressure", "deadline", "incomplete", "ok"])
def test_real_local_transport(monkeypatch, tmp_path, phase):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from unittest.mock import Mock
    from src.llm import llm_gateway as gateway, llm_manager as lm
    from src.llm import local_ollama_bootstrap as bootstrap

    calls, displayed, answers = [], [], []
    paused, release = threading.Event(), threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def send_data(self, data):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode() + b"\n")

        def do_GET(self):
            assert self.path == "/api/ps"
            self.send_data({"models": []})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/show":
                self.send_data({"digest": q.DIGEST})
                return
            assert self.path == "/api/chat"
            calls.append(data)
            if phase != "headers":
                self.send_data({"message": {"content": "Hello."}, "done": phase == "ok"})
                self.wfile.write(b" " * 600 + b"\n")
                self.wfile.flush()
            if phase in {"headers", "chunks", "pressure", "deadline"}:
                paused.set()
                release.wait(8)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(bootstrap, "_PORT", server.server_port)
        monkeypatch.setattr(q, "URL", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setattr(bootstrap, "_attest_ollama_listener", lambda: None)
        net = bootstrap.VerifiedLoopbackOllamaMediator(model=q.MODEL, evidence_sink=Mock())
        monkeypatch.setattr(net, "_ledger", Mock())
        monkeypatch.setattr(lm, "build_local_ollama_mediator", lambda *args: net)
        monkeypatch.setattr(lm, "MODEL_HASH_FILE", tmp_path / "lock")
        monkeypatch.setattr(lm.LLMManager, "_check_model_version", lambda self: None)
        manager = lm.LLMManager()
        monkeypatch.setattr(gateway, "llm_manager", manager)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            assert manager.default_options == q.OPTIONS
            fingerprint = lm.compute_model_hash(q.DIGEST, manager.system_prompt,
                lm.WRAPPER_PATH.read_text(encoding="utf8"), q.OPTIONS)
            lm.MODEL_HASH_FILE.write_text(fingerprint)
            assert manager._confirmed_model_identity_current()
            manager.default_options["num_ctx"] = 32768
            assert not manager._confirmed_model_identity_current()
            assert manager.inference_blocked
            manager = lm.LLMManager()
            monkeypatch.setattr(gateway, "llm_manager", manager)
            assert manager._confirmed_model_identity_current()

            def chat():
                answers.append(gateway.generate_chat("test", mode="casual",
                    safety_profile="general_chat", request_id="general_chat:casual",
                    on_chunk=displayed.append, timeout=5))

            worker = threading.Thread(target=chat)
            worker.start()
            if phase in {"headers", "chunks", "pressure", "deadline"}:
                assert paused.wait(4)
                assert q._active.sock is not None and q._active.claimed
                if phase == "pressure":
                    monkeypatch.setattr(q, "_sample", lambda: (511, 96, 4000, 4000))
                elif phase == "deadline":
                    q._active.deadline = 0
                else:
                    q.shutdown()
            worker.join(3)
            assert not worker.is_alive()
            assert len(calls) == 1 and calls[0]["keep_alive"] == 0
            assert calls[0]["options"] == q.OPTIONS and calls[0]["model"] == q.MODEL
            assert displayed == (["Hello."] if phase == "ok" else [])
            assert answers == (["Hello."] if phase == "ok" else [None])
        finally:
            release.set()
            server.shutdown()
