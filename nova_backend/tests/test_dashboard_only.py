def test_no_probe_or_mutation(monkeypatch):
    from src.llm import daily_qwen, llm_gateway, llm_manager
    from src.executors.os_diagnostics_executor import OSDiagnosticsExecutor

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
    from src.llm import daily_qwen, local_ollama_bootstrap as bootstrap

    monkeypatch.setattr(daily_qwen, "dashboard_only", True)
    calls = []
    monkeypatch.setattr(bootstrap, "_attest_ollama_listener", lambda: calls.append("listener"))
    bootstrap.build_local_ollama_mediator(daily_qwen.URL, daily_qwen.MODEL)
    assert not bootstrap.verified_local_ollama_status(
        base_url=daily_qwen.URL, model=daily_qwen.MODEL, request_id="offline", session_id="fixture"
    )
    assert not calls
