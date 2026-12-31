def test_no_probe_or_mutation(monkeypatch):
    from src.executors.os_diagnostics_executor import OSDiagnosticsExecutor
    from src.llm import daily_qwen, llm_gateway, llm_manager

    monkeypatch.setattr(daily_qwen, "dashboard_only", True)
    monkeypatch.setattr(daily_qwen, "enabled", True)
    calls = []
    monkeypatch.setattr(llm_manager.LLMManager, "_compute_current_hash", lambda self: calls.append("digest"))
    manager = llm_manager.LLMManager()
    monkeypatch.setattr(llm_gateway, "llm_manager", manager)
    monkeypatch.setattr(manager._network, "request_json", lambda **kw: calls.append("network"))
    assert manager.inference_blocked and not manager.fallback_model
    assert not manager.health_check() and not manager.try_recover_primary()
    assert not llm_gateway.confirm_model_update()
    assert not llm_gateway.is_model_update_pending()
    assert llm_gateway.generate_chat("test", mode="chat", safety_profile="general_chat", request_id="test") is None
    status = OSDiagnosticsExecutor._model_status_details_uncached()
    assert status[0] == "unavailable" and not status[-1]
    assert not calls


def test_dashboard_does_not_attest_or_probe(monkeypatch):
    from src.llm import daily_qwen
    from src.llm import local_ollama_bootstrap as bootstrap

    monkeypatch.setattr(daily_qwen, "dashboard_only", True)
    calls = []
    monkeypatch.setattr(bootstrap, "_attest_ollama_listener", lambda: calls.append("listener"))
    bootstrap.build_local_ollama_mediator(daily_qwen.URL, daily_qwen.MODEL)
    assert not bootstrap.verified_local_ollama_status(
        base_url=daily_qwen.URL, model=daily_qwen.MODEL, request_id="offline", session_id="fixture"
    )
    assert not calls


def test_governed_dashboard_status(monkeypatch):
    from unittest.mock import Mock

    from src.actions.action_result import ActionResult
    from src.executors.os_diagnostics_executor import OSDiagnosticsExecutor
    from src.governor.governor import Governor
    from src.governor.governor_mediator import GovernorMediator
    from src.llm import daily_qwen, llm_gateway, llm_manager

    monkeypatch.setattr(daily_qwen, "dashboard_only", True)
    monkeypatch.setattr(daily_qwen, "enabled", True)
    manager = llm_manager.LLMManager()
    monkeypatch.setattr(llm_gateway, "llm_manager", manager)
    monkeypatch.setattr(llm_manager, "llm_manager", manager)
    network = Mock(side_effect=AssertionError("model network"))
    monkeypatch.setattr(manager._network, "request_json", network)
    assert manager.generate("test") is None
    assert list(manager.generate_stream("test")) == []
    assert list(llm_gateway.generate_chat_stream(
        "test", mode="chat", safety_profile="general_chat", request_id="offline"
    )) == []
    monkeypatch.delenv("NOVA_RUNTIME_PROFILE", raising=False)
    gov = Governor()
    gov._ledger = Mock()
    inv = GovernorMediator.parse_governed_invocation("what is the system status")
    assert inv.capability_id == 32
    execute = Mock(return_value=ActionResult(True, "synthetic status"))
    monkeypatch.setattr(OSDiagnosticsExecutor, "execute", execute)
    monkeypatch.setattr(gov.registry, "is_enabled", lambda cid: False)
    assert not gov.handle_governed_invocation(32, inv.params, session_id="fixture").success
    execute.assert_not_called()
    monkeypatch.setattr(gov.registry, "is_enabled", lambda cid: cid == 32)
    result = gov.handle_governed_invocation(32, inv.params, session_id="fixture")
    assert result.success, result.message
    execute.assert_called_once()
    network.assert_not_called()
    from src.identity.nova_self_awareness import _status_block
    status = _status_block()
    assert "model version mismatch" not in status
    assert "Model chat is off" in status
    availability, note, hint, ready = OSDiagnosticsExecutor._model_status_details_uncached()
    assert availability == "unavailable" and not ready
    assert "Model chat is off" in note and "Model chat is off" in hint
    assert llm_gateway.model_status_snapshot()["active_model"] is None


async def test_dashboard_status_and_unavailable_chat(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    from src.api.settings_api import build_settings_router
    from src.executors.os_diagnostics_executor import OSDiagnosticsExecutor
    from src.llm import daily_qwen, llm_gateway, llm_manager
    from src.skills.general_chat import GeneralChatSkill

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from dashboard_lifecycle import readiness

    monkeypatch.setattr(daily_qwen, "dashboard_only", True)
    monkeypatch.setattr(daily_qwen, "enabled", True)
    monkeypatch.setattr(daily_qwen, "_halt", False)
    manager = llm_manager.LLMManager()
    monkeypatch.setattr(llm_gateway, "llm_manager", manager)
    monkeypatch.setattr(llm_manager, "llm_manager", manager)
    network = Mock(side_effect=AssertionError("unexpected model request"))
    monkeypatch.setattr(manager._network, "request_json", network)
    router = build_settings_router(SimpleNamespace(OSDiagnosticsExecutor=OSDiagnosticsExecutor))
    route = next(r for r in router.routes if r.path == "/api/settings/model/status")
    status = await route.endpoint()
    assert "Dashboard unverified" in readiness(status, False, True)
    assert "Dashboard unverified" in readiness(status, True, False)
    assert "Dashboard ready" in readiness(status, True, True)

    skill = GeneralChatSkill()
    monkeypatch.setattr(skill, "_build_memory_context", lambda query: "")
    chunks = []
    result = await skill.handle("Invent a fictional couplet about a cobalt prism.",
                                on_chunk=chunks.append)
    assert not result.success
    assert "local AI model, which is currently unavailable" in result.message
    assert not chunks and not (result.data or {}).get("conversation_context")
    network.assert_not_called()
