from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import Callable, Generator

from src.llm import daily_qwen as daily
from src.llm.llm_manager import llm_manager

logger = logging.getLogger(__name__)


def is_model_update_pending() -> bool:
    """Return whether inference is blocked pending explicit model confirmation."""
    return not daily.dashboard_only and bool(getattr(llm_manager, "inference_blocked", False))


def confirm_model_update() -> bool:
    """Confirm a pending model update and return True when unblocked."""
    was_blocked = bool(getattr(llm_manager, "inference_blocked", False))
    llm_manager.confirm_model_update()
    return was_blocked and not bool(getattr(llm_manager, "inference_blocked", False))


def model_status_snapshot() -> dict:
    """Return current model status for diagnostics (active/fallback/blocked)."""
    return llm_manager.status_snapshot()


def generate_chat(
    prompt: str,
    *,
    mode: str,
    safety_profile: str,
    request_id: str,
    session_id: str | None = None,
    system_prompt: str | None = None,
    max_tokens: int = 400,
    temperature: float = 0.3,
    timeout: float | None = None,
    on_chunk: Callable[[str], None] | None = None,
    messages: list[dict[str, str]] | None = None,
) -> str | None:
    """Centralized non-authorizing local model gateway (text in, text out).

    If *on_chunk* is provided, streams tokens through the callback
    for early UX delivery while still returning the complete text.
    """
    if daily.dashboard_only:
        return None
    if daily.enabled and not daily.allowed(safety_profile, request_id):
        return None

    try:
        with daily.turn() if daily.enabled else nullcontext() as guard:
            return _chat_once(guard, prompt, system_prompt, temperature, max_tokens,
                              timeout, request_id, session_id, on_chunk, messages)
    except Exception as error:
        logger.error("LLM gateway refusal: %s", type(error).__name__)
        return None


def _empty():
    result = llm_manager._network.request_json(
        method="GET", url=daily.URL + "/api/ps", timeout=2, request_id="daily-residency"
    )
    return result.status_code == 200 and result.data.get("models") == []


def _chat_once(guard, prompt, system_prompt, temperature, max_tokens, timeout,
               request_id, session_id, on_chunk, messages):
    try:
        if guard and not _empty():
            return None
        response_text = llm_manager.generate(
            prompt,
            system_prompt=system_prompt or "",
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            request_id=request_id,
            session_id=session_id,
            on_chunk=(lambda _: None) if guard else on_chunk,
            messages=messages,
        )
    except Exception as error:
        logger.error("LLM gateway call failed: %s", error)
        return None

    finally:
        if guard and guard.claimed:
            try:
                import time
                for _ in range(8):
                    if _empty():
                        break
                    time.sleep(0.25)
                else:
                    raise RuntimeError("Model still resident")
            except Exception:
                logger.error("HOLD: could not verify local model unload. Daily chat stopped.")
                daily.shutdown()
    if guard:
        if not guard.claimed or not guard.check_runtime(final=True):
            return None
        if response_text and on_chunk:
            on_chunk(response_text)
    return (response_text or "").strip() or None


def generate_chat_stream(
    prompt: str,
    *,
    mode: str,
    safety_profile: str,
    request_id: str,
    session_id: str | None = None,
    system_prompt: str | None = None,
    max_tokens: int = 400,
    temperature: float = 0.3,
    timeout: float | None = None,
) -> Generator[str, None, None]:
    """Streaming variant of generate_chat for advisory LLM fallback.

    Yields text chunks as they arrive from Ollama. Non-authorizing:
    same gateway boundary as generate_chat.
    """
    if daily.enabled:
        return

    try:
        yield from llm_manager.generate_stream(
            prompt,
            system_prompt=system_prompt or "",
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            request_id=request_id,
            session_id=session_id,
        )
    except Exception as error:
        logger.error("LLM gateway stream call failed: %s", error)
        return
