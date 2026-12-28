"""Exercise the dashboard handler and real governed store across interpreter restarts."""

import asyncio
import json
import os
import site
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.mark.parametrize("case", ["confirmed", "abandoned", "session"])
def test_governed_memory_restart(tmp_path, case):
    # Pass no inherited Nova settings, secrets or personal profile locations.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH") if k in os.environ}
    # Some Windows installations keep the test dependencies in the user site.
    if site.ENABLE_USER_SITE and site.getusersitepackages() in sys.path:
        env["PYTHONPATH"] = site.getusersitepackages()
    env.update(
        NOVA_RUNTIME_DIR=str(tmp_path),
        NOVA_RUNTIME_PROFILE="trial",
        NOVA_DAILY_QWEN="1",
        OLLAMA_URL="http://127.0.0.1:1",
        PYTHONUTF8="1",
    )
    for phase in ("save", "recall"):
        subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), case, phase],
            cwd=tmp_path, env=env, check=True, timeout=45,
        )


def _exercise(case, phase):
    root = Path.cwd()
    assert root == Path(os.environ["NOVA_RUNTIME_DIR"])
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        os.environ[name] = str(root)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    # Windows creates a private wakeup socket pair when the loop is constructed.
    loop = asyncio.new_event_loop()
    blocked = []

    def deny(event, args):
        if event == "socket.bind":
            # urllib3 probes IPv6 support at import. Deny the bind as unavailable.
            raise OSError("offline test")
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen"}:
            blocked.append(event)
            raise AssertionError(event)

    sys.addaudithook(deny)
    from src.settings.runtime_settings_store import runtime_settings_store as settings

    from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket

    state = root / "data/nova_state"
    for key in json.loads((state / "settings/runtime_settings.json").read_bytes())["permissions"]:
        if settings.is_permission_enabled(key):
            settings.set_permission(key, False, source="synthetic")
    with patch("src.llm.local_ollama_bootstrap._attest_ollama_listener", side_effect=RuntimeError("offline")):
        from src import brain_server

    messages = ["What did I tell you about my fictional pottery class?"]
    if phase == "save":
        messages = ["remember this: My fictional pottery class is Monday."]
        if case == "session":
            messages.append("Correction: My fictional pottery class is Friday.")
        else:
            messages.append("actually change my fictional pottery class to Friday")
            if case == "confirmed":
                messages.append("yes")

    ws = _ScriptedWebSocket([
        dict(text=text, channel="text", turn_id=f"ui-turn-1234567890123-{i}", invocation_source="ui")
        for i, text in enumerate(messages, 1)
    ])

    async def run():
        await brain_server.websocket_endpoint(ws)
        pending = asyncio.all_tasks() - {asyncio.current_task()}
        if pending:
            done, remaining = await asyncio.wait(pending, timeout=10)
            assert not remaining
            for task in done:
                if not task.cancelled():
                    task.result()
        await loop.shutdown_default_executor()

    with patch("src.skills.general_chat.generate_chat", side_effect=AssertionError("model")) as model:
        try:
            loop.run_until_complete(run())
        finally:
            loop.close()
        model.assert_not_called()

    assert not blocked, blocked[:3]
    ledger = (root / "data/ledger.jsonl").read_bytes().splitlines()
    assert ledger and not any(json.loads(line)["event_type"].startswith("MODEL_NETWORK_CALL") for line in ledger)
    usage = json.loads((state / "usage/provider_usage.json").read_bytes())
    assert usage["recent_events"] == [] and usage["daily"]["event_count"] == 0
    assert usage["daily"]["estimated_cost_usd"] == 0

    answers = _chat_messages(ws)[1:]  # omit greeting
    assert len(answers) == len(messages)
    expected, stale = ("Friday", "Monday") if case == "confirmed" else ("Monday", "Friday")
    items = json.loads((state / "memory/items.json").read_bytes())["items"]
    assert len(items) == (2 if case == "confirmed" else 1)
    active = [item for item in items if not item["lock"].get("superseded_by")]
    assert len(active) == 1 and expected in active[0]["body"] and stale not in active[0]["body"]
    if case == "confirmed":
        previous = next(item for item in items if item["id"] != active[0]["id"])
        assert previous["lock"]["superseded_by"] == active[0]["id"]
    if phase == "save":
        assert "Saved" in answers[0] and "Monday" in answers[0]
        if case == "session":
            assert "Correction noted" in answers[1]
        else:
            assert "Update memory" in answers[1] and "Friday" in answers[1]
            if case == "confirmed":
                assert "Updated memory" in answers[2]
    else:
        assert active[0]["id"] in answers[0]
        assert expected in answers[0] and stale not in answers[0]


if __name__ == "__main__":
    _exercise(*sys.argv[1:])
