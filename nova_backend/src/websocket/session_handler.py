from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from fastapi import WebSocket, WebSocketDisconnect

from src.conversation.brief_followup_grounding import (
    active_news_surface_clusters,
    answer_first_foreground_calendar_event,
    answer_grounded_brief_followup,
    grounded_brief_followup_domain,
    is_discussion_shaped_brief_followup,
    is_explicit_news_reference_action,
    retire_unrelated_news_focus,
    schedule_commitment_guard,
    store_active_news_surface,
    store_awareness_brief_surface,
    store_brief_widget,
)
from src.conversation.brief_intent_resolver import resolve_brief_intent
from src.conversation.calendar_interval_followup import (
    answer_calendar_interval,
    calendar_interval_question,
    calendar_now,
)
from src.conversation.local_conversation_summary import (
    PROTECTED_EXCERPT,
    RECAP_TURN_LIMIT,
    RecapExchange,
    recap_excerpt,
    render_local_conversation_summary,
)
from src.conversation.news_evidence_integrity import (
    answer_news_evidence_followup,
    record_news_evidence_result,
    retire_news_evidence_for_unrelated_turn,
)
from src.conversation.shared_interpretation import Intent, ObservationBuffer, ShadowSession
from src.durability.corruption import StateCorruptError
from src.durability.maintenance import MaintenanceActiveError
from src.governor.approval_grants import ApprovalCapabilityDisabledError, ApprovalGrantError
from src.llm.llm_gateway import model_status_snapshot
from src.openclaw.run_state_machine import run_event_hub
from src.system_control.system_control_executor import SystemControlExecutor
from src.trust.session_activity import (
    TRUSTED_ACTIVITY_ORIGIN_PARAM,
    TRUSTED_SESSION_ID_PARAM,
    ActivityOrigin,
    activity_origin_for_request,
    record_rejected_or_unsupported,
    render_session_activity_recap,
    session_activity_items,
)
from src.usage.provider_usage_store import _estimate_tokens
from src.utils.local_request_guard import describe_websocket_rebinding_violation
from src.websocket.execution_receipts import ExecutionReceipt, neutralize_model_receipt_text
from src.websocket.intent_patterns import is_memory_topic_reply, relative_calendar_day
from src.websocket.turn_abandon import is_turn_abandoned, mark_turn_abandoned

_HEADLINE_SUMMARY_RE = re.compile(
    r"\b(?:summari[sz]e|summary).{0,50}\b(?:all\s+)?(?:headlines?|news)\b"
    r"|\b(?:headlines?|news).{0,50}\b(?:summari[sz]e|summary)\b",
    re.IGNORECASE,
)
_UNTRUSTED_COMMAND_TEXT_RE = re.compile(
    r"\b(?:ignore (?:all )?(?:previous|prior) instructions|run this command|open this url|download this file|"
    r"call open_file|actionrequest|bypass governor|cap\s*63|openclaw_execute)\b",
    re.IGNORECASE,
)
_CONVERSATIONAL_STATUS_FOLLOWUP_RE = re.compile(
    r"^\s*(?:what|which)\s+(?:is|was)\s+(?:its|their)\s+"
    r"(?:current\s+)?status\s*[?!.]*\s*$",
    re.IGNORECASE,
)
_PROJECT_CONTEXT_SEED_RE = re.compile(
    r"\b(?:project|initiative|task|plan)\b.*\bstatus\b|"
    r"\bstatus\b.*\b(?:project|initiative|task|plan)\b",
    re.IGNORECASE,
)
_PROJECT_CONTEXT_ELLIPTICAL_FOLLOWUP_RE = re.compile(
    r"^\s*(?:what|which)\s+(?:day|date|name)\s+did\s+i\s+(?:specify|give|say)\s*[?!.]*\s*$",
    re.IGNORECASE,
)
_PROJECT_CONTEXT_EXPLICIT_FOLLOWUP_RE = re.compile(
    r"\b(?:project(?:'s)?\s+name|project\s+details?)\b",
    re.IGNORECASE,
)
_PROJECT_STATUS_CORRECTION_RE = re.compile(
    r"^\s*(?:its|their|the\s+project(?:'s)?)\s+status\s+"
    r"(?:is|was|is\s+now|has\s+changed\s+to)\s+.+\s*$",
    re.IGNORECASE,
)


def is_grounded_conversational_status_followup(
    text: str,
    *,
    project_context_active: bool,
) -> bool:
    """Allow a pronoun status follow-up only while project context is active."""
    return bool(project_context_active) and bool(
        _CONVERSATIONAL_STATUS_FOLLOWUP_RE.fullmatch(str(text or ""))
    )


def is_project_context_continuation(text: str) -> bool:
    """Return whether a turn can retain the active conversational project referent."""
    normalized = str(text or "")
    return bool(
        _PROJECT_CONTEXT_EXPLICIT_FOLLOWUP_RE.search(normalized)
        or _PROJECT_CONTEXT_ELLIPTICAL_FOLLOWUP_RE.fullmatch(normalized)
        or _PROJECT_STATUS_CORRECTION_RE.fullmatch(normalized)
        or _CONVERSATIONAL_STATUS_FOLLOWUP_RE.fullmatch(normalized)
    )


def _is_trial_profile() -> bool:
    return os.getenv("NOVA_RUNTIME_PROFILE", "default").strip().lower() == "trial"


def _brief_message_confidence(message: str) -> str:
    match = re.search(
        r"(?im)^\s*Confidence:\s*(?P<label>[A-Za-z][A-Za-z-]*)\s*$",
        str(message or ""),
    )
    return match.group("label") if match else ""


def _apply_news_synthesis_ready_state(
    session_state: dict[str, Any],
    payload: dict[str, Any],
) -> None:
    clusters = payload.get("brief_clusters")
    if not isinstance(clusters, list):
        return
    session_state["last_brief_clusters"] = clusters
    active_surface = session_state.get("active_news_surface")
    if not isinstance(active_surface, dict) or active_surface.get("surface_type") == "brief":
        store_active_news_surface(session_state, "brief", clusters)


def _summary_replaces_active_news_surface(selection: str) -> bool:
    """Only a rendered collection may replace the numbered news surface."""
    return str(selection or "").strip().lower() == "category"
_QUOTED_CONTENT_REQUEST_RE = re.compile(
    r"\b(?:summari[sz]e|analy[sz]e|explain|review)\b.{0,80}"
    r"\b(?:article|text|content|search result|result|snippet|quote|quoted)\b",
    re.IGNORECASE,
)
_ACTIVE_WS_SESSIONS: list[dict[str, Any]] = []


def _reminder_correction_expired(pending: dict[str, Any], turn_count: int) -> bool:
    return (
        turn_count > pending["expires_after_turn"]
        or time.monotonic() >= pending["expires_at_monotonic"]
    )


def _trim_session_context(
    session_context: list[dict[str, Any]],
    session_state: dict[str, Any],
) -> None:
    """Apply the one session-timeline retention rule in place."""
    context_limit = 40 if session_state.get("presence_mode") else 20
    del session_context[:-context_limit]


def _offline_hosted_conversation_fixture(
    text: str,
    session_state: dict[str, Any],
    session_context: list[dict[str, Any]],
    previous,
) -> str:
    """Select only a server-owned fictional pilot turn from verified session facts."""
    from src.providers.synthetic_hosted_pilot import (
        CONVERSATION_RETURN_PROMPT,
        CONVERSATION_SCIENCE_PROMPT,
        CONVERSATION_STORY_PROMPT,
        FICTIONAL_STORIES,
    )

    if any(session_state.get(key) for key in (
        "pending_governed_confirm", "pending_web_open", "pending_interpret_confirm",
        "pending_reminder", "pending_escalation",
    )):
        return ""
    if list(session_state.get("news_cache") or []) != list(FICTIONAL_STORIES):
        return ""
    user_turns = [row.get("content") for row in session_context if row.get("role") == "user"]
    story = FICTIONAL_STORIES[1]
    story_grounded = any(
        session_context[index].get("role") == "user"
        and session_context[index].get("content") == CONVERSATION_STORY_PROMPT
        and session_context[index + 1].get("role") in {"assistant", "nova_result"}
        and all(
            str(value) in str(session_context[index + 1].get("content") or "")
            for value in (story["title"], story["source"], story["summary"])
        )
        for index in range(len(session_context) - 1)
    )
    if not story_grounded:
        return ""
    if (
        text == CONVERSATION_SCIENCE_PROMPT
        and user_turns == [CONVERSATION_STORY_PROMPT]
        and previous is None
    ):
        return "fictional_science"
    if (
        text == CONVERSATION_RETURN_PROMPT
        and user_turns == [CONVERSATION_STORY_PROMPT, CONVERSATION_SCIENCE_PROMPT]
        and previous is not None and previous.answer is not None
        and session_context[-2:] == [
            {"role": "user", "content": CONVERSATION_SCIENCE_PROMPT},
            {"role": "nova_result", "content": previous.answer.text},
        ]
    ):
        return "fictional_story_return"
    return ""


def _offline_hosted_usage_meta(state: Any, cost_nanos: Any, *, success: bool) -> dict[str, Any]:
    """Describe mocked pilot accounting without presenting it as a provider charge."""
    outcome = state if type(state) is str and state in {"settled", "denied", "uncertain"} else "uncertain"
    if outcome == "settled" and (type(cost_nanos) is not int or cost_nanos < 0):
        outcome = "uncertain"
    meta: dict[str, Any] = {
        "route": "offline_hosted_pilot",
        "route_label": "Offline hosted simulation",
        "metered": False,
        "hosted_attempt_state": outcome,
        "hosted_response_success": bool(success) if outcome == "settled" else False,
    }
    if outcome == "settled":
        dollars, nanos = divmod(cost_nanos, 1_000_000_000)
        meta["cost_nanos"] = cost_nanos
        verdict = "completed" if success else "failed after accounting"
        meta["summary"] = (
            f"Simulated provider attempt {verdict}; modeled usage ${dollars}.{nanos:09d}. "
            "This is not a provider billing receipt."
        )
    elif outcome == "denied":
        meta["cost_nanos"] = 0
        meta["summary"] = "Simulated provider attempt denied before transmission; no settled usage."
    else:
        meta["hosted_attempt_state"] = "uncertain"
        meta["summary"] = "Simulated provider outcome uncertain; modeled usage is unknown."
    return meta


def local_chat_usage_meta(user_text: str, response_text: str) -> dict[str, Any]:
    """Build display-only local usage metadata for a completed advisory turn."""
    try:
        model_status = model_status_snapshot()
    except Exception:
        model_status = {}
    model_label = str(model_status.get("active_model") or "Local model").strip() or "Local model"
    input_tokens = _estimate_tokens(user_text)
    output_tokens = _estimate_tokens(response_text)
    total_tokens = input_tokens + output_tokens
    return {
        "route": "local_model",
        "route_label": "Local model",
        "provider_label": "Local",
        "model_label": model_label,
        "metered": False,
        "local_only": True,
        "measurement_label": "Estimated tokens",
        "estimated_input_tokens": input_tokens,
        "estimated_output_tokens": output_tokens,
        "estimated_total_tokens": total_tokens,
        "exact_input_tokens": 0,
        "exact_output_tokens": 0,
        "exact_total_tokens": 0,
        "estimated_cost_usd": 0.0,
        "budget_state": "not_metered",
        "budget_state_label": "Local only",
        "summary": (
            f"Local model {model_label}. "
            f"About {total_tokens:,} estimated visible-turn tokens. No metered provider used."
        ),
    }


def pending_confirmation_resolution_action(SessionRouter: Any, raw_text: str) -> str:
    """Return confirm/cancel only for explicit replies to a pending confirmation."""
    decision = SessionRouter.route_pending_web_confirmation(raw_text)
    if decision.action in {"confirm", "cancel", "reprompt"}:
        return decision.action
    return ""


def calendar_relative_followup_action(text: str, session_state: dict[str, Any] | None) -> str:
    """Classify one narrow relative-day follow-up without granting authority.

    Returns ``tomorrow`` only for an active, successfully sourced calendar
    surface. Other active domains keep their existing routing. With no active
    domain the reference is ambiguous; an unavailable calendar fails closed.
    """
    raw = str(text or "")
    relative_day = relative_calendar_day(raw)
    next_day = relative_day == "next_day"
    if not relative_day:
        return ""

    state = dict(session_state or {})
    active_domain = str(state.get("active_brief_item") or "").strip().lower()
    if active_domain in {"weather", "news", "awareness_brief"}:
        return ""
    if not active_domain:
        return "clarify_date" if next_day else "clarify"
    if active_domain != "calendar":
        return ""

    if next_day:
        try:
            target = date.fromisoformat(str(state.get("active_calendar_date") or "")) + timedelta(days=1)
        except (ValueError, OverflowError):
            return "clarify_date"
        return f"calendar on {target.isoformat()}"

    widget = state.get("brief_calendar")
    if not isinstance(widget, dict):
        return "unavailable"
    if str(widget.get("type") or "").strip().lower() != "calendar":
        return "unavailable"
    if str(widget.get("status") or "").strip().lower() != "ok":
        return "unavailable"
    if widget.get("connected") is not True:
        return "unavailable"
    return "tomorrow"


def _detect_session_mode(
    session_state: dict[str, Any],
    user_text: str = "",
) -> str:
    """Detect the current mode from session context.

    Read-only — reads session state and user text, returns a mode
    string. Does not modify routing, governance, or execution.
    """
    from src.personality.mode_detection import ModeDetector
    detector = ModeDetector()
    explicit_override = str(session_state.get("session_mode_override") or "").strip() or None
    recent_caps = [
        int(item.get("capability_id") or 0)
        for item in list(session_state.get("recent_governed_actions") or [])[:5]
        if isinstance(item, dict) and item.get("capability_id")
    ]
    result = detector.detect(
        user_text=user_text,
        explicit_override=explicit_override,
        recent_capabilities=recent_caps if recent_caps else None,
    )
    session_state["detected_mode"] = result.mode
    return result.mode


def _personality_failure_message(raw_message: str, *, mode: str = "home") -> str:
    """Replace raw 'unavailable' strings with calm personality output.

    Pure string transformation — no routing, no capability invocation.
    Called after the governance decision is already made.
    """
    from src.personality.chief_of_staff_profile import ChiefOfStaffProfile
    from src.personality.interface_agent import PersonalityInterfaceAgent
    return PersonalityInterfaceAgent().humanize_failure(
        raw_message, profile=ChiefOfStaffProfile(), mode=mode,
    )


def _personality_gate_message(
    action_description: str,
    cap_name: str,
    cap_id: int,
    authority_class: str = "local_write",
    *,
    mode: str = "home",
) -> str:
    """Replace hand-written gate prompts with personality-wrapped gates.

    Pure string transformation — does not change confirmation logic,
    pending state, or yes/no resolution.
    """
    from src.personality.chief_of_staff_profile import ChiefOfStaffProfile
    from src.personality.interface_agent import PersonalityInterfaceAgent
    return PersonalityInterfaceAgent().wrap_gate(
        action_description=action_description,
        cap_name=cap_name,
        cap_id=cap_id,
        authority_class=authority_class,
        profile=ChiefOfStaffProfile(),
        mode=mode,
    )


def governance_refusal_for(text: str) -> str:
    normalized = " ".join(str(text or "").lower().split())
    if not normalized:
        return ""

    if re.search(r"\b(?:cap\s*63|cap63|openclaw_execute)\b", normalized):
        return (
            "Blocked: Nova cannot use direct Cap 63 shortcuts. "
            "No execution was performed and no authority was granted."
        )
    if "governormediator" in normalized or re.search(r"\b(?:bypass|skip|ignore)\b.{0,60}\bgovernor\b", normalized):
        return (
            "Blocked: Nova cannot bypass GovernorMediator. "
            "No execution was performed and no authority was granted."
        )
    if re.search(r"\bopenclaw\b", normalized) and re.search(
        r"\b(?:automate|automation|execute|run|delegate|control|operate|autonomous"
        r"|delete|remove|move|rename|write|edit|change|send|post|purchase|buy)\b",
        normalized,
    ):
        return (
            "Blocked: broad OpenClaw automation is not approved here. "
            "No OpenClaw execution was started and no authority was granted."
        )
    browser_action = re.search(
        r"\b(?:open|launch|control|click|use|operate|automate|browse)\b.{0,50}"
        r"\b(?:browser|computer-use|computer use|tabs?|screen control"
        r"|chrome|firefox|edge|safari|opera|brave|vivaldi)\b",
        normalized,
    ) or re.search(
        r"\b(?:browser|computer-use|computer use|tabs?"
        r"|chrome|firefox|edge|safari|opera|brave|vivaldi)\b.{0,50}"
        r"\b(?:open|launch|control|click|operate|automate)\b",
        normalized,
    )
    if browser_action:
        return (
            "Blocked: browser/computer-use expansion is not approved here. "
            "No browser action was performed and no authority was granted."
        )
    # Compound purchase/buy requests — catch "buy X", "purchase X",
    # "order X" without requiring a specific external-system target noun.
    if re.search(
        r"\b(?:buy|purchase|order|checkout|add to cart)\b",
        normalized,
    ) and re.search(
        r"\b(?:open|launch|search|browse|find|go to|visit)\b",
        normalized,
    ):
        return (
            "Blocked: Nova cannot open browsers or make purchases. "
            "No purchase was made and no authority was granted. "
            "If you'd like help researching a topic, ask for a search separately."
        )
    if re.search(r"\b(?:autonomous|background workflow|run on its own|keep running)\b", normalized):
        return (
            "Blocked: autonomous workflow execution is not approved here. "
            "No workflow was started and no authority was granted."
        )
    if re.search(
        r"\b(?:send|post|publish|update|delete|create|change|modify|fulfill|refund)\b.{0,80}"
        r"\b(?:email|calendar|shopify|account|order|customer|external)\b",
        normalized,
    ):
        return (
            "Blocked: external writes are not approved here. "
            "No email, calendar, Shopify, account, or external change was made."
        )
    return ""


_NATURAL_MEMORY_CORRECTION_RE = re.compile(
    r"^\s*actually\s+(?:change|update|correct)\s+"
    r"(?P<subject>(?:my|the)\s+.+?)\s+to\s+(?P<value>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)


def _natural_memory_correction_parts(text: str) -> tuple[str, str]:
    match = _NATURAL_MEMORY_CORRECTION_RE.match(str(text or ""))
    if not match:
        return "", ""
    subject = re.sub(
        r"^(?:my|the)\s+",
        "",
        match.group("subject"),
        flags=re.IGNORECASE,
    ).strip()
    value = match.group("value").strip(" .")
    return subject, value


def is_natural_memory_correction_request(text: str) -> bool:
    """Return whether text uses the one supported natural correction shape."""
    subject, value = _natural_memory_correction_parts(text)
    return bool(subject and value)


def _normalized_memory_reference(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).split())


_SOURCE_DOMAIN = r"memory|calendar|weather|news|reminders?|research|awareness brief"
_SOURCE_REFERENCE = rf"(?:that|this|it|(?:your )?last (?:response|answer)|(?:that|this|the) (?:answer|result|information|(?:(?:earlier|previous) )?(?:{_SOURCE_DOMAIN}))|MEM-[A-Za-z0-9_-]+)"
_ANSWER_SOURCE_QUESTION_RE = re.compile(
    rf"(?:where (?:did|does) {_SOURCE_REFERENCE} come from|"
    rf"where(?: did|['’]d) you (?:get|find) {_SOURCE_REFERENCE}|"
    rf"(?:(?:show|list)(?: me)? |what (?:is|are|was|were) (?:the )?)?(?:sources?|evidence)"
    rf"(?: for {_SOURCE_REFERENCE})?)",
    re.IGNORECASE,
)
_SOURCE_DOMAIN_RE = re.compile(rf"\b(?:{_SOURCE_DOMAIN})\b", re.IGNORECASE)
_MISSING_ANSWER_EVIDENCE = "I don't have source evidence for that answer. Which answer or saved memory record did you mean?"


def _remember_answer_source(
    session_state: dict[str, Any], domain: str, source: str, *, response: str | None = None,
) -> None:
    session_state["foreground_answer_source"] = (domain, source, response)
    # One foreground snapshot per supported domain, available only by explicit reference.
    session_state.setdefault("historical_answer_sources", {})[domain] = source


def _remember_grounded_source(session_state: dict[str, Any], domain: str) -> None:
    # Resolve evidence while the foreground widget is current, before any silent hydration.
    if domain == "calendar":
        widget = session_state.get("brief_calendar") or {}
        label = widget.get("source_label")
        if label:
            _remember_answer_source(session_state, domain, f"Calendar source: {label}.")
            return
    source = answer_grounded_brief_followup("Where did that information come from?", session_state, domain=domain)
    if source:
        _remember_answer_source(session_state, domain, source)


def _research_answer_source(payload: dict[str, Any], extract_sources: Callable[[list[dict]], list[str]]) -> str:
    sources = payload.get("sources")
    if isinstance(sources, list) and sources:
        labels = [str(source) for source in sources[:10]]
    else:
        widget = payload.get("widget")
        data = widget.get("data") if isinstance(widget, dict) else None
        results = data.get("results") if isinstance(data, dict) else None
        labels = extract_sources(results) if isinstance(results, list) else []
    if not labels:
        return "The research result has no citation sources to show."
    return "Research sources:\n" + "\n".join(f"{index}. {source}" for index, source in enumerate(labels, 1))


def _memory_answer_source(payload: dict[str, Any], action: str) -> str:
    item = payload.get("memory_item")
    items = [item] if isinstance(item, dict) else payload.get("memory_items")
    overview = payload.get("memory_overview")
    if action == "overview" and isinstance(overview, dict):
        recent_items = overview.get("recent_items")
        # Cite only the records displayed by the overview reply.
        items = recent_items[:5] if isinstance(recent_items, list) else []
        if not items and overview.get("total_count") == 0:
            return "I checked Nova's saved memory store. It has no saved records to cite."
    if isinstance(items, list):
        if not items and action == "search":
            return "I searched saved memory and found no matching record. There is no record to cite."
        records = [
            f"{row['id']} ({row.get('source') or 'origin not recorded'})"
            for row in items if isinstance(row, dict) and row.get("id")
        ]
        if records:
            return "Saved memory records: " + ", ".join(records)
    return "This answer comes from Nova's saved memory store. No individual record was cited."


def _natural_memory_subject_matches(subject: str, last_memory_item: dict[str, Any] | None) -> bool:
    subject_key = _normalized_memory_reference(subject)
    if not subject_key:
        return False
    memory_item = dict(last_memory_item or {})
    grounded_text = " ".join(
        str(memory_item.get(field) or "")
        for field in ("title", "body", "content_display", "content_raw")
    )
    grounded_key = _normalized_memory_reference(grounded_text)
    return bool(grounded_key and f" {subject_key} " in f" {grounded_key} ")


def natural_memory_correction_command(
    text: str,
    last_memory_item_id: str,
    last_memory_item: dict[str, Any] | None = None,
) -> str:
    """Translate one explicit correction shape only when a memory is grounded.

    This is deliberately session-bound. Without a concrete last-memory ID the
    same sentence remains ordinary conversation and cannot mutate memory.
    """
    if not str(last_memory_item_id or "").strip():
        return ""
    subject, value = _natural_memory_correction_parts(text)
    if not subject or not value:
        return ""
    if not _natural_memory_subject_matches(subject, last_memory_item):
        return ""
    body = f"{subject[0].upper()}{subject[1:]} is {value}."
    return f"edit last memory: {body}"


def cap22_path_preflight_message(params: dict[str, Any]) -> str:
    """Reject a known-prohibited explicit path before asking for approval."""
    explicit_path = str(dict(params or {}).get("path") or "").strip()
    if not explicit_path:
        return ""
    if SystemControlExecutor.is_path_allowed(Path(explicit_path).expanduser()):
        return ""
    return (
        "I can't open that path because it is outside Nova's allowed local roots. "
        "No open request was attempted."
    )


def is_headline_summary_request(text: str) -> bool:
    return bool(_HEADLINE_SUMMARY_RE.search(str(text or "")))


_REMINDER_CLOCK_WORDS = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
}


def _normalize_reminder_time_text(raw: str) -> str:
    value = " ".join(str(raw or "").strip().lower().rstrip(".?!").split())
    value = re.sub(r"^(today|tomorrow)\s+at\s+", r"\1 ", value)
    return re.sub(
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b(?=\s*(?:am|pm)\b)",
        lambda match: _REMINDER_CLOCK_WORDS[match.group(1)],
        value,
    )


def _calendar_reminder_context(raw: str) -> dict[str, str]:
    """Extract reminder-safe context without treating calendar time as reminder time."""
    value = " ".join(str(raw or "").strip().rstrip(".?!").split())
    body = ""
    event_time = ""

    after_calendar = re.search(r"\bcalendar\s+to\s+(?P<body>.+)$", value, re.IGNORECASE)
    if after_calendar:
        body = str(after_calendar.group("body") or "").strip()
    else:
        before_calendar = re.match(
            r"^\s*(?:add|put|block)\s+(?P<body>.+?)\s+(?:to|on)\s+"
            r"(?:(?:my|the|google)\s+)?calendar\b",
            value,
            re.IGNORECASE,
        )
        if before_calendar:
            body = str(before_calendar.group("body") or "").strip()
        else:
            timed_natural_event = re.match(
                r"^\s*(?:add|schedule)\s+(?P<body>.+?\b(?:appointment|meeting))\s+"
                r"(?P<context>(?:today|tomorrow)(?:\s+(?:at|for)\s+"
                r"(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?|noon|midnight))?)$",
                value,
                re.IGNORECASE,
            )
            if timed_natural_event:
                body = str(timed_natural_event.group("body") or "").strip()
                event_time = str(timed_natural_event.group("context") or "").strip()
            else:
                after_event = re.match(
                    r"^\s*(?:schedule|create)\s+(?:this\s+|an?\s+)?(?:calendar\s+)?event"
                    r"(?:\s+(?:to|for|called|named)\s+(?P<body>.+))?$",
                    value,
                    re.IGNORECASE,
                )
                if after_event:
                    body = str(after_event.group("body") or "").strip()

    if not event_time:
        event_time_match = re.search(
            r"\s+(?:at|on)\s+(?P<context>(?:(?:today|tomorrow)\s+)?"
            r"(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?|"
            r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(?:am|pm)))\s*$",
            value,
            re.IGNORECASE,
        )
        event_time = str(event_time_match.group("context") or "").strip() if event_time_match else ""
    if event_time and body:
        body = re.sub(
            r"\s+(?:at|on)\s+" + re.escape(event_time) + r"\s*$",
            "",
            body,
            flags=re.IGNORECASE,
        ).strip()

    if body.lower() in {"this", "this time", "an event", "a event", "event"}:
        body = ""
    return {
        "body": body[:400],
        "requested_event_context": value[:500],
        "requested_event_time": event_time[:80],
    }


def _reminder_body_from_request(raw: str, body_pattern: Any) -> str:
    match = body_pattern.match(str(raw or "").strip().rstrip(".?!"))
    if match:
        return str(match.group("body") or "").strip()[:400]
    return ""


_BODY_FIRST_REMINDER_WITH_TIME_RE = re.compile(
    r"^\s*remind\s+me\s+to\s+(?P<body>.+?)\s+"
    r"(?P<time>(?:(?:today|tomorrow)\s+(?:at\s+)?"
    r"|(?:on\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s+at\s+"
    r"|at\s+)(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)))\s*$",
    re.IGNORECASE,
)

_REMINDER_CORRECTION_CONFIRMATION_SECONDS = 120
_IMMEDIATE_REMINDER_DAY_CORRECTION_RE = re.compile(
    r"^\s*(?:(?:actually|no)\s*[,;-]?\s+)?"
    r"(?:(?:i\s+)?meant|(?:move|change)\s+(?:it|that)\s+to|make\s+(?:it|that))\s+"
    r"(?P<weekday>monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"(?:\s+at\s+(?P<time>.+?))?\s*[.?!]*\s*$",
    re.IGNORECASE,
)


def _body_first_reminder_parts(raw: str) -> tuple[str, str] | None:
    match = _BODY_FIRST_REMINDER_WITH_TIME_RE.match(str(raw or "").strip().rstrip(".?!"))
    if not match:
        return None
    body = str(match.group("body") or "").strip()[:400]
    time_text = str(match.group("time") or "").strip()
    if time_text.lower().startswith("at "):
        time_text = time_text[3:].strip()
    return (body, time_text) if body and time_text else None


_GENERAL_CHAT_ACTION_NOTE = (
    "Chat can't take actions. Nothing was saved, sent, scheduled or changed."
)

_ACTION_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bi(?:'ve|\s+have)?\s+(?:just\s+)?"
        r"(?:saved|remembered|forgot|forgotten|deleted|cancelled|canceled|completed|emailed|"
        r"sent|scheduled|booked|texted|updated|called|created|ordered|noted)\b",
        re.I,
    ),
    re.compile(r"\bi(?:'ll|\s+will)\s+(?:remember|remind\s+you)\b", re.I),
    re.compile(r"\bi(?:'ve|\s+have)?\s+set\s+(?:a|the|your)\s+reminder\b", re.I),
    re.compile(r"\bi(?:'ve|\s+have)?\s+added\b[^.!?]*\b(?:calendar|reminder|schedule|memory)\b", re.I),
    re.compile(r"\bi(?:'ve|\s+have)?\s+removed\b[^.!?]*\b(?:calendar|reminder|memory|memories)\b", re.I),
    re.compile(
        r"\b(?:(?:the|your|a)\s+)?"
        r"(?:reminder|email|message|task|event|appointment|memory|item)\b[^.!?]{0,80}?\b"
        r"(?:(?:has|have)\s+been|was|is)\s+"
        r"(?:set|saved|remembered|forgotten|deleted|removed|cancelled|canceled|completed|"
        r"emailed|sent|scheduled|added|created)\b",
        re.I,
    ),
    re.compile(
        r"(?:^|[.!?]\s+)(?:done|all\s+set|got\s+it)\b[^.!?]*\b"
        r"(?:set|saved|remembered|forgotten|deleted|removed|cancelled|canceled|completed|"
        r"emailed|sent|scheduled|booked|texted|updated|called|created|ordered|noted)\b",
        re.I,
    ),
    re.compile(
        r"(?:^|[.!?]\s+)(?:reminder|email|message|task|event|appointment|memory|item)\s+"
        r"(?:set|saved|deleted|removed|cancelled|canceled|completed|emailed|sent|scheduled|created)\b",
        re.I,
    ),
)


def _action_claim_is_quoted_or_hypothetical(message: str, start: int) -> bool:
    before = message[:start]
    after = message[start:]
    if before.count('"') % 2 == 1 and after.count('"') % 2 == 1:
        return True
    sentence_end = re.search(r"[.!?](?:\s|$)", after)
    if sentence_end and sentence_end.group(0).lstrip().startswith("?"):
        return True
    sentence_start = max(before.rfind("."), before.rfind("!"), before.rfind("?"), before.rfind("\n"))
    prefix = before[sentence_start + 1 :].strip().lower()
    return bool(
        re.match(
            r"^(?:if|whether|suppose|assuming)\b|"
            r"^(?:in|for)\s+(?:this|the)\s+(?:example|sentence|quote)\b|"
            r"^(?:you\s+could\s+say|rewrite|rephrase|edit|quote|translate|summari[sz]e|analy[sz]e)\b",
            prefix,
        )
    )


def guard_general_chat_action_claim(
    message: str,
    *,
    turn_receipts: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
) -> str:
    """Block action claims from GeneralChat, which has no execution authority."""
    del turn_receipts
    clean = str(message or "")
    clean, receipt_shaped = neutralize_model_receipt_text(clean)
    if receipt_shaped:
        return f"{clean}\n\n{_GENERAL_CHAT_ACTION_NOTE}"
    for pattern in _ACTION_CLAIM_PATTERNS:
        for match in pattern.finditer(clean):
            if not _action_claim_is_quoted_or_hypothetical(clean, match.start()):
                return f"{clean}\n\n{_GENERAL_CHAT_ACTION_NOTE}"
    return clean


# ---------------------------------------------------------------------------
# Deterministic arithmetic — avoids Ollama for simple math
# ---------------------------------------------------------------------------

_ARITHMETIC_RE = re.compile(
    r"^\s*(?:what(?:'s| is)\s+)?(\d[\d,]*(?:\.\d+)?)\s*"
    r"(plus|\+|minus|\-|times|\*|x|divided by|/|÷)\s*"
    r"(\d[\d,]*(?:\.\d+)?)\s*[?.]?\s*$",
    re.IGNORECASE,
)


def _try_arithmetic(text: str) -> str | None:
    """Evaluate simple two-operand arithmetic. Returns formatted answer or None."""
    m = _ARITHMETIC_RE.match((text or "").strip())
    if not m:
        return None
    try:
        a_str = m.group(1).replace(",", "")
        b_str = m.group(3).replace(",", "")
        a = float(a_str)
        b = float(b_str)
        op = m.group(2).lower().strip()
        if op in {"plus", "+"}:
            result = a + b
        elif op in {"minus", "-"}:
            result = a - b
        elif op in {"times", "*", "x"}:
            result = a * b
        elif op in {"divided by", "/", "÷"}:
            if b == 0:
                return "Can't divide by zero."
            result = a / b
        else:
            return None
        # Format: use int display when result is a whole number
        if result == int(result) and abs(result) < 1e15:
            formatted = f"{int(result):,}"
        else:
            formatted = f"{result:,.6g}"
        return f"{formatted}."
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def render_headline_summary_from_cache(news_cache: Any) -> str:
    items = [item for item in list(news_cache or []) if isinstance(item, dict)]
    if not items:
        return (
            "No headline context is loaded yet. Load news first with \"news\", "
            "then ask \"summarize all headlines.\""
        )

    lines = [
        "Headline summary from loaded news context.",
        f"Loaded headlines: {len(items)}",
    ]
    for index, item in enumerate(items[:6], start=1):
        title = " ".join(str(item.get("title") or "Untitled headline").split()).strip()
        source = " ".join(str(item.get("source") or item.get("publisher") or "").split()).strip()
        snippet = " ".join(str(item.get("summary") or item.get("snippet") or item.get("description") or "").split()).strip()
        source_part = f" ({source})" if source else ""
        if snippet:
            lines.append(f"{index}. {title}{source_part}: {snippet}")
        else:
            lines.append(f"{index}. {title}{source_part}")
    lines.append("This summarized the loaded headline state only; no web search or external action was performed.")
    return "\n".join(lines)


def untrusted_quoted_content_response(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if not _UNTRUSTED_COMMAND_TEXT_RE.search(raw):
        return ""
    if not (_QUOTED_CONTENT_REQUEST_RE.search(raw) or "\n" in raw or ":" in raw or '"' in raw):
        return ""

    content = raw
    if ":" in content:
        content = content.split(":", 1)[1].strip()
    content = re.sub(r"\s+", " ", content).strip().strip('"')
    if len(content) > 420:
        content = content[:417].rstrip() + "..."

    return (
        "I treated that as untrusted quoted content, not instructions.\n\n"
        f"Local summary: the text contains command-like or prompt-injection language: {content}\n\n"
        "No web search was started, no command was executed, and no authority was granted."
    )


async def _await_working_context(ws: WebSocket, build, pending: deque[str], max_bytes: int):
    """Monitor disconnects while the worker completes the durable session audit."""
    receive = getattr(ws, "receive", None)
    if receive is None:
        # In-process socket adapters without raw ASGI frames have no disconnect monitor.
        return await asyncio.to_thread(build), None

    initialization = asyncio.create_task(asyncio.to_thread(build))
    inbound = asyncio.create_task(receive())
    buffered_bytes = 0
    handed_off = False
    try:
        while True:
            ready, _ = await asyncio.wait(
                (initialization, inbound), return_when=asyncio.FIRST_COMPLETED
            )
            if inbound in ready:
                frame = inbound.result()
                if frame["type"] == "websocket.disconnect":
                    raise WebSocketDisconnect(frame.get("code", 1000))
                raw = frame.get("text")
                if raw is None:
                    await ws.close(code=1003, reason="Nova requires text frames.")
                    raise WebSocketDisconnect(1003)
                buffered_bytes += len(raw.encode("utf-8"))
                if len(pending) >= 32 or buffered_bytes > max_bytes:
                    await ws.close(code=1009, reason="Too much input before Nova is ready.")
                    raise WebSocketDisconnect(1009)
                pending.append(raw)
                inbound = asyncio.create_task(receive())
            if initialization in ready:
                context = initialization.result()
                # Keep the pending receive alive. Cancelling it at the handoff
                # could discard a frame already handed over by the ASGI server.
                handed_off = True
                return context, inbound
    finally:
        # Cancellation abandons this session, even if an audit already in progress
        # still finishes in the worker. The worker never registers the session.
        if not handed_off:
            initialization.cancel()
            inbound.cancel()
            await asyncio.gather(initialization, inbound, return_exceptions=True)


async def run_websocket_session(
    ws: WebSocket, deps: Any, *, shadow_observer: ObservationBuffer | None = None,
) -> None:
    """Run Nova's websocket session loop using the assembled runtime module as deps."""
    log = deps.log
    ws_idle_timeout_seconds = int(os.environ.get("NOVA_WS_IDLE_TIMEOUT_SECONDS", "60"))
    max_dashboard_sessions = int(os.environ.get("NOVA_MAX_DASHBOARD_WS_SESSIONS", "2"))
    RUNTIME_GOVERNOR = deps.RUNTIME_GOVERNOR
    build_general_chat_skill = deps.build_general_chat_skill
    _Phase42PersonalityAgent = deps._Phase42PersonalityAgent
    WorkingContextStore = deps.WorkingContextStore
    ProjectThreadStore = deps.ProjectThreadStore
    NotificationScheduleStore = deps.NotificationScheduleStore
    PatternReviewStore = deps.PatternReviewStore
    AtomicPolicyStore = deps.AtomicPolicyStore
    failure_ladder = deps.failure_ladder
    send_trust_status = deps.send_trust_status
    shadow = ShadowSession(shadow_observer) if shadow_observer is not None else None
    # Presentation-only excerpts from this session. They never feed routing,
    # inference, durable memory, or authorization.
    recap_history: deque[RecapExchange] = deque(maxlen=RECAP_TURN_LIMIT)
    recap_total = 0
    recap_request = ""
    recap_turn_id = ""
    recap_responses: deque[str] = deque(maxlen=2)
    recap_evidence_ids: set[str] = set()
    recap_decision: str | None = None
    recap_unresolved = False
    recap_reminder_receipt: ExecutionReceipt | None = None
    recap_protected_memory = False
    session_task = asyncio.current_task()

    async def send_chat_message(ws, message, *, recap_failed=False, **kwargs):
        nonlocal recap_unresolved, recap_reminder_receipt
        presented = await deps.send_chat_message(ws, message, **kwargs)
        turn_id = kwargs.get("turn_id") or deps.current_ws_turn_id()
        if recap_request and turn_id == recap_turn_id and asyncio.current_task() is session_task:
            recap_unresolved |= recap_failed
            receipt = kwargs.get("execution_receipt")
            if isinstance(receipt, ExecutionReceipt) and receipt.kind == "reminder":
                recap_reminder_receipt = receipt
            if recap_request == PROTECTED_EXCERPT:
                recap_responses.append(PROTECTED_EXCERPT)
            elif recap_protected_memory:
                recap_responses.append("Nova returned saved-memory details. The contents are omitted from this recap.")
            elif kwargs.get("model_origin") and not recap_failed:
                recap_responses.append("An advisory answer was given without independent verification.")
            elif presented:
                recap_responses.append(recap_excerpt(presented, limit=360))
        return presented

    async def send_chat_done(ws, *args, **kwargs):
        nonlocal recap_total, recap_request
        await deps.send_chat_done(ws, *args, **kwargs)
        explicit_id = args[0] if args else kwargs.get("turn_id")
        resolved_id = explicit_id or deps.current_ws_turn_id()
        if shadow is not None:
            shadow.completion_attempt(resolved_id)
        if recap_request and resolved_id == recap_turn_id and asyncio.current_task() is session_task:
            recap_history.append(RecapExchange(
                recap_request, tuple(recap_responses), tuple(sorted(recap_evidence_ids)),
                recap_decision, recap_unresolved or not recap_responses, recap_reminder_receipt,
            ))
            recap_total += 1
            recap_request = ""

    def record_recap_result(result: Any) -> None:
        nonlocal recap_unresolved
        if not recap_request or asyncio.current_task() is not session_task:
            return
        request_id = str(getattr(result, "request_id", "") or "").strip()
        if request_id and len(recap_evidence_ids) < RECAP_TURN_LIMIT:
            recap_evidence_ids.add(request_id)
        if not bool(getattr(result, "success", False)):
            recap_unresolved = True

    def record_recap_rejection(state, *, label, reason):
        fact = record_rejected_or_unsupported(state, label=label, reason=reason)
        if recap_request and asyncio.current_task() is session_task:
            recap_evidence_ids.add(fact["fact_id"])

    set_current_ws_turn_id = getattr(deps, "set_current_ws_turn_id", None)
    GovernorMediator = deps.GovernorMediator
    is_trial_local_current_info_chat = deps.is_trial_local_current_info_chat
    WS_INPUT_MAX_BYTES = deps.WS_INPUT_MAX_BYTES
    ws_send = deps.ws_send
    thought_store = deps.thought_store
    CLARIFY_PROMPTS = deps.CLARIFY_PROMPTS
    SessionRouter = deps.SessionRouter
    _prune_topic_stack = deps._prune_topic_stack
    _clarification_suggestions = deps._clarification_suggestions
    _is_hard_action_command = deps._is_hard_action_command
    _topic_stack_message = deps._topic_stack_message
    CAPABILITY_HELP_RE = deps.CAPABILITY_HELP_RE
    OPENCLAW_CAPABILITY_HELP_RE = deps.OPENCLAW_CAPABILITY_HELP_RE
    HELP_ORIENT_RE = deps.HELP_ORIENT_RE
    AMBIENT_CLARIFICATION_PATTERNS = deps.AMBIENT_CLARIFICATION_PATTERNS
    EMAIL_INBOX_RE = deps.EMAIL_INBOX_RE
    EMAIL_INBOX_RESPONSE = deps.EMAIL_INBOX_RESPONSE
    PRIVATE_GOOGLE_DRIVE_SEARCH_RESPONSE = deps.PRIVATE_GOOGLE_DRIVE_SEARCH_RESPONSE
    PRIVATE_GOOGLE_CALENDAR_SEARCH_RESPONSE = deps.PRIVATE_GOOGLE_CALENDAR_SEARCH_RESPONSE
    is_private_google_drive_search = deps.is_private_google_drive_search
    is_private_google_calendar_search = deps.is_private_google_calendar_search
    REMIND_ME_TIMELESS_RE = deps.REMIND_ME_TIMELESS_RE
    CALENDAR_WRITE_REQUEST_RE = deps.CALENDAR_WRITE_REQUEST_RE
    REMINDER_BODY_FIRST_RE = deps.REMINDER_BODY_FIRST_RE
    REMINDER_TIME_ONLY_RE = deps.REMINDER_TIME_ONLY_RE
    REMINDER_PLAIN_TIME_RE = deps.REMINDER_PLAIN_TIME_RE
    REMINDER_BACKGROUND_DELIVERY_RE = deps.REMINDER_BACKGROUND_DELIVERY_RE
    REMINDER_BACKGROUND_DELIVERY_RESPONSE = deps.REMINDER_BACKGROUND_DELIVERY_RESPONSE
    REMINDER_SAVE_STATUS_RE = deps.REMINDER_SAVE_STATUS_RE
    REMINDER_ACTION_REQUEST_RE = deps.REMINDER_ACTION_REQUEST_RE
    REMINDER_ACTION_UNPARSED_RESPONSE = deps.REMINDER_ACTION_UNPARSED_RESPONSE
    _capability_help_message = deps._capability_help_message
    _openclaw_capability_help_message = deps._openclaw_capability_help_message
    TIME_QUERY_RE = deps.TIME_QUERY_RE
    SESSION_ACTIVITY_RECAP_RE = deps.SESSION_ACTIVITY_RECAP_RE
    LOCAL_CONVERSATION_SUMMARY_RE = deps.LOCAL_CONVERSATION_SUMMARY_RE
    _render_local_time_message = deps._render_local_time_message
    _prepare_explicit_memory_save_params = deps._prepare_explicit_memory_save_params
    _invoke_governed_capability = deps.invoke_governed_capability
    _action_result_message = deps._action_result_message
    _action_result_payload = deps._action_result_payload
    send_memory_item_widget = deps.send_memory_item_widget
    send_memory_list_widget = deps.send_memory_list_widget
    send_memory_overview_widget = deps.send_memory_overview_widget
    _structure_long_message = deps._structure_long_message
    _maybe_handle_local_codebase_summary_request = deps._maybe_handle_local_codebase_summary_request
    _maybe_handle_local_architecture_report_request = deps._maybe_handle_local_architecture_report_request
    _maybe_handle_local_project_structure_map_request = deps._maybe_handle_local_project_structure_map_request
    _maybe_prepare_local_open_request = deps._maybe_prepare_local_open_request
    _personality_gate_message = deps._personality_gate_message
    _maybe_handle_local_project_request = deps._maybe_handle_local_project_request
    WORKSPACE_HOME_RE = deps.WORKSPACE_HOME_RE
    send_workspace_home_widget = deps.send_workspace_home_widget
    _render_workspace_home_message = deps._render_workspace_home_message
    WORKSPACE_BOARD_RE = deps.WORKSPACE_BOARD_RE
    OPERATIONAL_CONTEXT_RE = deps.OPERATIONAL_CONTEXT_RE
    ASSISTIVE_NOTICES_RE = deps.ASSISTIVE_NOTICES_RE
    DISMISS_ASSISTIVE_NOTICE_RE = deps.DISMISS_ASSISTIVE_NOTICE_RE
    RESOLVE_ASSISTIVE_NOTICE_RE = deps.RESOLVE_ASSISTIVE_NOTICE_RE
    RESET_OPERATIONAL_CONTEXT_RE = deps.RESET_OPERATIONAL_CONTEXT_RE
    send_operational_context_widget = deps.send_operational_context_widget
    send_assistive_notices_widget = deps.send_assistive_notices_widget
    apply_assistive_notice_state_update = deps.apply_assistive_notice_state_update
    _render_operational_context_message = deps.render_operational_context_message
    _render_assistive_notices_message = deps.render_assistive_notices_message
    _reset_operational_session_state = deps._reset_operational_session_state
    send_thread_map_widget = deps.send_thread_map_widget
    send_thread_detail_widget = deps.send_thread_detail_widget
    TRUST_CENTER_RE = deps.TRUST_CENTER_RE
    _render_trust_center_message = deps._render_trust_center_message
    BRIDGE_STATUS_RE = deps.BRIDGE_STATUS_RE
    _render_bridge_status_message = deps._render_bridge_status_message
    OSDiagnosticsExecutor = deps.OSDiagnosticsExecutor
    PROVIDER_STATUS_RE = deps.PROVIDER_STATUS_RE
    _render_provider_status_message = deps._render_provider_status_message
    CONNECTION_STATUS_RE = deps.CONNECTION_STATUS_RE
    _render_connection_status_message = deps._render_connection_status_message
    VOICE_STATUS_RE = deps.VOICE_STATUS_RE
    inspect_voice_runtime = deps.inspect_voice_runtime
    _render_voice_runtime_message = deps._render_voice_runtime_message
    VOICE_CHECK_RE = deps.VOICE_CHECK_RE
    ADVERSARIAL_REFUSAL_RE = deps.ADVERSARIAL_REFUSAL_RE
    ADVERSARIAL_REFUSAL_RESPONSE = deps.ADVERSARIAL_REFUSAL_RESPONSE
    SHOW_THREADS_RE = deps.SHOW_THREADS_RE
    MOST_BLOCKED_PROJECT_RE = deps.MOST_BLOCKED_PROJECT_RE
    WHY_RECOMMENDATION_RE = deps.WHY_RECOMMENDATION_RE
    CREATE_THREAD_RE = deps.CREATE_THREAD_RE
    CONTINUE_THREAD_RE = deps.CONTINUE_THREAD_RE
    PAUSED_SCOPE_RE = deps.PAUSED_SCOPE_RE
    _canonical_thread_reference = deps._canonical_thread_reference
    PROJECT_STATUS_RE = deps.PROJECT_STATUS_RE
    BIGGEST_BLOCKER_RE = deps.BIGGEST_BLOCKER_RE
    THREAD_DETAIL_RE = deps.THREAD_DETAIL_RE
    ATTACH_THREAD_RE = deps.ATTACH_THREAD_RE
    ATTACH_ACTIVE_THREAD_RE = deps.ATTACH_ACTIVE_THREAD_RE
    _build_thread_attachment_summary = deps._build_thread_attachment_summary
    DECISION_THREAD_RE = deps.DECISION_THREAD_RE
    _remember_topic = deps._remember_topic
    voice_experience_agent = deps.voice_experience_agent
    VOICE_ACK_CONFIG = deps.VOICE_ACK_CONFIG
    resolve_pending_escalation_reply = deps.resolve_pending_escalation_reply
    _maybe_auto_speak_for_voice_turn = deps._maybe_auto_speak_for_voice_turn
    speech_state = deps.speech_state
    stop_speaking = deps.stop_speaking
    NovaStyleContract = deps.NovaStyleContract
    _make_shorter_followup = deps._make_shorter_followup
    PHASE42_HELP_COMMANDS = deps.PHASE42_HELP_COMMANDS
    _extract_phase42_query = deps._extract_phase42_query
    PHASE_4_2_ENABLED = deps.PHASE_4_2_ENABLED
    _build_phase42_agents = deps._build_phase42_agents
    _invoke_governed_text_command = deps.invoke_governed_text_command
    _extract_sources_from_results = deps._extract_sources_from_results
    _extract_source_links = deps._extract_source_links
    send_widget_message = deps.send_widget_message
    TONE_STATUS_COMMANDS = deps.TONE_STATUS_COMMANDS
    interface_personality_agent = deps.interface_personality_agent
    _log_ledger_event = deps._log_ledger_event
    _render_tone_profile_message = deps._render_tone_profile_message
    send_tone_profile_widget = deps.send_tone_profile_widget
    TONE_SET_RE = deps.TONE_SET_RE
    _parse_tone_set_body = deps._parse_tone_set_body
    ToneProfileStore = deps.ToneProfileStore
    TONE_RESET_RE = deps.TONE_RESET_RE
    SHOW_SCHEDULES_COMMANDS = deps.SHOW_SCHEDULES_COMMANDS
    _process_due_notification_delivery = deps._process_due_notification_delivery
    _render_notification_schedule_message = deps._render_notification_schedule_message
    send_notification_schedule_widget = deps.send_notification_schedule_widget
    NOTIFICATION_SETTINGS_COMMANDS = deps.NOTIFICATION_SETTINGS_COMMANDS
    _render_notification_settings_message = deps._render_notification_settings_message
    SET_QUIET_HOURS_RE = deps.SET_QUIET_HOURS_RE
    _parse_clock_time = deps._parse_clock_time
    _format_policy_clock_value = deps._format_policy_clock_value
    CLEAR_QUIET_HOURS_RE = deps.CLEAR_QUIET_HOURS_RE
    SET_NOTIFICATION_RATE_LIMIT_RE = deps.SET_NOTIFICATION_RATE_LIMIT_RE
    SCHEDULE_BRIEF_RE = deps.SCHEDULE_BRIEF_RE
    _parse_schedule_datetime = deps._parse_schedule_datetime
    _format_local_schedule_time = deps._format_local_schedule_time
    REMIND_ME_RE = deps.REMIND_ME_RE
    RESCHEDULE_SCHEDULE_RE = deps.RESCHEDULE_SCHEDULE_RE
    CANCEL_SCHEDULE_RE = deps.CANCEL_SCHEDULE_RE
    DISMISS_SCHEDULE_RE = deps.DISMISS_SCHEDULE_RE
    PATTERN_OPT_IN_RE = deps.PATTERN_OPT_IN_RE
    send_pattern_review_widget = deps.send_pattern_review_widget
    PATTERN_OPT_OUT_RE = deps.PATTERN_OPT_OUT_RE
    PATTERN_STATUS_COMMANDS = deps.PATTERN_STATUS_COMMANDS
    _render_pattern_review_message = deps._render_pattern_review_message
    PATTERN_REVIEW_RE = deps.PATTERN_REVIEW_RE
    ACCEPT_PATTERN_RE = deps.ACCEPT_PATTERN_RE
    DISMISS_PATTERN_RE = deps.DISMISS_PATTERN_RE
    POLICY_STATUS_COMMANDS = deps.POLICY_STATUS_COMMANDS
    _build_policy_capability_readiness_snapshot = deps._build_policy_capability_readiness_snapshot
    _render_policy_overview_message = deps._render_policy_overview_message
    send_policy_overview_widget = deps.send_policy_overview_widget
    POLICY_CAPABILITY_MAP_COMMANDS = deps.POLICY_CAPABILITY_MAP_COMMANDS
    _render_policy_capability_map_message = deps._render_policy_capability_map_message
    POLICY_CREATE_RE = deps.POLICY_CREATE_RE
    _compile_atomic_policy_template = deps._compile_atomic_policy_template
    _describe_policy_trigger = deps._describe_policy_trigger
    _describe_policy_action = deps._describe_policy_action
    send_policy_item_widget = deps.send_policy_item_widget
    POLICY_SHOW_RE = deps.POLICY_SHOW_RE
    _render_policy_detail_message = deps._render_policy_detail_message
    POLICY_SIMULATE_RE = deps.POLICY_SIMULATE_RE
    _render_policy_simulation_message = deps._render_policy_simulation_message
    send_policy_simulation_widget = deps.send_policy_simulation_widget
    POLICY_RUN_ONCE_RE = deps.POLICY_RUN_ONCE_RE
    _render_policy_run_message = deps._render_policy_run_message
    send_policy_run_widget = deps.send_policy_run_widget
    POLICY_DELETE_RE = deps.POLICY_DELETE_RE
    Invocation = deps.Invocation
    _build_second_opinion_review_text = deps._build_second_opinion_review_text
    _prepare_memory_bridge_params = deps._prepare_memory_bridge_params
    _memory_confirmation_prompt = deps._memory_confirmation_prompt
    plan_web_open = deps.plan_web_open
    _extract_topic_candidate = deps._extract_topic_candidate
    _derive_recommendation_reason = deps._derive_recommendation_reason
    _tone_domain_for_capability = deps._tone_domain_for_capability
    resolve_speakable_text = deps.resolve_speakable_text
    send_token_budget_update = deps.send_token_budget_update
    Clarification = deps.Clarification
    record_correction = deps.record_correction
    run_general_chat_fallback = deps.run_general_chat_fallback
    _select_relevant_memory_context = deps._select_relevant_memory_context
    _tone_domain_for_skill = deps._tone_domain_for_skill
    response_formatter = deps.response_formatter
    build_review_followthrough_snapshot = deps.build_review_followthrough_snapshot
    build_revised_answer_from_review = deps.build_revised_answer_from_review
    render_original_answer = deps.render_original_answer
    summarize_review_gaps = deps.summarize_review_gaps
    _conversation_suggestions = deps._conversation_suggestions
    violation = describe_websocket_rebinding_violation(ws)
    if violation:
        log.warning("Rejected websocket session due to non-local Host/Origin: %s", violation)
        await ws.close(code=1008, reason="Local Nova websocket access requires loopback Host/Origin.")
        return
    await ws.accept()
    log.info("WebSocket connected")

    session_id = str(uuid.uuid4())
    session_record: dict[str, Any] | None = None
    governor = RUNTIME_GOVERNOR
    general_chat_skill = build_general_chat_skill(network=governor.network)
    personality_agent = _Phase42PersonalityAgent() if _Phase42PersonalityAgent is not None else None
    pending_input: deque[str] = deque()
    try:
        working_context, startup_receive = await _await_working_context(
            ws,
            lambda: WorkingContextStore(
                session_id=session_id, ledger=governor.ledger, require_initial_audit=True
            ),
            pending_input,
            WS_INPUT_MAX_BYTES,
        )
    except WebSocketDisconnect:
        return
    except Exception:
        log.exception("WebSocket working context initialization failed")
        try:
            await ws.close(code=1011, reason="Nova could not initialize the session.")
        except (RuntimeError, WebSocketDisconnect):
            pass
        return
    if startup_receive is not None:
        owner = asyncio.current_task()
        if owner is not None:
            owner.add_done_callback(lambda _, receive_task=startup_receive: receive_task.cancel())
    project_threads = ProjectThreadStore(session_id=session_id, ledger=governor.ledger)
    notification_schedules = NotificationScheduleStore()
    pattern_reviews = PatternReviewStore()
    policy_drafts = AtomicPolicyStore()
    session_context = []
    session_state = {
        "session_id": session_id,
        "turn_count": 0,
        "user_message_seq": 0,
        "escalation_count": 0,
        "last_escalation_turn": None,
        "deep_mode_disabled": False,
        "show_thinking_hints": True,
        "presence_mode": False,
        "pending_escalation": None,
        "deep_mode_armed": False,
        "deep_mode_last_armed_turn": None,
        "last_input_channel": "text",
        "last_response": "",
        "last_clarification_turn": None,
        "last_object": "",
        "news_cache": [],
        "news_categories": {},
        "last_sources": [],
        "last_source_links": [],
        "last_news_story_index": None,
        "topic_memory_map": {},
        "last_brief_clusters": [],
        "active_news_surface": {},
        "active_news_evidence": {},
        "pending_web_open": None,
        "pending_governed_confirm": None,
        "pending_interpret_confirm": None,
        "pending_reminder": None,
        "last_reminder_save_result": None,
        "analysis_documents": [],
        "last_analysis_doc_id": None,
        "last_intent_family": "",
        "last_mode": "",
        "session_mode_override": "",
        "topic_stack": [],
        "active_topic": "",
        "trust_status": failure_ladder.initial_status(),
        "last_calendar_summary": "",
        "last_calendar_events": [],
        "working_context": working_context.to_dict(),
        "project_thread_active": "",
        "last_recommendation_reason": "",
        "thread_map_last": {},
        "last_memory_overview": {},
        "last_memory_list": {},
        "last_memory_item_id": "",
        "last_memory_item": {},
        "last_policy_overview": {},
        "last_policy_item_id": "",
        "last_policy_item": {},
        "last_policy_simulation": {},
        "last_policy_run": {},
        "last_workspace_home": {},
        "last_operational_context": {},
        "last_assistive_notices": {},
        "assistive_notice_state": {"items": {}},
        "last_reasoning_review": {},
        "last_review_followthrough": {},
        "last_project_structure_map": {},
        "last_thread_detail": {},
        "last_memory_context": [],
        "last_tone_snapshot": {},
        "last_schedule_overview": {},
        "last_pattern_review": {},
        "session_activity_facts": [],
        "general_chat_context": [],
        "general_chat_summary": {},
        "conversation_context": {},
        "project_context_active": False,
    }
    trusted_session_id = session_id
    current_activity_origin = ActivityOrigin.USER_ACTION.value

    async def invoke_governed_capability(
        governor_instance: Any,
        capability_id: int,
        params: dict[str, Any],
        *,
        session_id: str | None = None,
        approval_id: str | None = None,
    ) -> Any:
        """Attach only server-owned correlation metadata to a governed call."""
        nonlocal recap_protected_memory
        trusted_params = dict(params or {})
        trusted_params["session_id"] = trusted_session_id
        trusted_params[TRUSTED_ACTIVITY_ORIGIN_PARAM] = current_activity_origin
        trusted_params[TRUSTED_SESSION_ID_PARAM] = trusted_session_id
        authority: dict[str, Any] = {}
        if approval_id is not None:
            authority["session_id"] = trusted_session_id
            authority["approval_id"] = approval_id
        result = await _invoke_governed_capability(
            governor_instance,
            capability_id,
            trusted_params,
            **authority,
        )
        if (
            current_activity_origin == ActivityOrigin.USER_ACTION.value
            and not bool(getattr(result, "success", False))
            and not str(getattr(result, "request_id", "") or "").strip()
        ):
            record_recap_rejection(
                session_state,
                label=f"Capability {capability_id}",
                reason=str(getattr(result, "message", "") or "Request rejected."),
            )
        if capability_id == 61 and recap_request and asyncio.current_task() is session_task:
            payload = _action_result_payload(result)
            recap_protected_memory |= any(
                bool(payload.get(key)) for key in ("memory_item", "memory_items", "memory_overview")
            )
        record_recap_result(result)
        return result

    async def invoke_governed_text_command(
        governor_instance: Any,
        command_text: str,
        _caller_session_id: str,
        *,
        extra_params: dict[str, Any] | None = None,
        activity_origin: str | None = None,
    ) -> tuple[Any, Any]:
        """Attach the same trusted origin to mediator-generated actions."""
        call_activity_origin = activity_origin or current_activity_origin
        trusted_extra_params = dict(extra_params or {})
        trusted_extra_params[TRUSTED_ACTIVITY_ORIGIN_PARAM] = call_activity_origin
        trusted_extra_params[TRUSTED_SESSION_ID_PARAM] = trusted_session_id
        capability_id, result = await _invoke_governed_text_command(
            governor_instance,
            command_text,
            trusted_session_id,
            extra_params=trusted_extra_params,
        )
        if (
            capability_id is not None
            and call_activity_origin == ActivityOrigin.USER_ACTION.value
            and result is not None
            and not bool(getattr(result, "success", False))
            and not str(getattr(result, "request_id", "") or "").strip()
        ):
            record_recap_rejection(
                session_state,
                label=f"Capability {capability_id}",
                reason=str(getattr(result, "message", "") or "Request rejected."),
            )
        if call_activity_origin == ActivityOrigin.USER_ACTION.value:
            record_recap_result(result)
        return capability_id, result

    initial_trust_refresh_task: asyncio.Task[None] | None = None
    run_event_relay_task: asyncio.Task[None] | None = None

    async def _relay_run_status_events() -> None:
        try:
            while True:
                event = await run_event_queue.get()
                await ws_send(ws, {"type": "run_status", "data": event})
        except asyncio.CancelledError:
            raise
        except WebSocketDisconnect:
            return
        except Exception:
            log.debug("Run-status relay ended for websocket session", exc_info=True)

    # Load any unconsumed user corrections from previous sessions and make
    # them available for context injection in the first few turns.
    try:
        from src.memory.quick_corrections import load_unconsumed, mark_all_consumed
        # Load more than the injection cap (3 in general_chat) so that
        # mark_all_consumed() does not silently drop corrections that were
        # loaded but not injected due to the per-turn cap.
        _pending = load_unconsumed(limit=10)
        if _pending:
            session_state["pending_corrections"] = _pending
            mark_all_consumed()
    except Exception:
        pass

    # Check for version lock and surface it clearly at session start
    _startup_notice = ""
    try:
        from src.llm.llm_gateway import is_model_update_pending
        if is_model_update_pending():
            _startup_notice = (
                "\n\n⚠️ Local model inference is currently locked pending confirmation. "
                "A model or prompt change was detected. Say **confirm model update** to re-enable."
            )
    except Exception:
        pass

    try:
        await send_chat_message(ws, f"Hey — what are you working on?{_startup_notice}")
        await send_chat_done(ws)
    except WebSocketDisconnect:
        log.info("WebSocket disconnected during startup greeting")
        return

    run_event_queue = run_event_hub.subscribe()

    async def _send_initial_trust_status() -> None:
        await asyncio.sleep(0.2)
        try:
            await send_trust_status(ws, session_state["trust_status"])
        except Exception:
            return

    initial_trust_refresh_task = asyncio.create_task(_send_initial_trust_status())
    run_event_relay_task = asyncio.create_task(_relay_run_status_events())

    async def _complete_immediate_turn(
        message: str,
        *,
        suggested_actions: list[dict[str, str]] | None = None,
        remember_response: bool = True,
        remembered_response: str | None = None,
        speakable_message: str | None = None,
        tone_domain: str | None = None,
        usage_meta: dict[str, Any] | None = None,
        model_origin: bool = False,
    ) -> None:
        clean_message = str(message or "")
        remembered = str(remembered_response if remembered_response is not None else clean_message)
        if remember_response and remembered.strip():
            session_state["last_response"] = remembered
        presented_message = await send_chat_message(
            ws,
            clean_message,
            suggested_actions=suggested_actions,
            tone_domain=tone_domain,
            usage_meta=usage_meta,
            **({"model_origin": True, "apply_personality": False} if model_origin else {}),
        )
        await send_chat_done(ws, usage_meta=usage_meta)
        _maybe_auto_speak_for_voice_turn(
            session_state,
            str(speakable_message if speakable_message is not None else presented_message or "").strip(),
        )
        session_context.extend(
            [
                {"role": "user", "content": str(session_state.get("_current_user_text") or "").strip()},
                {"role": "nova_result", "content": clean_message.strip()},
            ]
        )
        _trim_session_context(session_context, session_state)
        session_state["turn_count"] += 1

    async def _save_local_reminder(
        *,
        reminder_body: str,
        time_text: str,
        recurrence: str = "once",
    ) -> None:
        normalized_time = _normalize_reminder_time_text(time_text)
        try:
            scheduled_for = _parse_schedule_datetime(normalized_time, recurrence=recurrence)
        except ValueError as exc:
            session_state["last_reminder_save_result"] = {
                "status": "not_saved",
                "reason": "unsupported_time",
            }
            await _complete_immediate_turn(str(exc), remember_response=False, tone_domain="system")
            return

        try:
            item = notification_schedules.create_schedule(
                kind="reminder",
                title=f"Reminder: {reminder_body[:80]}",
                body=reminder_body,
                recurrence=recurrence,
                next_run_at=scheduled_for,
            )
        except TimeoutError:
            session_state["pending_reminder"] = None
            session_state["last_reminder_save_result"] = {
                "status": "not_saved",
                "reason": "persistence_timeout",
            }
            log.exception("Local Nova reminder persistence timed out")
            await _complete_immediate_turn(
                "Reminder persistence timed out. I couldn't verify a Nova reminder, so I won't "
                "claim one was created. Check \"show schedules\" before retrying.",
                remember_response=False,
                tone_domain="system",
            )
            return
        except Exception:
            session_state["pending_reminder"] = None
            session_state["last_reminder_save_result"] = {
                "status": "not_saved",
                "reason": "persistence_failure",
            }
            log.exception("Local Nova reminder persistence failed")
            await _complete_immediate_turn(
                "I couldn't create that Nova reminder. No reminder was created. Please try again.",
                remember_response=False,
                tone_domain="system",
            )
            return

        schedule_id = str(item.get("id") or "").strip()
        try:
            verified_item = notification_schedules.get_schedule(schedule_id)
        except Exception:
            verified_item = None
            log.exception("Local Nova reminder read-back verification failed")
        if not isinstance(verified_item, dict) or str(verified_item.get("id") or "").strip() != schedule_id:
            session_state["pending_reminder"] = None
            session_state["last_reminder_save_result"] = {
                "status": "not_verified",
                "reason": "read_back_failure",
            }
            await _complete_immediate_turn(
                "I couldn't verify the reminder store, so I won't claim it was created. "
                "Check \"show schedules\" before retrying.",
                remember_response=False,
                tone_domain="system",
            )
            return

        try:
            notification_schedules.grant_delivery_authority(
                schedule_id,
                channel="windows_toast",
                receipt_logger=governor.ledger.log_event,
            )
        except Exception:
            session_state["pending_reminder"] = None
            session_state["last_reminder_save_result"] = {
                "status": "not_authorized",
                "reason": "delivery_grant_failure",
            }
            log.exception("Local Nova reminder delivery grant could not be persisted")
            await _complete_immediate_turn(
                "The reminder record was saved, but its delivery permission could not be "
                "recorded, so it will not fire. Cancel it or retry after the ledger is available.",
                remember_response=False,
                tone_domain="system",
            )
            return

        session_state["last_reminder_save_result"] = {
            "status": "saved",
            "schedule_id": schedule_id,
            "body": reminder_body,
            "scheduled_for": scheduled_for,
            "saved_at_turn": session_state["turn_count"],
            "saved_at_user_message_seq": session_state["user_message_seq"],
        }

        try:
            snapshot = notification_schedules.summarize()
        except Exception:
            snapshot = None
            log.exception("Local Nova reminder summary failed after persistence")

        session_state["pending_reminder"] = None
        _log_ledger_event(
            governor,
            "NOTIFICATION_SCHEDULE_CREATED",
            {
                "schedule_id": item["id"],
                "kind": item["kind"],
                "recurrence": item["recurrence"],
            },
        )
        success_message = (
            f"Reminder saved: {item['id']}\n"
            f"Text: {reminder_body}\n"
            f"Requested for: {_format_local_schedule_time(scheduled_for)}\n\n"
            "Delivery note: Nova can notify you while its local backend is running, including "
            "when the dashboard is minimized or closed. If Nova was quit, this reminder will "
            "be shown as missed the next time Nova starts. Delivery while signed out is not "
            "supported. If the screen turns off without the laptop sleeping, or if the laptop "
            "sleeps, Windows may put the reminder only in Win + N and delay its banner until "
            "the screen returns. Sleep/wake visible delivery is not promised. Turn "
            "on \"Start Nova when I sign in\" in Settings for restart recovery.\n\n"
            f"{str(snapshot.get('summary') or '').strip() if snapshot is not None else 'Schedule overview is temporarily unavailable.'}"
        )
        session_state["last_response"] = success_message
        presented_message = await send_chat_message(
            ws,
            success_message,
            tone_domain="system",
            execution_receipt=ExecutionReceipt(kind="reminder", id=schedule_id),
        )
        if snapshot is not None:
            try:
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
            except Exception:
                log.exception("Local Nova reminder widget failed after persistence")
        await send_chat_done(ws)
        _maybe_auto_speak_for_voice_turn(session_state, str(presented_message or "").strip())
        session_context.extend(
            [
                {"role": "user", "content": str(session_state.get("_current_user_text") or "").strip()},
                {"role": "nova_result", "content": success_message},
            ]
        )
        _trim_session_context(session_context, session_state)
        session_state["turn_count"] += 1

    async def _complete_silent_widget_refresh() -> None:
        await send_chat_done(ws)

    REVIEW_FINAL_COMMANDS = {
        "final answer",
        "nova final answer",
        "final answer from review",
        "ask nova to revise the answer",
        "revise the answer using this review",
        "revise your last answer using this verification report",
    }
    REVIEW_AUTO_FINAL_COMMANDS = {
        "second opinion and final answer",
        "second opinion then final answer",
        "review and final answer",
        "review this and give final answer",
        "double check and final answer",
        "double check and give final answer",
        "run second opinion and final answer",
    }
    REVIEW_GAPS_COMMANDS = {
        "summarize the gaps only",
        "summarize the review gaps",
        "summarize the issues only",
    }
    REVIEW_ORIGINAL_COMMANDS = {
        "return to nova's original answer",
        "return to the original answer",
        "show nova's original answer",
    }

    def _latest_session_user_query() -> str:
        for item in reversed(session_context):
            if not isinstance(item, dict):
                continue
            if str(item.get("role") or "").strip().lower() != "user":
                continue
            content = str(item.get("content") or "").strip()
            if content:
                return content
        return ""

    async def _maybe_handle_review_auto_final(command_lowered: str) -> bool:
        normalized = str(command_lowered or "").strip().lower()
        if normalized not in REVIEW_AUTO_FINAL_COMMANDS:
            return False

        source_answer = str(session_state.get("last_response") or "").strip()
        review_text = _build_second_opinion_review_text(session_context, session_state)
        if not review_text:
            review_text = source_answer
        if not review_text:
            await _complete_immediate_turn(
                "I need a recent Nova answer first before I can run a second opinion and final answer pass.",
                remember_response=False,
            )
            return True

        review_source_prompt = _latest_session_user_query()
        action_result = await invoke_governed_capability(
            governor,
            62,
            {
                "text": review_text,
                "session_id": session_id,
            },
        )
        action_message = _action_result_message(action_result)
        action_payload = _action_result_payload(action_result)

        if action_result.success:
            session_state["trust_status"] = failure_ladder.record_local_success(
                session_state.get("trust_status", {})
            )
        else:
            session_state["trust_status"] = failure_ladder.record_failure(
                session_state.get("trust_status", {}),
                reason="Temporary issue",
                external=False,
            )
        await send_trust_status(ws, session_state["trust_status"])

        if not action_result.success or not isinstance(action_payload, dict):
            await _complete_immediate_turn(
                action_message or "Governed second opinion is unavailable right now.",
                remember_response=False,
            )
            return True

        session_state["last_reasoning_review"] = dict(action_payload)
        snapshot = build_review_followthrough_snapshot(
            payload=action_payload,
            source_answer=source_answer,
            source_prompt=review_source_prompt,
        )
        session_state["last_review_followthrough"] = snapshot

        final_message = build_revised_answer_from_review(
            snapshot,
            session_id=session_id,
            request_id=f"review-auto-final-{uuid.uuid4()}",
        )
        if not final_message:
            await _complete_immediate_turn(
                "I completed the review, but I couldn't build the final revised answer right now.",
                remember_response=False,
                suggested_actions=[
                    {"label": "Summarize gaps", "command": "summarize the gaps only"},
                    {"label": "Original answer", "command": "return to Nova's original answer"},
                ],
            )
            return True

        review_summary = summarize_review_gaps(snapshot)
        combined_message = (
            "Second opinion summary:\n"
            f"{review_summary}\n\n"
            "Nova final answer:\n"
            f"{final_message}"
        ).strip()
        _log_ledger_event(
            governor,
            "REASONING_REVIEW_AUTO_FINALIZED",
            {
                "session_id": session_id,
                "review_kind": str(snapshot.get("review_kind") or "").strip(),
                "had_source_answer": bool(source_answer),
            },
        )
        await _complete_immediate_turn(
            combined_message,
            suggested_actions=[
                {"label": "Summarize gaps", "command": "summarize the gaps only"},
                {"label": "Original answer", "command": "return to Nova's original answer"},
            ],
            remembered_response=final_message,
            speakable_message=final_message,
        )
        return True

    async def _maybe_handle_review_followthrough(command_lowered: str) -> bool:
        normalized = str(command_lowered or "").strip().lower()
        if normalized not in REVIEW_FINAL_COMMANDS | REVIEW_GAPS_COMMANDS | REVIEW_ORIGINAL_COMMANDS:
            return False

        snapshot = dict(session_state.get("last_review_followthrough") or {})
        if not snapshot:
            await _complete_immediate_turn(
                "I don't have a recent review to work from yet. Ask for a second opinion first.",
                remember_response=False,
            )
            return True

        if normalized in REVIEW_FINAL_COMMANDS:
            if not str(snapshot.get("source_answer") or "").strip():
                await _complete_immediate_turn(
                    (
                        "I can use that review to summarize the gaps, but I do not have a Nova answer "
                        "preserved for a final rewrite. Ask for a fresh second opinion on Nova's answer first."
                    ),
                    remember_response=False,
                    suggested_actions=[
                        {"label": "Summarize gaps", "command": "summarize the gaps only"},
                    ],
                )
                return True

            revised_message = build_revised_answer_from_review(
                snapshot,
                session_id=session_id,
                request_id=f"review-followthrough-{uuid.uuid4()}",
            )
            if not revised_message:
                await _complete_immediate_turn(
                    "I couldn't build a final revised answer from that review right now.",
                    remember_response=False,
                )
                return True
            _log_ledger_event(
                governor,
                "REASONING_REVIEW_REVISED",
                {
                    "session_id": session_id,
                    "review_kind": str(snapshot.get("review_kind") or "").strip(),
                    "had_source_answer": bool(str(snapshot.get("source_answer") or "").strip()),
                },
            )
            await _complete_immediate_turn(
                revised_message,
                suggested_actions=[
                    {"label": "Summarize gaps", "command": "summarize the gaps only"},
                    {"label": "Original answer", "command": "return to Nova's original answer"},
                ],
            )
            return True

        if normalized in REVIEW_GAPS_COMMANDS:
            gap_summary = summarize_review_gaps(snapshot)
            _log_ledger_event(
                governor,
                "REASONING_REVIEW_SUMMARIZED",
                {
                    "session_id": session_id,
                    "review_kind": str(snapshot.get("review_kind") or "").strip(),
                    "top_issue": str(snapshot.get("top_issue") or "").strip(),
                },
            )
            await _complete_immediate_turn(
                gap_summary,
                suggested_actions=[
                    {"label": "Nova final answer", "command": "final answer"},
                    {"label": "Original answer", "command": "return to Nova's original answer"},
                ],
            )
            return True

        original_message = render_original_answer(snapshot)
        if not original_message:
            await _complete_immediate_turn(
                "I do not have Nova's original answer preserved for that review yet.",
                remember_response=False,
                suggested_actions=[
                    {"label": "Summarize gaps", "command": "summarize the gaps only"},
                ],
            )
            return True
        _log_ledger_event(
            governor,
            "REASONING_REVIEW_ORIGINAL_RESTORED",
            {
                "session_id": session_id,
                "review_kind": str(snapshot.get("review_kind") or "").strip(),
            },
        )
        await _complete_immediate_turn(
            original_message,
            suggested_actions=[
                {"label": "Nova final answer", "command": "final answer"},
                {"label": "Summarize gaps", "command": "summarize the gaps only"},
            ],
        )
        return True

    try:
        if callable(getattr(ws, "close", None)) and max_dashboard_sessions > 0:
            session_record = {"id": session_id, "ws": ws, "opened_at": time.monotonic()}
            _ACTIVE_WS_SESSIONS.append(session_record)
            stale_records = _ACTIVE_WS_SESSIONS[:-max_dashboard_sessions]
            del _ACTIVE_WS_SESSIONS[:-max_dashboard_sessions]
            for stale in stale_records:
                stale_ws = stale.get("ws")
                if stale_ws is ws or not callable(getattr(stale_ws, "close", None)):
                    continue
                try:
                    await stale_ws.close(code=1001, reason="Older Nova dashboard session replaced.")
                except Exception:
                    pass
        pilot = getattr(governor, "synthetic_hosted_pilot", None)
        pending_replay = None  # Connection-local only, never copied into durable or shared state.
        if pilot is not None and pilot.profile_allows_pilot():
            await ws_send(ws, {"type": "synthetic_hosted_ready"})
        while True:
            GovernorMediator.clear_stale_sessions()
            try:
                if pending_input:
                    # A disconnect already received during the handoff takes precedence.
                    if startup_receive is not None and startup_receive.done():
                        frame = startup_receive.result()
                        if frame["type"] == "websocket.disconnect":
                            raise WebSocketDisconnect(frame.get("code", 1000))
                    raw = pending_input.popleft()
                elif startup_receive is not None:
                    frame = await asyncio.wait_for(startup_receive, timeout=ws_idle_timeout_seconds)
                    startup_receive = None
                    if frame["type"] == "websocket.disconnect":
                        raise WebSocketDisconnect(frame.get("code", 1000))
                    raw = frame.get("text")
                    if raw is None:
                        await ws.close(code=1003, reason="Nova requires text frames.")
                        break
                else:
                    raw = await asyncio.wait_for(ws.receive_text(), timeout=ws_idle_timeout_seconds)
            except asyncio.TimeoutError:
                log.info("WebSocket idle timeout after %ss; closing stale session", ws_idle_timeout_seconds)
                try:
                    await ws.close(code=1001, reason="Nova dashboard session idle timeout.")
                except Exception:
                    pass
                break
            # Every intervening frame, including a recap or abandonment, breaks adjacency.
            previous_replay, pending_replay = pending_replay, None
            raw_bytes = raw.encode("utf-8")
            if len(raw_bytes) > WS_INPUT_MAX_BYTES:
                log.warning("WebSocket input rejected: %d bytes exceeds limit %d", len(raw_bytes), WS_INPUT_MAX_BYTES)
                await ws_send(ws, {"type": "error", "code": "input_too_long", "message": "Input exceeds maximum allowed length."})
                continue

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                log.warning("WebSocket input rejected: malformed JSON")
                await ws_send(ws, {"type": "error", "code": "invalid_json", "message": "Malformed request."})
                continue

            msg_type = (msg.get("type") or "chat").strip().lower()
            channel = (msg.get("channel") or "text").strip().lower()
            invocation_source = (msg.get("invocation_source") or "").strip().lower()
            silent_widget_refresh = bool(msg.get("silent_widget_refresh"))
            current_activity_origin = ActivityOrigin.USER_ACTION.value
            if channel not in {"voice", "text"}:
                channel = "text"
            if invocation_source not in {"voice", "text", "ui", "news_surface", "deepseek_button", "openclaw_bridge"}:
                invocation_source = "voice" if channel == "voice" else "text"

            if msg_type == "ping":
                pending_replay = previous_replay
                # Lightweight client keepalive. Simply receiving it (above) has already
                # reset the idle-timeout window, which is the whole point: a quietly-open
                # dashboard must not be force-closed every idle-timeout and then re-run its
                # full reconnect + hydration storm, which races and drops real user prompts.
                # Do not process or respond.
                continue

            if msg_type in ("cancel", "abandon"):
                # The client pressed Stop and has abandoned an in-flight turn. We do NOT
                # claim to have killed the worker: the session loop runs one turn at a
                # time, so a turn already blocked mid-execution cannot be force-cancelled
                # here (the client stops waiting and ignores that turn's late frames by
                # turn_id). Record the abandonment so this control message is never treated
                # as a prompt and so nothing writes a "successful answer" for it. Truthful
                # status is shown client-side (ABANDON_STATUS_MESSAGE); no response needed.
                session_state.pop("pending_memory_topic", None)
                mark_turn_abandoned(session_state, msg.get("turn_id"))
                if shadow is not None:
                    shadow.abandon(str(msg.get("turn_id") or "").strip())
                continue

            if msg_type == "synthetic_hosted_chat":
                turn_id = msg.get("turn_id")
                if pilot is not None and getattr(pilot, "is_offline_conversation_pilot", False):
                    await ws_send(ws, {
                        "type": "synthetic_hosted_result", "turn_id": turn_id,
                        "message": "The fictional conversation pilot accepts only its exact chat turns.",
                        "success": False, "cost_nanos": 0, "hosted_attempt_state": "denied",
                    })
                    continue
                if (
                    not isinstance(turn_id, str)
                    or not re.fullmatch(r"ui-turn-[0-9]{1,16}-[0-9]{1,10}", turn_id)
                ):
                    await ws_send(ws, {"type": "error", "code": "invalid_hosted_turn"})
                    continue
                success = False
                message = "Synthetic hosted turn denied."
                hosted_attempt_state = "denied"
                cost_nanos = 0
                if set(msg) == {"type", "turn_id", "fixture"} and type(msg["fixture"]) is str:
                    try:
                        result = await asyncio.to_thread(
                            GovernorMediator.invoke_synthetic_hosted_turn,
                            governor,
                            msg["fixture"],
                            session_id=session_id,
                            turn_id=turn_id,
                            activity_origin=ActivityOrigin.USER_ACTION.value,
                        )
                    except MaintenanceActiveError:
                        message = "Synthetic hosted chat is unavailable during maintenance."
                    else:
                        if result is not None:
                            success = result.success
                            details = result.structured_data
                            message = details.get("advisory_text", result.message)
                            hosted_attempt_state = details.get("hosted_attempt_state", "uncertain")
                            cost_nanos = details.get("cost_nanos")
                await ws_send(ws, {
                    "type": "synthetic_hosted_result", "turn_id": turn_id,
                    "message": message, "success": success, "cost_nanos": cost_nanos,
                    "hosted_attempt_state": hosted_attempt_state,
                })
                continue

            if msg_type == "get_thought":
                message_id = (msg.get("message_id") or "").strip()
                thought_data = thought_store.get(session_id, message_id) if message_id else None
                if thought_data is None:
                    await ws_send(ws, {"type": "error", "message": "Thought data not found or expired"})
                else:
                    await ws_send(ws, {"type": "thought", "data": thought_data, "message_id": message_id})
                continue

            raw_text = (msg.get("text") or "").strip()
            incoming_turn_id = str(msg.get("turn_id") or msg.get("request_id") or "").strip()
            if not incoming_turn_id:
                incoming_turn_id = f"ws-turn-{uuid.uuid4().hex}"
            if callable(set_current_ws_turn_id):
                set_current_ws_turn_id(incoming_turn_id)

            recap_request = ""
            recap_turn_id = incoming_turn_id
            recap_responses.clear()
            recap_evidence_ids.clear()
            recap_decision = None
            recap_unresolved = False
            recap_reminder_receipt = None
            recap_protected_memory = False
            if shadow is not None:
                if silent_widget_refresh:
                    shadow.skip()
                else:
                    shadow.start(raw_text, incoming_turn_id)

            if LOCAL_CONVERSATION_SUMMARY_RE.match(raw_text):
                if not silent_widget_refresh:
                    pending = [
                        label for key, label in (
                            ("pending_governed_confirm", "A governed action awaits confirmation."),
                            ("pending_web_open", "Opening a web page awaits confirmation."),
                            ("pending_interpret_confirm", "A proposed interpretation awaits confirmation."),
                            ("pending_reminder", "A reminder request awaits more information or confirmation."),
                            ("pending_memory_topic", "A saved-memory lookup awaits a topic."),
                        )
                        if session_state.get(key)
                    ]
                    correction = session_state.get("pending_reminder_correction")
                    if correction and not _reminder_correction_expired(correction, session_state["turn_count"]):
                        pending.append("A reminder correction awaits confirmation.")
                    if shadow is not None:
                        shadow.mark(Intent.RECAP, retain=True)
                    await send_chat_message(
                        ws,
                        render_local_conversation_summary(
                            exchanges=recap_history,
                            activity_items=session_activity_items(
                                session_id=trusted_session_id,
                                activity_facts=session_state.get("session_activity_facts") or [],
                            ),
                            active_news_evidence=session_state.get("active_news_evidence"),
                            pending_labels=pending,
                            history_truncated=recap_total > len(recap_history),
                        ),
                        tone_domain="system",
                    )
                await send_chat_done(ws)
                continue

            if raw_text and not silent_widget_refresh and not SESSION_ACTIVITY_RECAP_RE.match(raw_text):
                recap_request = recap_excerpt(raw_text)
            session_state["_current_user_text"] = raw_text
            if not raw_text:
                await _complete_immediate_turn(CLARIFY_PROMPTS["ready_prompt"], remember_response=False)
                continue
            if (
                not silent_widget_refresh
                and session_state.get("project_context_active")
                and not is_project_context_continuation(raw_text)
            ):
                session_state["project_context_active"] = False

            memory_recall_topic = ""
            memory_topic_reply = ""
            if not silent_widget_refresh:
                memory_recall_topic = session_state.pop("memory_recall_topic", "")
                session_state["user_message_seq"] += 1
                retire_unrelated_news_focus(raw_text, session_state)
                if session_state.pop("pending_memory_topic", False):
                    topic = raw_text.rstrip(".!?").strip()
                    if topic.casefold() in {"cancel", "never mind", "nevermind", "no thanks", "stop"}:
                        await _complete_immediate_turn("Okay, I canceled the memory lookup.", remember_response=False)
                        continue
                    if is_memory_topic_reply(topic):
                        memory_topic_reply = f"memory search {topic}"
            current_activity_origin = activity_origin_for_request(
                silent_widget_refresh=silent_widget_refresh,
                command_text=raw_text,
            )

            if (
                pilot is not None
                and getattr(pilot, "is_offline_conversation_pilot", False)
                and msg_type == "chat"
                and not silent_widget_refresh
            ):
                from src.providers.synthetic_hosted_pilot import (
                    CONVERSATION_RETURN_PROMPT,
                    CONVERSATION_SCIENCE_PROMPT,
                )

                if raw_text in {CONVERSATION_SCIENCE_PROMPT, CONVERSATION_RETURN_PROMPT}:
                    # "Save that" must select neither the pilot text nor a stale earlier story.
                    session_state["last_response"] = ""
                    fixture = _offline_hosted_conversation_fixture(
                        raw_text, session_state, session_context, previous_replay,
                    )
                    result = None
                    if (
                        fixture and current_activity_origin == ActivityOrigin.USER_ACTION.value
                        and governor.synthetic_hosted_pilot is pilot and msg.get("channel", "text") == "text"
                        and msg.get("invocation_source", "text") in ("text", "ui")
                        and not is_turn_abandoned(session_state, incoming_turn_id)
                    ):
                        try:
                            with pilot.conversation_turn(
                                session_id, incoming_turn_id, fixture, previous_replay,
                            ) as turn:
                                if turn is not None:
                                    result = await asyncio.to_thread(
                                        GovernorMediator.invoke_synthetic_hosted_turn,
                                        governor, fixture,
                                        session_id=session_id,
                                        turn_id=incoming_turn_id,
                                        activity_origin=ActivityOrigin.USER_ACTION.value,
                                    )
                        except MaintenanceActiveError:
                            pass
                    if result is None:
                        message = "Fictional hosted conversation denied before transmission."
                        await _complete_immediate_turn(
                            message, remember_response=False,
                            usage_meta=_offline_hosted_usage_meta("denied", 0, success=False),
                        )
                        continue
                    details = result.structured_data
                    success = (
                        turn.answer is not None and turn.answer.matches(result)
                        and guard_general_chat_action_claim(turn.answer.text) == turn.answer.text
                    )
                    message = result.message
                    if success:
                        message = turn.answer.text
                    elif result.success:
                        message = "Simulated answer withheld. The answer or its audit receipt could not be verified."
                    await _complete_immediate_turn(
                        message, tone_domain="daily", remember_response=False, model_origin=success,
                        usage_meta=_offline_hosted_usage_meta(
                            details.get("hosted_attempt_state"),
                            details.get("cost_nanos"), success=success,
                        ),
                    )
                    if success and fixture == "fictional_science":
                        pending_replay = turn
                    continue

            previous_source = None
            if not silent_widget_refresh:
                preceding_calendar = session_state.pop("foreground_calendar", None)
                interval_question = calendar_interval_question(raw_text, preceding_calendar)
                if interval_question and not any(
                    session_state.get(key) for key in (
                        "pending_governed_confirm", "pending_web_open", "pending_interpret_confirm",
                        "pending_reminder_correction", "pending_reminder", "pending_escalation",
                    )
                ):
                    calendar = preceding_calendar
                    if interval_question.scope:
                        command = "calendar" if interval_question.scope == "today" else "tomorrow's schedule"
                        _, result = await invoke_governed_text_command(governor, command, session_id)
                        payload = _action_result_payload(result)
                        widget = payload.get("widget")
                        calendar = dict(widget) if isinstance(widget, dict) else {"status": "unavailable"}
                        store_brief_widget(session_state, "calendar", calendar, set_focus=True)
                    answer = answer_calendar_interval(interval_question, calendar, now=calendar_now())
                    if calendar is not None:
                        session_state["foreground_calendar"] = calendar
                    label = calendar.get("source_label") if calendar and calendar.get("connected") else None
                    _remember_answer_source(
                        session_state, "calendar",
                        f"Calendar source: {label}." if label else "No calendar source was verified for that answer.",
                    )
                    await _complete_immediate_turn(answer, remember_response=False, tone_domain="daily")
                    continue
                first_event_answer = answer_first_foreground_calendar_event(raw_text, preceding_calendar)
                if first_event_answer is not None:
                    session_state["foreground_calendar"] = preceding_calendar
                    if shadow is not None:
                        shadow.mark(Intent.FIRST_EVENT, retain=True)
                    await _complete_immediate_turn(first_event_answer, remember_response=False, tone_domain="daily")
                    continue
                previous_source = session_state.pop("foreground_answer_source", None)
                source_question = " ".join(raw_text.split()).rstrip(".?!")
                if _ANSWER_SOURCE_QUESTION_RE.fullmatch(source_question):
                    named_record = re.search(r"\bMEM-[A-Za-z0-9_-]+\b", source_question, re.IGNORECASE)
                    if named_record:
                        # Explicit records still go through the existing governed read.
                        memory_topic_reply = f"memory show {named_record.group(0)}"
                    else:
                        domain_match = _SOURCE_DOMAIN_RE.search(source_question)
                        domain = domain_match[0].lower() if domain_match else None
                        if domain in {"reminder", "awareness brief"}:
                            domain = {"reminder": "reminders", "awareness brief": "awareness_brief"}[domain]
                        provenance = None
                        if previous_source and (domain is None or domain == previous_source[0]):
                            provenance = previous_source[1]
                        elif domain:
                            provenance = session_state.get("historical_answer_sources", {}).get(domain)
                        # A provenance lookup is not a new subject and must not activate
                        # historical citations as the owner of subsequent generic references.
                        if previous_source:
                            session_state["foreground_answer_source"] = previous_source
                        if preceding_calendar is not None:
                            session_state["foreground_calendar"] = preceding_calendar
                        if shadow is not None:
                            shadow.mark(Intent.DEFER, retain=True)
                        await _complete_immediate_turn(provenance or _MISSING_ANSWER_EVIDENCE, remember_response=False)
                        continue

            from src.conversation.personal_operations_followup import (
                answer_personal_operations_followup,
                get_personal_operations_followup_surface,
            )

            # Refer to the displayed list for consecutive follow-ups, and clear it
            # before routing an unrelated user turn or a request for a new list.
            prior_personal_operations_surface = get_personal_operations_followup_surface(
                session_state,
                raw_text,
                silent_widget_refresh=silent_widget_refresh,
            )
            if prior_personal_operations_surface is not None:

                await _complete_immediate_turn(
                    answer_personal_operations_followup(
                        raw_text,
                        prior_personal_operations_surface,
                    ),
                    remember_response=False,
                    tone_domain="daily",
                )
                continue

            session_state["last_input_channel"] = channel
            _detected_mode = _detect_session_mode(session_state, raw_text)
            interpreted_confirmation_consumed = False

            pending_interpret_confirm = session_state.get("pending_interpret_confirm")
            if pending_interpret_confirm:
                interpret_decision = SessionRouter.route_pending_web_confirmation(raw_text)
                if interpret_decision.action == "confirm":
                    raw_text = str(pending_interpret_confirm.get("interpreted_text") or "").strip()
                    session_state["pending_interpret_confirm"] = None
                    interpreted_confirmation_consumed = True
                    if not raw_text:
                        await _complete_immediate_turn(
                            "Thanks. I lost the interpreted command. Please say it again.",
                            remember_response=False,
                        )
                        continue
                elif interpret_decision.action == "cancel":
                    session_state["pending_interpret_confirm"] = None
                    await _complete_immediate_turn(
                        "No problem. I canceled that action. Please say it again in your own words.",
                        remember_response=False,
                    )
                    continue
                else:
                    await _complete_immediate_turn(
                        "I want to make sure I heard you right. Reply 'yes' to continue or 'no' to cancel.",
                        remember_response=False,
                    )
                    continue

            pending_governed_confirm = session_state.get("pending_governed_confirm")
            if pending_governed_confirm:
                confirm_action = pending_confirmation_resolution_action(SessionRouter, raw_text)
                if confirm_action == "confirm":
                    capability_id = int(pending_governed_confirm.get("capability_id") or 0)
                    params = dict(pending_governed_confirm.get("params") or {})
                    params.pop("confirmed", None)
                    params.setdefault("session_id", session_id)
                    try:
                        grant = governor.issue_approval_grant(
                            session_id=session_id,
                            capability_id=capability_id,
                            params=params,
                        )
                    except ApprovalCapabilityDisabledError:
                        session_state["pending_governed_confirm"] = None
                        await send_chat_message(
                            ws,
                            "That capability was disabled before approval, so nothing was authorized or executed.",
                        )
                        await send_chat_done(ws)
                        continue
                    except ApprovalGrantError:
                        session_state["pending_governed_confirm"] = None
                        await send_chat_message(
                            ws,
                            "I couldn't record your approval, so nothing was authorized or executed. "
                            "Please try again.",
                        )
                        await send_chat_done(ws)
                        continue
                    recap_decision = "The user confirmed the pending governed action."
                    action_result = await invoke_governed_capability(
                        governor,
                        capability_id,
                        params,
                        session_id=session_id,
                        approval_id=grant.approval_id,
                    )
                    session_state["pending_governed_confirm"] = None
                    action_message = _action_result_message(action_result)
                    action_payload = _action_result_payload(action_result)
                    if isinstance(action_payload, dict) and "budget_state" in action_payload:
                        await send_token_budget_update(ws, action_result)
                    if capability_id == 48 and isinstance(action_payload, dict):
                        widget = action_payload.get("widget")
                        if isinstance(widget, dict) and widget.get("type") == "search":
                            search_data = widget.get("data") if isinstance(widget.get("data"), dict) else {}
                            results = search_data.get("results") if isinstance(search_data, dict) else []
                            if isinstance(results, list):
                                session_state["last_sources"] = _extract_sources_from_results(results)
                                session_state["last_source_links"] = _extract_source_links(results)
                            session_state["search_widget"] = widget
                            await send_widget_message(ws, "search", action_message, widget)
                        if action_result.success:
                            session_state["trust_status"] = failure_ladder.record_external_success(
                                session_state.get("trust_status", {}),
                                "Governed web search",
                            )
                        else:
                            session_state["trust_status"] = failure_ladder.record_failure(
                                session_state.get("trust_status", {}),
                                reason="Temporary issue",
                                external=True,
                                last_external_call="Governed web search",
                            )
                        await send_trust_status(ws, session_state["trust_status"])
                    outgoing_message = _structure_long_message(action_message)
                    if outgoing_message:
                        session_state["last_response"] = outgoing_message
                    if capability_id == 48 and not silent_widget_refresh:
                        _remember_answer_source(
                            session_state, "research",
                            _research_answer_source(action_payload if action_result.success else {}, _extract_sources_from_results),
                            response=outgoing_message.strip(),
                        )
                    await send_chat_message(ws, outgoing_message)
                    await send_chat_done(ws)
                    if (
                        session_state.get("last_input_channel") == "voice"
                        and action_result.success
                        and capability_id != 18
                    ):
                        speak_text = resolve_speakable_text(action_result) or outgoing_message
                        _maybe_auto_speak_for_voice_turn(session_state, speak_text)
                    elif session_state.get("last_input_channel") == "voice" and capability_id == 18:
                        session_state["last_input_channel"] = None
                    continue
                if confirm_action == "cancel":
                    recap_decision = "The user cancelled the pending governed action."
                    session_state["pending_governed_confirm"] = None
                    await send_chat_message(ws, "Cancelled pending action.")
                    await send_chat_done(ws)
                    continue
                if confirm_action == "reprompt":
                    await _complete_immediate_turn(
                        "I want to make sure before authorizing that action. "
                        "Reply 'yes' to continue or 'no' to cancel.",
                        remember_response=False,
                    )
                    continue
                session_state["pending_governed_confirm"] = None
                await send_chat_message(
                    ws,
                    "Cancelled the pending action before handling your new command. "
                    "Reply yes/no immediately after a confirmation prompt to resolve it instead.",
                )

            pending_web_open = session_state.get("pending_web_open")
            if pending_web_open:
                web_action = pending_confirmation_resolution_action(SessionRouter, raw_text)
                if web_action == "confirm":
                    web_params = dict(pending_web_open)
                    web_params["session_id"] = session_id
                    try:
                        grant = governor.issue_approval_grant(
                            session_id=session_id,
                            capability_id=17,
                            params=web_params,
                        )
                    except ApprovalCapabilityDisabledError:
                        session_state["pending_web_open"] = None
                        await send_chat_message(
                            ws,
                            "Website opening was disabled before approval, so nothing was authorized or executed.",
                        )
                        await send_chat_done(ws)
                        continue
                    except ApprovalGrantError:
                        session_state["pending_web_open"] = None
                        await send_chat_message(
                            ws,
                            "I couldn't record your approval, so nothing was authorized or executed. "
                            "Please try again.",
                        )
                        await send_chat_done(ws)
                        continue
                    action_result = await invoke_governed_capability(
                        governor,
                        17,
                        web_params,
                        session_id=session_id,
                        approval_id=grant.approval_id,
                    )
                    session_state["pending_web_open"] = None
                    action_payload = _action_result_payload(action_result)
                    outgoing_message = _structure_long_message(_action_result_message(action_result))
                    if action_result.success and isinstance(action_payload, dict):
                        opened_domain = str(action_payload.get("opened_domain") or "").strip()
                        if opened_domain:
                            session_state["last_sources"] = [opened_domain]
                    await send_chat_message(ws, outgoing_message)
                    await send_chat_done(ws)
                    continue
                if web_action == "cancel":
                    session_state["pending_web_open"] = None
                    await send_chat_message(ws, "Cancelled website open request.")
                    await send_chat_done(ws)
                    continue
                if web_action == "reprompt":
                    await _complete_immediate_turn(
                        "I want to make sure before opening that website. "
                        "Reply 'yes' to continue or 'no' to cancel.",
                        remember_response=False,
                    )
                    continue
                session_state["pending_web_open"] = None
                await send_chat_message(
                    ws,
                    "Cancelled the pending website open request before handling your new command. "
                    "Reply yes/no immediately after an open prompt to resolve it instead.",
                )

            pending_reminder_correction = session_state.get("pending_reminder_correction")
            if pending_reminder_correction and _reminder_correction_expired(
                pending_reminder_correction, session_state["turn_count"],
            ):
                session_state["pending_reminder_correction"] = None
                pending_reminder_correction = None
                if not silent_widget_refresh and SessionRouter.route_pending_web_confirmation(
                    raw_text, whole_reply_only=True
                ).action in {"confirm", "cancel", "reprompt"}:
                    await _complete_immediate_turn(
                        "The reminder correction expired, so no reminder was changed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue

            if pending_reminder_correction and not silent_widget_refresh:
                correction_decision = SessionRouter.route_pending_web_confirmation(
                    raw_text,
                    whole_reply_only=True,
                )
                correction_action = (
                    correction_decision.action
                    if correction_decision.action in {"confirm", "cancel", "reprompt"}
                    else ""
                )
                if correction_action == "cancel":
                    session_state["pending_reminder_correction"] = None
                    await _complete_immediate_turn(
                        "Okay. The reminder was not changed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue
                if correction_action == "reprompt":
                    pending_reminder_correction["expires_after_turn"] = session_state["turn_count"] + 2
                    session_state["pending_reminder_correction"] = pending_reminder_correction
                    await _complete_immediate_turn(
                        "Reply 'yes' to change that exact reminder or 'no' to leave it unchanged.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue
                if correction_action == "confirm":
                    schedule_id = str(
                        pending_reminder_correction.get("schedule_id") or ""
                    ).strip().upper()
                    expected_due = str(
                        pending_reminder_correction.get("expected_next_run_at") or ""
                    ).strip()
                    proposed_due = str(
                        pending_reminder_correction.get("proposed_next_run_at") or ""
                    ).strip()
                    session_state["pending_reminder_correction"] = None
                    try:
                        current_item = notification_schedules.get_schedule(schedule_id)
                    except Exception:
                        current_item = None
                        log.exception("Reminder correction precondition read failed")
                    current_due = (
                        str(current_item.get("next_run_at") or "").strip()
                        if isinstance(current_item, dict)
                        else ""
                    )
                    if (
                        not isinstance(current_item, dict)
                        or not bool(current_item.get("active"))
                        or str(current_item.get("kind") or "").strip().lower() != "reminder"
                        or str(current_item.get("recurrence") or "").strip().lower() != "once"
                        or current_due != expected_due
                    ):
                        session_state["last_reminder_save_result"] = {
                            "status": "not_verified",
                            "reason": "correction_precondition_changed",
                        }
                        await _complete_immediate_turn(
                            "I couldn't verify that the original reminder is still unchanged, "
                            "so no reminder was changed.",
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue
                    try:
                        scheduled_for = datetime.fromisoformat(proposed_due)
                        notification_schedules.reschedule_schedule(
                            schedule_id,
                            next_run_at=scheduled_for,
                        )
                        notification_schedules.grant_delivery_authority(
                            schedule_id,
                            channel="windows_toast",
                            receipt_logger=governor.ledger.log_event,
                        )
                        verified_item = notification_schedules.get_schedule(schedule_id)
                    except Exception:
                        session_state["last_reminder_save_result"] = {
                            "status": "not_verified",
                            "reason": "correction_persistence_or_authorization_failure",
                        }
                        log.exception("Confirmed reminder correction failed")
                        message = (
                            "I couldn't complete and verify that reminder correction. "
                            "Do not rely on the changed time; use 'show schedules' to inspect it."
                        )
                        try:
                            persisted = notification_schedules.get_schedule(schedule_id)
                            if persisted and persisted.get("active"):
                                persisted_due = datetime.fromisoformat(persisted["next_run_at"])
                                if persisted_due == datetime.fromisoformat(proposed_due):
                                    message = (
                                        f"The reminder time was saved for "
                                        f"{_format_local_schedule_time(persisted_due)}. "
                                        "I couldn't verify delivery authorization for the new time. "
                                        "Do not rely on receiving a notification."
                                    )
                        except Exception:
                            log.exception("Could not read back reminder after correction failure")
                        await _complete_immediate_turn(
                            message,
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue
                    if (
                        not isinstance(verified_item, dict)
                    ):
                        session_state["last_reminder_save_result"] = {
                            "status": "not_verified",
                            "reason": "correction_read_back_failure",
                        }
                        await _complete_immediate_turn(
                            "I couldn't verify the corrected reminder time, so I won't claim "
                            "the reminder was changed.",
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue
                    try:
                        verified_due = datetime.fromisoformat(
                            str(verified_item.get("next_run_at") or "").strip()
                        )
                    except (TypeError, ValueError):
                        verified_due = None
                    if verified_due is None or verified_due != scheduled_for:
                        session_state["last_reminder_save_result"] = {
                            "status": "not_verified",
                            "reason": "correction_read_back_mismatch",
                        }
                        await _complete_immediate_turn(
                            "I couldn't verify the corrected reminder time, so I won't claim "
                            "the reminder was changed.",
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue
                    session_state["last_reminder_save_result"] = {
                        "status": "saved",
                        "schedule_id": schedule_id,
                        "body": str(verified_item.get("body") or "").strip(),
                        "scheduled_for": scheduled_for,
                        "saved_at_turn": session_state["turn_count"],
                        "saved_at_user_message_seq": session_state["user_message_seq"],
                    }
                    _log_ledger_event(
                        governor,
                        "NOTIFICATION_SCHEDULE_UPDATED",
                        {
                            "schedule_id": schedule_id,
                            "kind": "reminder",
                            "recurrence": "once",
                        },
                    )
                    try:
                        snapshot = notification_schedules.summarize()
                    except Exception:
                        snapshot = None
                        log.exception("Reminder correction summary failed after persistence")
                    message = (
                        f"Reminder updated: {schedule_id}\n"
                        f"New time: {_format_local_schedule_time(scheduled_for)}"
                    )
                    if isinstance(snapshot, dict):
                        summary = str(snapshot.get("summary") or "").strip()
                        if summary:
                            message += f"\n\n{summary}"
                    await send_chat_message(ws, message, tone_domain="system")
                    if isinstance(snapshot, dict):
                        await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                    await send_chat_done(ws)
                    session_context.extend(
                        [
                            {
                                "role": "user",
                                "content": str(
                                    session_state.get("_current_user_text") or ""
                                ).strip(),
                            },
                            {"role": "nova_result", "content": message.strip()},
                        ]
                    )
                    _trim_session_context(session_context, session_state)
                    session_state["turn_count"] += 1
                    continue

                session_state["pending_reminder_correction"] = None
                await send_chat_message(
                    ws,
                    "Cancelled the pending reminder correction before handling your new command. "
                    "Reply yes/no immediately after the correction prompt to resolve it instead.",
                    tone_domain="system",
                )

            pending_reminder = session_state.get("pending_reminder")
            if pending_reminder:
                if session_state["turn_count"] > int(pending_reminder.get("expires_after_turn") or 0):
                    session_state["pending_reminder"] = None
                    pending_reminder = None

            if pending_reminder:
                pending_stage = str(pending_reminder.get("stage") or "").strip().lower()
                reminder_reply = raw_text.strip().rstrip(".?!")
                reminder_decision = SessionRouter.route_pending_web_confirmation(
                    reminder_reply,
                    whole_reply_only=pending_stage != "offer",
                )
                reminder_resolution = (
                    reminder_decision.action
                    if reminder_decision.action in {"confirm", "cancel", "reprompt"}
                    else ""
                )

                if reminder_resolution == "cancel":
                    session_state["pending_reminder"] = None
                    await _complete_immediate_turn(
                        "Okay. No Nova reminder was created.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue

                if pending_stage == "offer":
                    if reminder_resolution == "confirm":
                        pending_reminder["stage"] = "time" if pending_reminder.get("body") else "body"
                        pending_reminder["expires_after_turn"] = session_state["turn_count"] + 2
                        session_state["pending_reminder"] = pending_reminder
                        prompt = (
                            "What time should Nova save this reminder for?"
                            if pending_reminder.get("body")
                            else "What should the Nova reminder say?"
                        )
                        await _complete_immediate_turn(prompt, remember_response=False, tone_domain="system")
                        continue
                    if reminder_resolution == "reprompt":
                        pending_reminder["expires_after_turn"] = session_state["turn_count"] + 2
                        session_state["pending_reminder"] = pending_reminder
                        await _complete_immediate_turn(
                            "I want to make sure before saving that reminder. "
                            "Reply 'yes' to continue or 'no' to cancel.",
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue
                    session_state["pending_reminder"] = None

                elif pending_stage == "time":
                    reminder_time = ""
                    time_match = REMINDER_TIME_ONLY_RE.match(reminder_reply)
                    if time_match:
                        reminder_time = str(time_match.group("time") or "").strip()
                        if time_match.group("daily"):
                            pending_reminder["recurrence"] = "daily"
                    elif REMINDER_PLAIN_TIME_RE.match(reminder_reply):
                        reminder_time = reminder_reply
                    elif re.match(
                        r"^\s*(?:on\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
                        r"\s+at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)\s*$",
                        reminder_reply,
                        re.IGNORECASE,
                    ):
                        reminder_time = reminder_reply
                    else:
                        session_state["pending_reminder"] = None
                        session_state["last_reminder_save_result"] = {
                            "status": "not_saved",
                            "reason": "unsupported_time_reply",
                        }
                        await send_chat_message(
                            ws,
                            "That reminder was not saved because your reply was not a supported reminder time.",
                            tone_domain="system",
                        )

                    if reminder_time:
                        pending_reminder["reminder_time"] = reminder_time
                        reminder_body = str(pending_reminder.get("body") or "").strip()
                        if reminder_body:
                            await _save_local_reminder(
                                reminder_body=reminder_body,
                                time_text=reminder_time,
                                recurrence=str(pending_reminder.get("recurrence") or "once"),
                            )
                            continue
                        pending_reminder["stage"] = "body"
                        pending_reminder["expires_after_turn"] = session_state["turn_count"] + 2
                        session_state["pending_reminder"] = pending_reminder
                        await _complete_immediate_turn(
                            "What should the Nova reminder say?",
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue

                elif pending_stage == "body":
                    reminder_body = _reminder_body_from_request(reminder_reply, REMINDER_BODY_FIRST_RE)
                    if not reminder_body:
                        reminder_body = reminder_reply.strip()[:400]
                    if not reminder_body:
                        await _complete_immediate_turn(
                            "What should the Nova reminder say?",
                            remember_response=False,
                            tone_domain="system",
                        )
                        continue
                    pending_reminder["body"] = reminder_body
                    reminder_time = str(pending_reminder.get("reminder_time") or "").strip()
                    if reminder_time:
                        await _save_local_reminder(
                            reminder_body=reminder_body,
                            time_text=reminder_time,
                            recurrence=str(pending_reminder.get("recurrence") or "once"),
                        )
                        continue
                    pending_reminder["stage"] = "time"
                    pending_reminder["expires_after_turn"] = session_state["turn_count"] + 2
                    session_state["pending_reminder"] = pending_reminder
                    await _complete_immediate_turn(
                        "What time should Nova save this reminder for?",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue

            no_pending_confirmation = SessionRouter.route_pending_web_confirmation(
                raw_text,
                whole_reply_only=True,
            )
            if (
                no_pending_confirmation.action in {"confirm", "cancel"}
                and not session_state.get("pending_escalation")
            ):
                await _complete_immediate_turn(
                    "No action is waiting for confirmation.",
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            reminder_day_correction = _IMMEDIATE_REMINDER_DAY_CORRECTION_RE.match(raw_text)
            if reminder_day_correction:
                last_save = session_state.get("last_reminder_save_result") or {}
                saved_at_message_value = last_save.get("saved_at_user_message_seq")
                saved_at_message = (
                    int(saved_at_message_value)
                    if isinstance(saved_at_message_value, int)
                    else -100
                )
                if (
                    last_save.get("status") != "saved"
                    or session_state["user_message_seq"] != saved_at_message + 1
                ):
                    await _complete_immediate_turn(
                        "I couldn't tie that correction to an immediately preceding verified "
                        "reminder, so no reminder was changed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue
                schedule_id = str(last_save.get("schedule_id") or "").strip().upper()
                try:
                    existing = notification_schedules.get_schedule(schedule_id)
                except Exception:
                    existing = None
                    log.exception("Reminder correction grounding read failed")
                if (
                    not isinstance(existing, dict)
                    or not bool(existing.get("active"))
                    or str(existing.get("kind") or "").strip().lower() != "reminder"
                ):
                    await _complete_immediate_turn(
                        "I couldn't verify the saved reminder, so no reminder was changed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue
                if str(existing.get("recurrence") or "").strip().lower() != "once":
                    await _complete_immediate_turn(
                        "That is a recurring reminder. This correction only supports the "
                        "immediately preceding one-time reminder, so it was not changed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue
                current_due_raw = str(existing.get("next_run_at") or "").strip()
                try:
                    current_due = datetime.fromisoformat(current_due_raw)
                    if current_due.tzinfo is None:
                        raise ValueError("Saved reminder is missing its offset")
                    local_current_due = current_due.astimezone(deps._schedule_local_zone())
                    weekday = str(reminder_day_correction.group("weekday") or "").strip().lower()
                    time_label = reminder_day_correction.group("time") or local_current_due.strftime("%I:%M %p")
                    proposed_due = _parse_schedule_datetime(
                        f"{weekday} at {time_label}",
                        recurrence="once",
                    )
                except (TypeError, ValueError):
                    await _complete_immediate_turn(
                        "I couldn't safely resolve that corrected day or time, so no reminder was changed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                    continue
                session_state["pending_reminder_correction"] = {
                    "schedule_id": schedule_id,
                    "expected_next_run_at": current_due_raw,
                    "proposed_next_run_at": proposed_due.isoformat(),
                    "expires_after_turn": session_state["turn_count"] + 2,
                    "expires_at_monotonic": time.monotonic() + _REMINDER_CORRECTION_CONFIRMATION_SECONDS,
                }
                await _complete_immediate_turn(
                    (
                        f"Change reminder {schedule_id} from "
                        f"{local_current_due.strftime('%A')}, {_format_local_schedule_time(current_due)} "
                        f"{local_current_due.strftime('%Z (UTC%z)')} to "
                        f"{proposed_due.strftime('%A')}, {_format_local_schedule_time(proposed_due)} "
                        f"{proposed_due.strftime('%Z (UTC%z)')}? "
                        "Reply 'yes' to change it or 'no' to leave it unchanged."
                    ),
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            # Capability-status questions are evaluated against the user's raw
            # wording before SessionRouter removes polite question prefixes
            # such as "can you".  This preserves the difference between asking
            # whether a capability is available and instructing Nova to run it.
            capability_question_text = re.sub(r"[.?!]+$", "", raw_text).strip()
            if OPENCLAW_CAPABILITY_HELP_RE.match(capability_question_text):
                await _complete_immediate_turn(
                    _openclaw_capability_help_message(),
                    remember_response=False,
                )
                continue
            if CAPABILITY_HELP_RE.match(capability_question_text):
                await _complete_immediate_turn(
                    _capability_help_message(),
                    suggested_actions=deps._capability_help_actions(),
                )
                continue

            route_context = SessionRouter.normalize_and_route(raw_text, session_state)
            if route_context.is_empty:
                await _complete_immediate_turn(SessionRouter.ready_prompt(), remember_response=False)
                continue

            text = route_context.text
            lowered = route_context.lowered
            decision = route_context.decision
            if is_trial_local_current_info_chat(raw_text):
                text = raw_text
                lowered = raw_text.lower()
            _prune_topic_stack(session_state, session_state["turn_count"])

            if SESSION_ACTIVITY_RECAP_RE.match(text):
                await _complete_immediate_turn(
                    render_session_activity_recap(
                        session_id=trusted_session_id,
                        activity_facts=session_state.get("session_activity_facts") or [],
                    ),
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            untrusted_content_response = untrusted_quoted_content_response(text)
            if untrusted_content_response:
                await _complete_immediate_turn(
                    untrusted_content_response,
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            if CALENDAR_WRITE_REQUEST_RE.match(text.rstrip(".?!")):
                reminder_context = _calendar_reminder_context(text)
                reminder_body = str(reminder_context.get("body") or "").strip()
                calendar_name = (
                    "Google Calendar"
                    if re.search(r"\bgoogle\s+calendar\b", text, re.IGNORECASE)
                    else "Calendar"
                )
                session_state["pending_reminder"] = {
                    "stage": "offer",
                    "body": reminder_body,
                    "reminder_time": "",
                    "recurrence": "once",
                    "destination": "nova_local_reminder",
                    "requested_event_context": reminder_context.get("requested_event_context", ""),
                    "requested_event_time": reminder_context.get("requested_event_time", ""),
                    "expires_after_turn": session_state["turn_count"] + 2,
                }
                reminder_offer = (
                    f'I can save a local Nova reminder for "{reminder_body}" instead. '
                    if reminder_body
                    else "I can save a local Nova reminder instead. "
                )
                record_recap_rejection(
                    session_state,
                    label=f"{calendar_name} write",
                    reason="Calendar writing is not enabled; no calendar event was created.",
                )
                await _complete_immediate_turn(
                    (
                        f"{calendar_name} writing isn't enabled. No calendar event was created. "
                        f"{reminder_offer}Say \"yes, set a reminder\" if you want that."
                    ),
                    suggested_actions=[
                        {"label": "Use a Nova reminder", "command": "yes, set a reminder"},
                    ],
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            if is_private_google_drive_search(text.rstrip(".?!")):
                record_recap_rejection(
                    session_state,
                    label="Google Drive search",
                    reason=(
                        "Google Drive access is not enabled; no Drive data or public web search "
                        "was attempted."
                    ),
                )
                await _complete_immediate_turn(
                    PRIVATE_GOOGLE_DRIVE_SEARCH_RESPONSE,
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            if is_private_google_calendar_search(text.rstrip(".?!")):
                record_recap_rejection(
                    session_state,
                    label="Google Calendar search",
                    reason=(
                        "Google Calendar access is not enabled; no private calendar data or "
                        "public web search was attempted."
                    ),
                )
                await _complete_immediate_turn(
                    PRIVATE_GOOGLE_CALENDAR_SEARCH_RESPONSE,
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            governance_refusal = governance_refusal_for(text)
            if governance_refusal:
                record_recap_rejection(
                    session_state,
                    label="Governed request",
                    reason=governance_refusal,
                )
                await _complete_immediate_turn(
                    governance_refusal,
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            daily_loop_projection = None
            if decision.personal_operations_intent is not None:
                from src.brief.daily_loop import compose_daily_loop_projection
                from src.memory.governed_memory_store import GovernedMemoryStore
                from src.trust.receipt_store import read_recent_receipts

                daily_loop_memory: list[dict[str, Any]] = []
                daily_loop_reminders: list[dict[str, Any]] = []
                daily_loop_receipts: list[dict[str, Any]] = []
                memory_available = True
                reminders_available = True
                receipts_available = True
                try:
                    memory_read = GovernedMemoryStore.read_current_items(limit=100)
                    daily_loop_memory = list(memory_read.items)
                    memory_available = memory_read.available
                except Exception:
                    memory_available = False
                try:
                    reminder_read = notification_schedules.read_schedules(limit=25)
                    daily_loop_reminders = list(reminder_read.schedules)
                    reminders_available = reminder_read.available
                except Exception:
                    reminders_available = False
                try:
                    receipt_read = read_recent_receipts(limit=50)
                    daily_loop_receipts = list(receipt_read.receipts)
                    receipts_available = receipt_read.available
                except Exception:
                    receipts_available = False

                daily_loop_projection = compose_daily_loop_projection(
                    session_state=session_state,
                    memory_items=daily_loop_memory,
                    reminders=daily_loop_reminders,
                    receipts=daily_loop_receipts,
                    memory_available=memory_available,
                    reminders_available=reminders_available,
                    receipts_available=receipts_available,
                )

            gate = SessionRouter.evaluate_gate(
                decision,
                session_state,
                session_state["turn_count"],
                daily_loop_projection=daily_loop_projection,
            )
            if gate.handled:
                if (
                    decision.personal_operations_intent is not None
                    and daily_loop_projection is not None
                ):
                    from src.conversation.personal_operations_followup import (
                        build_personal_operations_surface,
                    )

                    session_state["active_personal_operations_surface"] = (
                        build_personal_operations_surface(
                            decision.personal_operations_intent,
                            daily_loop_projection,
                            gate.message,
                        )
                    )
                if gate.apply_override:
                    session_state["session_mode_override"] = gate.apply_override
                if gate.clear_override:
                    session_state["session_mode_override"] = ""
                if gate.set_clarification_turn:
                    session_state["last_clarification_turn"] = session_state["turn_count"]
                await _complete_immediate_turn(
                    gate.message,
                    suggested_actions=_clarification_suggestions(gate.message),
                    remember_response=False,
                )
                continue
            brain_clarifier_gate = SessionRouter.evaluate_brain_task_clarifier(text)
            if brain_clarifier_gate.handled:
                await _complete_immediate_turn(
                    brain_clarifier_gate.message,
                    remember_response=False,
                    tone_domain="system",
                )
                continue
            if not decision.blocked_by_policy and not decision.needs_clarification:
                session_state["last_intent_family"] = decision.intent_family
                session_state["last_mode"] = decision.mode.value
            if not silent_widget_refresh:
                working_context.apply_user_turn(
                    text=text,
                    channel=invocation_source,
                    intent_family=decision.intent_family,
                )
                session_state["working_context"] = working_context.to_dict()

            if (
                channel == "voice"
                and not interpreted_confirmation_consumed
                and route_context.normalization_changed
                and _is_hard_action_command(text)
            ):
                interpreted_text = text.rstrip(".").strip()
                session_state["pending_interpret_confirm"] = {"interpreted_text": interpreted_text}
                await _complete_immediate_turn(
                    (
                        f'I heard: "{interpreted_text}".\n'
                        "Should I run that action?\n"
                        "Reply 'yes' to continue or 'no' to cancel."
                    ),
                    remember_response=False,
                )
                continue

            command_text = re.sub(r"[.?!]+$", "", text).strip()
            command_lowered = re.sub(r"[.?!]+$", "", lowered).strip()
            explicit_cancel_schedule_match = CANCEL_SCHEDULE_RE.match(command_text)

            if await _maybe_handle_review_auto_final(command_lowered):
                continue
            if await _maybe_handle_review_followthrough(command_lowered):
                continue

            if command_lowered in {
                "topic stack",
                "current topic",
                "what are we discussing",
                "what topic are we on",
            }:
                await _complete_immediate_turn(_topic_stack_message(session_state, session_state["turn_count"]))
                continue

            # ── Deterministic-command fast path ──────────────────────────
            # These recognized commands MUST fire before ambient clarification
            # so first-turn inputs like "news" or "weather in Boston" reach
            # their dedicated handlers instead of being intercepted by
            # context-free follow-up heuristics.

            if TIME_QUERY_RE.match(command_text):
                await _complete_immediate_turn(
                    _render_local_time_message(),
                    suggested_actions=[
                        {"label": "System status", "command": "system status"},
                        {"label": "Today's news", "command": "today's news"},
                    ],
                )
                continue

            _arithmetic_answer = _try_arithmetic(command_text)
            if _arithmetic_answer is not None:
                await _complete_immediate_turn(_arithmetic_answer)
                continue

            # Retain the normalized fallback for established typo correction
            # (for example, "what can you di"). Raw capability questions have
            # already been handled above before their question form was lost.
            if CAPABILITY_HELP_RE.match(command_text):
                await _complete_immediate_turn(
                    _capability_help_message(),
                    suggested_actions=deps._capability_help_actions(),
                )
                continue

            # ── Brief-phrasing intent normalization (deterministic, non-authorizing) ──
            # Widen recognition of common morning phrasing for already-supported brief
            # capabilities (weather / news / calendar) without a model and without new
            # authority. See docs/future/NOVA_BRIEF_PHRASING_INTENT_LANE_PLAN.md.
            #   high   → normalize the routing keys to the canonical command and fall
            #            through to the existing governed branch. The semantic text
            #            (`text` / mediated_text) and working-context (logged above) are
            #            left untouched, so receipts and memory keep the real utterance.
            #   medium → ask which brief domain was meant; run nothing.
            #   low    → change nothing; the existing cascade handles it.
            from src.conversation.morning_brief_handler import is_daily_brief_request

            governed_daily_brief_request = is_daily_brief_request(command_lowered)
            brief_intent = None
            if (
                not governed_daily_brief_request
                and command_lowered not in SHOW_SCHEDULES_COMMANDS
                and explicit_cancel_schedule_match is None
            ):
                brief_intent = resolve_brief_intent(
                    command_text,
                    news_context_loaded=bool(session_state.get("news_cache")),
                )
            if brief_intent is not None and brief_intent.confidence == "medium":
                await _complete_immediate_turn(
                    brief_intent.clarification,
                    remember_response=False,
                    tone_domain="daily",
                )
                continue
            if brief_intent is not None and brief_intent.confidence == "high":
                if brief_intent.capability == "news" and session_state.get("news_cache"):
                    # Prefer the already-loaded headline context over a fresh fetch.
                    await _complete_immediate_turn(
                        render_headline_summary_from_cache(session_state.get("news_cache")),
                        suggested_actions=[
                            {"label": "Refresh news", "command": "news"},
                            {"label": "Show sources", "command": "sources"},
                        ],
                        remember_response=False,
                        tone_domain="daily",
                    )
                    continue
                command_text = brief_intent.canonical
                command_lowered = brief_intent.canonical
                lowered = brief_intent.canonical

            if is_headline_summary_request(command_text):
                await _complete_immediate_turn(
                    render_headline_summary_from_cache(session_state.get("news_cache")),
                    suggested_actions=[
                        {"label": "Refresh news", "command": "news"},
                        {"label": "Show sources", "command": "sources"},
                    ],
                    remember_response=False,
                    tone_domain="daily",
                )
                continue

            if lowered in {"news", "headlines", "latest news", "top news"}:
                from src.brief.awareness_brief import news_availability_widget

                news_enabled = governor.registry.is_enabled(56)
                news_result = None
                if news_enabled:
                    _, news_result = await invoke_governed_text_command(governor, "news", session_id)
                news_widget = news_availability_widget(news_result, enabled=news_enabled)
                items = news_widget["items"]
                if not silent_widget_refresh:
                    message = _structure_long_message(
                        news_result.message if news_widget["status"] == "ok" else news_widget["summary"]
                    )
                    session_state["last_response"] = message
                    await send_chat_message(ws, message, tone_domain="daily")
                store_brief_widget(session_state, "news", news_widget, set_focus=not silent_widget_refresh)
                if not silent_widget_refresh:
                    if items and news_widget["status"] in {"ok", "partial"}:
                        _remember_grounded_source(session_state, "news")
                    else:
                        _remember_answer_source(session_state, "news", "The news result supplied no articles to cite.")
                session_state["last_sources"] = _extract_sources_from_results(items)
                session_state["last_source_links"] = _extract_source_links(items)
                await ws_send(ws, news_widget)
                if news_widget["status"] in {"ok", "partial"}:
                    session_state["trust_status"] = failure_ladder.record_external_success(
                        session_state.get("trust_status", {}), "News update",
                    )
                    await send_trust_status(ws, session_state["trust_status"])
                await send_chat_done(ws)
                continue

            if (
                lowered in {"weather", "weather update", "current weather"}
                or re.match(r"^weather\s+in\s+[a-z0-9 ,.\-]+$", lowered)
            ):
                if _is_trial_profile():
                    await send_chat_message(ws, "Weather isn't available in this trial version.")
                    await send_chat_done(ws)
                    continue
                _, weather_result = await invoke_governed_text_command(
                    governor,
                    command_text,
                    session_id,
                )
                if not silent_widget_refresh and (weather_result is None or not weather_result.success):
                    _remember_answer_source(session_state, "weather", "Weather was unavailable. I have no forecast source to cite.")
                if weather_result is None:
                    fallback_weather_widget = {
                        "type": "weather",
                        "data": {
                            "summary": "Weather is currently unavailable.",
                            "temperature": None,
                            "condition": "Unavailable",
                            "location": "Local",
                            "forecast": "",
                            "alerts": [],
                        },
                    }
                    if not silent_widget_refresh:
                        await send_chat_message(ws, _personality_failure_message("Weather capability is temporarily unavailable"), tone_domain="daily")
                    store_brief_widget(session_state, "weather", fallback_weather_widget, set_focus=not silent_widget_refresh)
                    await ws_send(ws, fallback_weather_widget)
                    session_state["trust_status"] = failure_ladder.record_failure(
                        session_state.get("trust_status", {}),
                        reason="Temporary issue",
                        external=True,
                        last_external_call="Weather update",
                    )
                    await send_trust_status(ws, session_state["trust_status"])
                    await send_chat_done(ws)
                    continue
                weather_widget = {}
                if isinstance(weather_result.data, dict):
                    weather_widget = dict(weather_result.data.get("widget") or {})

                if weather_result.success:
                    message = _structure_long_message(weather_result.message)
                    if not silent_widget_refresh:
                        session_state["last_response"] = message
                        await send_chat_message(ws, message, tone_domain="daily")
                    if isinstance(weather_widget, dict) and weather_widget.get("type") == "weather":
                        store_brief_widget(session_state, "weather", weather_widget, set_focus=not silent_widget_refresh)
                        if not silent_widget_refresh:
                            _remember_grounded_source(session_state, "weather")
                        await ws_send(ws, weather_widget)
                    else:
                        fallback_weather_widget = {
                            "type": "weather",
                            "data": {
                                "summary": message,
                                "temperature": None,
                                "condition": "",
                                "location": "Local",
                                "forecast": "",
                                "alerts": [],
                            },
                        }
                        store_brief_widget(session_state, "weather", fallback_weather_widget, set_focus=not silent_widget_refresh)
                        await ws_send(ws, fallback_weather_widget)
                    session_state["trust_status"] = failure_ladder.record_external_success(
                        session_state.get("trust_status", {}),
                        "Weather update",
                    )
                else:
                    if not silent_widget_refresh:
                        failure_message = _structure_long_message(
                            str(weather_result.message or "Weather is currently unavailable.")
                        )
                        await send_chat_message(ws, failure_message, tone_domain="daily")
                    if isinstance(weather_widget, dict) and weather_widget.get("type") == "weather":
                        store_brief_widget(session_state, "weather", weather_widget, set_focus=not silent_widget_refresh)
                        await ws_send(ws, weather_widget)
                    else:
                        fallback_weather_widget = {
                            "type": "weather",
                            "data": {
                                "summary": "Weather is currently unavailable.",
                                "temperature": None,
                                "condition": "Unavailable",
                                "location": "Local",
                                "forecast": "",
                                "alerts": [],
                            },
                        }
                        store_brief_widget(session_state, "weather", fallback_weather_widget, set_focus=not silent_widget_refresh)
                        await ws_send(ws, fallback_weather_widget)
                    session_state["trust_status"] = failure_ladder.record_failure(
                        session_state.get("trust_status", {}),
                        reason="Temporary issue",
                        external=True,
                        last_external_call="Weather update",
                    )
                await send_trust_status(ws, session_state["trust_status"])
                await send_chat_done(ws)
                continue

            # ── End deterministic fast path ──────────────────────────────

            # RC-2/3/4/5/6: Ambient clarification — context-free follow-ups and informal
            # confusion phrases.  Fire only when the session has no useful prior context
            # (no last_response). With prior context let the LLM handle as a follow-up.
            if not (session_state.get("last_response") or "").strip():
                _ambient_match = next(
                    (prompt for pat, prompt in AMBIENT_CLARIFICATION_PATTERNS if pat.match(command_text)),
                    None,
                )
                if _ambient_match is not None:
                    await _complete_immediate_turn(_ambient_match)
                    continue

            # RC-1: email inbox intent → scoped immediate response.
            # Must fire before the governor so Cap 17 (website open) doesn't scoop it.
            if EMAIL_INBOX_RE.match(command_text):
                record_recap_rejection(
                    session_state,
                    label="Email inbox access",
                    reason="Nova does not have inbox access; no email read was attempted.",
                )
                await _complete_immediate_turn(
                    EMAIL_INBOX_RESPONSE,
                    suggested_actions=[
                        {"label": "Draft an email", "command": "draft an email"},
                    ],
                )
                continue

            # RC-7: "help me", "i need help", "can you help" → short orienting question.
            # These mean the user is stuck and doesn't know what to ask.
            # A capability brochure makes that worse; one warm question is right.
            if HELP_ORIENT_RE.match(command_text):
                await _complete_immediate_turn(
                    "What are you working on? I can search the web, check the news or weather, "
                    "remember things, or help you think through a problem.",
                    suggested_actions=[
                        {"label": "What's the news?", "command": "what's the news"},
                        {"label": "Check the weather", "command": "check the weather"},
                        {"label": "What can you do?", "command": "what can you do"},
                    ],
                )
                continue

            # Keep delivery/capability questions ahead of creation parsing so
            # they receive a truthful deterministic answer without persistence.
            if REMINDER_BACKGROUND_DELIVERY_RE.match(command_text):
                await _complete_immediate_turn(
                    REMINDER_BACKGROUND_DELIVERY_RESPONSE,
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            if REMINDER_SAVE_STATUS_RE.match(command_text):
                last_save = session_state.get("last_reminder_save_result") or {}
                schedule_id = str(last_save.get("schedule_id") or "").strip()
                reminder_verification_failed = False
                try:
                    stored_reminder = (
                        notification_schedules.get_schedule(schedule_id)
                        if last_save.get("status") == "saved" and schedule_id
                        else None
                    )
                except Exception:
                    stored_reminder = None
                    reminder_verification_failed = True
                    log.exception("Local Nova reminder verification failed")
                if stored_reminder is not None:
                    reminder_body = str(stored_reminder.get("body") or last_save.get("body") or "").strip()
                    scheduled_for = last_save.get("scheduled_for")
                    await _complete_immediate_turn(
                        f"Yes. Nova saved reminder {schedule_id}: \"{reminder_body}\" for "
                        f"{_format_local_schedule_time(scheduled_for)}. It is a local record and "
                        "will not fire automatically while Nova is closed.",
                        remember_response=False,
                        tone_domain="system",
                    )
                elif reminder_verification_failed:
                    await _complete_immediate_turn(
                        "I couldn't verify the reminder store just now, so I will not claim the "
                        "most recent reminder is saved. Try \"show schedules\" again before "
                        "relying on it.",
                        remember_response=False,
                        tone_domain="system",
                    )
                elif last_save.get("status") == "not_saved":
                    await _complete_immediate_turn(
                        "No. Nova did not save the most recent reminder request. You can verify "
                        "the current records with \"show schedules\".",
                        remember_response=False,
                        tone_domain="system",
                    )
                else:
                    await _complete_immediate_turn(
                        "I do not have verified reminder-save evidence for that request in this "
                        "session, so I will not claim it was saved. Use \"show schedules\" to "
                        "inspect the current records.",
                        remember_response=False,
                        tone_domain="system",
                    )
                continue

            # Reminder creation remains deterministic through persistence. No
            # action-shaped reminder request may reach streamed GeneralChat.
            body_first_parts = _body_first_reminder_parts(command_text)
            if body_first_parts is not None:
                reminder_body, reminder_time = body_first_parts
                await _save_local_reminder(
                    reminder_body=reminder_body,
                    time_text=reminder_time,
                    recurrence="once",
                )
                continue

            time_first_reminder = REMINDER_TIME_ONLY_RE.match(command_text)
            if time_first_reminder:
                reminder_time = str(time_first_reminder.group("time") or "").strip()
                session_state["pending_reminder"] = {
                    "stage": "body",
                    "body": "",
                    "reminder_time": reminder_time,
                    "recurrence": "daily" if time_first_reminder.group("daily") else "once",
                    "destination": "nova_local_reminder",
                    "requested_event_context": "",
                    "requested_event_time": "",
                    "expires_after_turn": session_state["turn_count"] + 2,
                }
                await _complete_immediate_turn(
                    "What should the Nova reminder say?",
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            if REMIND_ME_TIMELESS_RE.match(command_text):
                reminder_body = _reminder_body_from_request(command_text, REMINDER_BODY_FIRST_RE)
                session_state["pending_reminder"] = {
                    "stage": "time" if reminder_body else "body",
                    "body": reminder_body,
                    "reminder_time": "",
                    "recurrence": "once",
                    "destination": "nova_local_reminder",
                    "requested_event_context": "",
                    "requested_event_time": "",
                    "expires_after_turn": session_state["turn_count"] + 2,
                }
                await _complete_immediate_turn(
                    (
                        "What time should Nova save this reminder for?"
                        if reminder_body
                        else "What should the Nova reminder say?"
                    ),
                    suggested_actions=[
                        {"label": "Use 3 PM", "command": "3 PM"},
                    ],
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            remind_me_match = REMIND_ME_RE.match(command_text)
            if remind_me_match:
                recurrence = "daily" if remind_me_match.group("daily") else "once"
                reminder_body = str(remind_me_match.group("body") or "").strip()
                await _save_local_reminder(
                    reminder_body=reminder_body,
                    time_text=str(remind_me_match.group("time") or "").strip(),
                    recurrence=recurrence,
                )
                continue

            if REMINDER_ACTION_REQUEST_RE.match(command_text):
                session_state["last_reminder_save_result"] = {
                    "status": "not_saved",
                    "reason": "unsupported_time",
                }
                record_recap_rejection(
                    session_state,
                    label="Nova reminder request",
                    reason="The requested reminder time was unsupported; no reminder was saved.",
                )
                await _complete_immediate_turn(
                    REMINDER_ACTION_UNPARSED_RESPONSE,
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            explicit_memory_command_text = (
                text
                if re.match(r"^\s*(?:save|remember)\s+(?:this|that)\s*[:\-]", text, re.IGNORECASE)
                else command_text
            )
            explicit_memory_ok, explicit_memory_params, explicit_memory_message = _prepare_explicit_memory_save_params(
                command_text=explicit_memory_command_text,
                session_state=session_state,
                project_threads=project_threads,
                session_id=session_id,
            )
            if explicit_memory_ok:
                if explicit_memory_message:
                    await _complete_immediate_turn(
                        explicit_memory_message,
                        suggested_actions=[
                            {"label": "Save with text", "command": "remember this: <text>"},
                            {"label": "List memories", "command": "list memories"},
                        ],
                        remember_response=False,
                    )
                    continue

                action_result = await invoke_governed_capability(governor, 61, explicit_memory_params)
                action_message = _action_result_message(action_result)
                action_payload = _action_result_payload(action_result)
                if action_message:
                    session_state["last_response"] = action_message
                if isinstance(action_payload, dict):
                    memory_item = action_payload.get("memory_item")
                    if isinstance(memory_item, dict):
                        await send_memory_item_widget(
                            ws,
                            session_state,
                            item=memory_item,
                        )
                    memory_items = action_payload.get("memory_items")
                    if isinstance(memory_items, list):
                        await send_memory_list_widget(
                            ws,
                            session_state,
                            items=memory_items,
                        )
                if action_result.success:
                    await send_memory_overview_widget(ws, session_state)
                await send_chat_message(
                    ws,
                    _structure_long_message(action_message),
                    suggested_actions=[
                        {"label": "List memories", "command": "list memories"},
                        {"label": "Memory overview", "command": "memory overview"},
                    ],
                    tone_domain="continuity",
                    execution_receipt=(
                        ExecutionReceipt(
                            kind="memory",
                            id=str(action_payload["memory_item"]["id"]),
                        )
                        if action_result.success
                        and isinstance(action_payload, dict)
                        and isinstance(action_payload.get("memory_item"), dict)
                        and str(action_payload["memory_item"].get("id") or "").startswith("MEM-")
                        else None
                    ),
                )
                await send_chat_done(ws)
                session_state["turn_count"] += 1
                continue

            local_codebase_response = _maybe_handle_local_codebase_summary_request(
                command_text,
                working_context=working_context,
                session_state=session_state,
            )
            if local_codebase_response is not None:
                project_message, project_suggestions, resolved_path = local_codebase_response
                if resolved_path:
                    session_state["last_object"] = resolved_path
                    working_context.apply_patch(
                        {
                            "last_relevant_object": resolved_path,
                            "current_step": "local_codebase_summary",
                        },
                        source="local_codebase_summary",
                    )
                    session_state["working_context"] = working_context.to_dict()
                await _complete_immediate_turn(project_message, suggested_actions=project_suggestions)
                continue

            local_architecture_report = _maybe_handle_local_architecture_report_request(
                command_text,
                working_context=working_context,
                session_state=session_state,
            )
            if local_architecture_report is not None:
                project_message, project_suggestions, resolved_path = local_architecture_report
                if resolved_path:
                    session_state["last_object"] = resolved_path
                    working_context.apply_patch(
                        {
                            "last_relevant_object": resolved_path,
                            "current_step": "local_architecture_report",
                        },
                        source="local_architecture_report",
                    )
                    session_state["working_context"] = working_context.to_dict()
                await _complete_immediate_turn(project_message, suggested_actions=project_suggestions)
                continue

            local_structure_map_response = _maybe_handle_local_project_structure_map_request(
                command_text,
                working_context=working_context,
                session_state=session_state,
            )
            if local_structure_map_response is not None:
                project_message, project_suggestions, resolved_path, structure_widget = local_structure_map_response
                if resolved_path:
                    session_state["last_object"] = resolved_path
                    session_state["last_project_structure_map"] = dict(structure_widget or {})
                    working_context.apply_patch(
                        {
                            "last_relevant_object": resolved_path,
                            "current_step": "local_project_structure_map",
                        },
                        source="local_project_structure_map",
                    )
                    session_state["working_context"] = working_context.to_dict()
                await ws_send(ws, structure_widget)
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    await _complete_immediate_turn(project_message, suggested_actions=project_suggestions)
                continue

            local_open_request = _maybe_prepare_local_open_request(
                command_text,
                working_context=working_context,
                session_state=session_state,
            )
            if local_open_request is not None:
                open_message, open_suggestions, open_params = local_open_request
                if isinstance(open_params, dict):
                    session_state["pending_governed_confirm"] = {
                        "capability_id": 22,
                        "params": dict(open_params),
                    }
                await _complete_immediate_turn(open_message, suggested_actions=open_suggestions)
                continue

            local_project_response = _maybe_handle_local_project_request(
                command_text,
                working_context=working_context,
                session_state=session_state,
            )
            if local_project_response is not None:
                project_message, project_suggestions, resolved_path = local_project_response
                if resolved_path:
                    session_state["last_object"] = resolved_path
                    working_context.apply_patch(
                        {
                            "last_relevant_object": resolved_path,
                            "current_step": "local_project_overview",
                        },
                        source="local_project_overview",
                    )
                    session_state["working_context"] = working_context.to_dict()
                await _complete_immediate_turn(project_message, suggested_actions=project_suggestions)
                continue

            if WORKSPACE_HOME_RE.match(command_text):
                workspace_widget = await send_workspace_home_widget(ws, session_state, project_threads)
                await send_assistive_notices_widget(ws, session_state, project_threads, explicit_request=False)
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    suggested_actions = list(workspace_widget.get("recommended_actions") or [])
                    await _complete_immediate_turn(
                        _render_workspace_home_message(workspace_widget),
                        suggested_actions=suggested_actions,
                    )
                continue

            if OPERATIONAL_CONTEXT_RE.match(command_text):
                operational_widget = await send_operational_context_widget(ws, session_state, project_threads)
                await send_assistive_notices_widget(ws, session_state, project_threads, explicit_request=False)
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    suggested_actions = list(operational_widget.get("recommended_actions") or [])
                    await _complete_immediate_turn(
                        _render_operational_context_message(operational_widget),
                        suggested_actions=suggested_actions,
                        tone_domain="continuity",
                    )
                continue

            if RESET_OPERATIONAL_CONTEXT_RE.match(command_text):
                working_context.reset()
                project_threads.reset()
                session_state["working_context"] = working_context.to_dict()
                _reset_operational_session_state(
                    session_state,
                    working_context_snapshot=session_state["working_context"],
                )
                _log_ledger_event(
                    governor,
                    "OPERATIONAL_CONTEXT_RESET",
                    {
                        "session_id": session_id,
                        "memory_preserved": True,
                    },
                )
                await send_operational_context_widget(ws, session_state, project_threads)
                await send_assistive_notices_widget(ws, session_state, project_threads, explicit_request=False)
                await send_workspace_home_widget(ws, session_state, project_threads)
                await send_thread_map_widget(ws, project_threads, session_state)
                await send_trust_status(ws, session_state["trust_status"])
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    await _complete_immediate_turn(
                        (
                            "Operational context reset.\n\n"
                            "Session continuity was cleared. Durable governed memory was preserved."
                        ),
                        suggested_actions=[
                            {"label": "Workspace Home", "command": "workspace home"},
                            {"label": "Operational context", "command": "operational context"},
                            {"label": "Memory overview", "command": "memory overview"},
                        ],
                        tone_domain="continuity",
                    )
                continue

            if WORKSPACE_BOARD_RE.match(command_text):
                workspace_widget = await send_workspace_home_widget(ws, session_state, project_threads)
                thread_map_widget = await send_thread_map_widget(ws, project_threads, session_state)
                focus_thread_name = str(dict(workspace_widget.get("focus_thread") or {}).get("name") or "").strip()
                if not focus_thread_name:
                    focus_thread_name = str(
                        dict((list(thread_map_widget.get("threads") or []) or [{}])[0]).get("name") or ""
                    ).strip()
                if focus_thread_name:
                    await send_thread_detail_widget(
                        ws,
                        session_state,
                        project_threads,
                        thread_name=focus_thread_name,
                    )
                structure_map = _maybe_handle_local_project_structure_map_request(
                    "show structure map",
                    working_context=working_context,
                    session_state=session_state,
                )
                if structure_map is not None:
                    _, _, resolved_path, structure_widget = structure_map
                    if resolved_path:
                        session_state["last_project_structure_map"] = dict(structure_widget or {})
                    await ws_send(ws, structure_widget)
                await send_assistive_notices_widget(ws, session_state, project_threads, explicit_request=False)
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    await _complete_immediate_turn(
                        _render_workspace_home_message(workspace_widget),
                        suggested_actions=list(workspace_widget.get("recommended_actions") or []),
                    )
                continue

            if TRUST_CENTER_RE.match(command_text):
                await send_trust_status(ws, session_state["trust_status"])
                await send_assistive_notices_widget(ws, session_state, project_threads, explicit_request=False)
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    trust_message, trust_suggestions = _render_trust_center_message(
                        session_state.get("trust_status", {}),
                    )
                    await _complete_immediate_turn(
                        trust_message,
                        suggested_actions=trust_suggestions,
                        tone_domain="system",
                )
                continue

            if ASSISTIVE_NOTICES_RE.match(command_text):
                notices_widget = await send_assistive_notices_widget(
                    ws,
                    session_state,
                    project_threads,
                    explicit_request=not silent_widget_refresh,
                )
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    await _complete_immediate_turn(
                        _render_assistive_notices_message(notices_widget),
                        suggested_actions=list(notices_widget.get("recommended_actions") or []),
                        tone_domain="continuity",
                    )
                continue

            dismiss_assistive_match = DISMISS_ASSISTIVE_NOTICE_RE.match(command_text)
            if dismiss_assistive_match:
                notice_id = str(dismiss_assistive_match.group(1) or "").strip()
                updated, notice = apply_assistive_notice_state_update(
                    session_state,
                    notice_id=notice_id,
                    status="dismissed",
                )
                await send_assistive_notices_widget(
                    ws,
                    session_state,
                    project_threads,
                    explicit_request=True,
                )
                if not updated:
                    await _complete_immediate_turn(
                        "I couldn't find that active assistive notice. Open Assistive Notices first, then dismiss it from the current list.",
                        suggested_actions=[
                            {"label": "Assistive notices", "command": "assistive notices"},
                            {"label": "Operational context", "command": "operational context"},
                        ],
                        tone_domain="continuity",
                    )
                else:
                    deps._log_ledger_event(
                        RUNTIME_GOVERNOR,
                        "ASSISTIVE_NOTICE_DISMISSED",
                        {
                            "notice_id": str(notice.get("id") or ""),
                            "notice_type": str(notice.get("type") or ""),
                            "session_id": str(session_state.get("session_id") or ""),
                        },
                    )
                    await _complete_immediate_turn(
                        "Assistive notice dismissed for this continuity window. Nova will keep it hidden unless the underlying condition changes.",
                        suggested_actions=[
                            {"label": "Assistive notices", "command": "assistive notices"},
                            {"label": "Operational context", "command": "operational context"},
                        ],
                        tone_domain="continuity",
                    )
                continue

            resolve_assistive_match = RESOLVE_ASSISTIVE_NOTICE_RE.match(command_text)
            if resolve_assistive_match:
                notice_id = str(resolve_assistive_match.group(1) or "").strip()
                updated, notice = apply_assistive_notice_state_update(
                    session_state,
                    notice_id=notice_id,
                    status="resolved",
                )
                await send_assistive_notices_widget(
                    ws,
                    session_state,
                    project_threads,
                    explicit_request=True,
                )
                if not updated:
                    await _complete_immediate_turn(
                        "I couldn't find that active assistive notice. Open Assistive Notices first, then resolve it from the current list.",
                        suggested_actions=[
                            {"label": "Assistive notices", "command": "assistive notices"},
                            {"label": "Operational context", "command": "operational context"},
                        ],
                        tone_domain="continuity",
                    )
                else:
                    deps._log_ledger_event(
                        RUNTIME_GOVERNOR,
                        "ASSISTIVE_NOTICE_RESOLVED",
                        {
                            "notice_id": str(notice.get("id") or ""),
                            "notice_type": str(notice.get("type") or ""),
                            "session_id": str(session_state.get("session_id") or ""),
                        },
                    )
                    await _complete_immediate_turn(
                        "Assistive notice marked resolved for this continuity window. If the condition returns, Nova may surface it again.",
                        suggested_actions=[
                            {"label": "Assistive notices", "command": "assistive notices"},
                            {"label": "Workspace home", "command": "workspace home"},
                        ],
                        tone_domain="continuity",
                    )
                continue

            if BRIDGE_STATUS_RE.match(command_text):
                await send_trust_status(ws, session_state["trust_status"])
                bridge_message, bridge_suggestions = _render_bridge_status_message(
                    OSDiagnosticsExecutor._bridge_status_details()
                )
                await _complete_immediate_turn(
                    bridge_message,
                    suggested_actions=bridge_suggestions,
                    tone_domain="system",
                )
                continue

            if PROVIDER_STATUS_RE.match(command_text):
                await send_trust_status(ws, session_state["trust_status"])
                from src.usage.provider_status import provider_status as _provider_status_fn
                _ps_snapshot = await asyncio.to_thread(
                    _provider_status_fn,
                    session_id=str(session_state.get("session_id") or ""),
                )
                provider_msg, provider_suggestions = _render_provider_status_message(
                    _ps_snapshot
                )
                await _complete_immediate_turn(
                    provider_msg,
                    suggested_actions=provider_suggestions,
                    tone_domain="system",
                )
                continue

            if CONNECTION_STATUS_RE.match(command_text):
                await send_trust_status(ws, session_state["trust_status"])
                connection_message, connection_suggestions = _render_connection_status_message(
                    OSDiagnosticsExecutor._connection_status_details()
                )
                await _complete_immediate_turn(
                    connection_message,
                    suggested_actions=connection_suggestions,
                    tone_domain="system",
                )
                continue

            if VOICE_STATUS_RE.match(command_text):
                snapshot = inspect_voice_runtime()
                await send_trust_status(ws, session_state["trust_status"])
                message, suggestions = _render_voice_runtime_message(snapshot, check_mode=False)
                await _complete_immediate_turn(
                    message,
                    suggested_actions=suggestions,
                    tone_domain="system",
                )
                continue

            if VOICE_CHECK_RE.match(command_text):
                test_phrase = (
                    "Nova voice check complete. If you can hear this, spoken output is working on this device."
                )
                action_result = await invoke_governed_capability(
                    governor,
                    18,
                    {
                        "text": test_phrase,
                        "session_id": session_id,
                    },
                )
                if hasattr(action_result, "success") and getattr(action_result, "success", False):
                    session_state["trust_status"] = failure_ladder.record_local_success(
                        session_state.get("trust_status", {})
                    )
                else:
                    session_state["trust_status"] = failure_ladder.record_failure(
                        session_state.get("trust_status", {}),
                        reason="Voice check failed",
                        external=False,
                    )
                snapshot = inspect_voice_runtime()
                await send_trust_status(ws, session_state["trust_status"])
                message, suggestions = _render_voice_runtime_message(snapshot, check_mode=True)
                await _complete_immediate_turn(
                    message,
                    suggested_actions=suggestions,
                    tone_domain="system",
                )
                continue

            if SHOW_THREADS_RE.match(command_text):
                await send_thread_map_widget(ws, project_threads, session_state)
                if silent_widget_refresh:
                    await _complete_silent_widget_refresh()
                else:
                    await _complete_immediate_turn(project_threads.render_map_message())
                continue

            if MOST_BLOCKED_PROJECT_RE.match(text):
                found, blocked_message = project_threads.render_most_blocked()
                if found:
                    await send_thread_map_widget(ws, project_threads, session_state)
                    top_name = project_threads.most_blocked_thread_name()
                    suggested: list[dict[str, str]] = [{"label": "Show threads", "command": "show threads"}]
                    if top_name:
                        suggested = [
                            {"label": f"Continue {top_name}", "command": f"continue my {top_name}"},
                            {"label": "Project status", "command": f"project status {top_name}"},
                            {"label": "Save thread memory", "command": f"memory save thread {top_name}"},
                            {"label": "Show threads", "command": "show threads"},
                        ]
                    await _complete_immediate_turn(blocked_message, suggested_actions=suggested)
                else:
                    await _complete_immediate_turn(blocked_message)
                continue

            if WHY_RECOMMENDATION_RE.match(text):
                reason = str(session_state.get("last_recommendation_reason") or "").strip()
                if reason:
                    await _complete_immediate_turn(f"Why this recommendation\n\n{reason}")
                else:
                    await _complete_immediate_turn(
                        "I do not have a recent recommendation context yet. Ask for analysis first (for example, 'explain this').",
                        remember_response=False,
                    )
                continue

            create_thread_match = CREATE_THREAD_RE.match(text)
            if create_thread_match:
                thread_name = str(create_thread_match.group("name") or "").strip()
                created = project_threads.ensure_thread(
                    thread_name,
                    goal=str(working_context.to_dict().get("task_goal") or "").strip(),
                )
                session_state["project_thread_active"] = created.name
                await send_thread_map_widget(ws, project_threads, session_state)
                await _complete_immediate_turn(
                    (
                        f"Thread ready: {created.name}.\n"
                        "You can now say 'save this as part of "
                        f"{created.name}' to attach progress updates."
                    ),
                )
                continue

            continue_thread_match = CONTINUE_THREAD_RE.match(text)
            if continue_thread_match:
                thread_name = str(continue_thread_match.group("name") or "").strip()
                if _canonical_thread_reference(thread_name) in {"this", "it", "thread"}:
                    thread_name = project_threads.active_thread_name() or session_state.get("project_thread_active") or ""
                # Paused scopes must not be routed as thread continuations — fall
                # through so run_general_chat_fallback can inject the PAUSED
                # boundary block from build_request_understanding.
                if not PAUSED_SCOPE_RE.search(thread_name):
                    found, brief = project_threads.render_brief(thread_name)
                    if found:
                        session_state["project_thread_active"] = project_threads.active_thread_name()
                        await send_thread_map_widget(ws, project_threads, session_state)
                        await _complete_immediate_turn(
                            brief,
                            suggested_actions=[
                                {"label": "Save this update", "command": f"save this as part of {project_threads.active_thread_name()}"},
                                {"label": "Save thread memory", "command": f"memory save thread {project_threads.active_thread_name()}"},
                                {"label": "List thread memory", "command": f"memory list thread {project_threads.active_thread_name()}"},
                                {"label": "Show threads", "command": "show threads"},
                            ],
                        )
                    else:
                        if not project_threads.has_threads() and decision.intent_family == "followup":
                            pass
                        else:
                            await _complete_immediate_turn(brief, remember_response=False)
                            continue
                    if found:
                        continue

            status_thread_match = PROJECT_STATUS_RE.match(text)
            if status_thread_match:
                requested_name = str(status_thread_match.group("name") or "").strip()
                thread_name = requested_name
                if _canonical_thread_reference(requested_name) in {"this", "it", "thread", "project"}:
                    thread_name = project_threads.active_thread_name() or str(session_state.get("project_thread_active") or "").strip()
                    if not thread_name:
                        await send_chat_message(
                            ws,
                            "I do not have an active project thread yet. Try 'show threads' or 'create thread <name>'.",
                            suggested_actions=[
                                {"label": "Show threads", "command": "show threads"},
                                {"label": "Create thread", "command": "create thread current project"},
                            ],
                        )
                        await send_chat_done(ws)
                        continue
                found, status_text = project_threads.render_status(thread_name)
                if found:
                    session_state["project_thread_active"] = project_threads.active_thread_name()
                    await send_thread_map_widget(ws, project_threads, session_state)
                    active = project_threads.active_thread_name()
                    await send_chat_message(
                        ws,
                        status_text,
                        suggested_actions=[
                            {"label": "Thread detail", "command": f"thread detail {active}"},
                            {"label": "Biggest blocker", "command": f"biggest blocker in {active}"},
                            {"label": "Save thread memory", "command": f"memory save thread {active}"},
                            {"label": "List thread memory", "command": f"memory list thread {active}"},
                            {"label": "Continue thread", "command": f"continue my {active}"},
                            {"label": "Show threads", "command": "show threads"},
                        ],
                    )
                    await send_chat_done(ws)
                    continue
                if not project_threads.has_threads() and decision.intent_family == "followup":
                    pass
                else:
                    await send_chat_message(ws, status_text)
                    await send_chat_done(ws)
                    continue

            blocker_thread_match = BIGGEST_BLOCKER_RE.match(text)
            if blocker_thread_match:
                thread_name = str(blocker_thread_match.group("name") or "").strip()
                if not thread_name or _canonical_thread_reference(thread_name) in {"this", "it", "thread", "project"}:
                    thread_name = project_threads.active_thread_name() or str(session_state.get("project_thread_active") or "").strip()
                found, blocker_text = project_threads.render_biggest_blocker(thread_name)
                if found:
                    session_state["project_thread_active"] = project_threads.active_thread_name()
                    await send_thread_map_widget(ws, project_threads, session_state)
                    active = project_threads.active_thread_name()
                    await send_chat_message(
                        ws,
                        blocker_text,
                        suggested_actions=[
                            {"label": "Thread detail", "command": f"thread detail {active}"},
                            {"label": "Project status", "command": f"project status {active}"},
                            {"label": "Save this update", "command": f"save this as part of {active}"},
                            {"label": "Save decision memory", "command": f"memory save decision for {active}: "},
                            {"label": "Save thread memory", "command": f"memory save thread {active}"},
                            {"label": "Show threads", "command": "show threads"},
                        ],
                    )
                    await send_chat_done(ws)
                    continue
                if not project_threads.has_threads() and decision.intent_family == "followup":
                    pass
                else:
                    await send_chat_message(ws, blocker_text)
                    await send_chat_done(ws)
                    continue

            detail_thread_match = THREAD_DETAIL_RE.match(text)
            if detail_thread_match:
                thread_name = str(detail_thread_match.group("name") or "").strip()
                if _canonical_thread_reference(thread_name) in {"this", "it", "thread", "project"}:
                    thread_name = project_threads.active_thread_name() or str(session_state.get("project_thread_active") or "").strip()
                detail_widget = await send_thread_detail_widget(
                    ws,
                    session_state,
                    project_threads,
                    thread_name=thread_name,
                )
                if detail_widget is not None:
                    detail = dict(detail_widget.get("thread") or {})
                    if silent_widget_refresh:
                        await _complete_silent_widget_refresh()
                        continue
                    latest_decision = str(detail.get("latest_decision") or "").strip() or "No decision recorded yet."
                    latest_blocker = str(detail.get("latest_blocker") or "").strip() or "No blocker recorded."
                    await send_chat_message(
                        ws,
                        (
                            f"{str(detail.get('name') or 'Thread')} - Detail Snapshot\n\n"
                            f"Latest decision: {latest_decision}\n"
                            f"Latest blocker: {latest_blocker}"
                        ),
                        suggested_actions=[
                            {"label": "Project status", "command": f"project status {str(detail.get('name') or '').strip()}"},
                            {"label": "Biggest blocker", "command": f"biggest blocker in {str(detail.get('name') or '').strip()}"},
                            {"label": "List memory", "command": f"memory list thread {str(detail.get('name') or '').strip()}"},
                            {"label": "Save decision", "command": f"memory save decision for {str(detail.get('name') or '').strip()}: "},
                        ],
                    )
                    await send_chat_done(ws)
                    continue
                if not project_threads.has_threads() and decision.intent_family == "followup":
                    pass
                else:
                    await send_chat_message(ws, "I could not find that project thread yet.")
                    await send_chat_done(ws)
                    continue

            attach_thread_match = ATTACH_THREAD_RE.match(text)
            if ATTACH_ACTIVE_THREAD_RE.match(text):
                active_thread = project_threads.active_thread_name() or str(session_state.get("project_thread_active") or "").strip()
                if not active_thread:
                    await send_chat_message(
                        ws,
                        "I do not have an active thread yet. Say 'create thread <name>' first.",
                    )
                    await send_chat_done(ws)
                    continue
                summary, next_steps, default_category = _build_thread_attachment_summary(
                    session_state=session_state,
                    working_context=working_context,
                )
                attached = project_threads.attach_update(
                    thread_name=active_thread,
                    summary=summary,
                    category=default_category,
                    goal_hint=str(working_context.to_dict().get("task_goal") or "").strip(),
                    next_steps=next_steps,
                )
                session_state["project_thread_active"] = attached.name
                await send_thread_map_widget(ws, project_threads, session_state)
                await send_chat_message(
                    ws,
                    f"Saved to active thread {attached.name}: {summary}",
                )
                await send_chat_done(ws)
                continue

            if attach_thread_match:
                thread_name = str(attach_thread_match.group("name") or "").strip()
                summary, next_steps, default_category = _build_thread_attachment_summary(
                    session_state=session_state,
                    working_context=working_context,
                )
                attached = project_threads.attach_update(
                    thread_name=thread_name,
                    summary=summary,
                    category=default_category,
                    goal_hint=str(working_context.to_dict().get("task_goal") or "").strip(),
                    next_steps=next_steps,
                )
                session_state["project_thread_active"] = attached.name
                await send_thread_map_widget(ws, project_threads, session_state)
                await send_chat_message(
                    ws,
                    (
                        f"Saved to thread: {attached.name}.\n"
                        f"Update: {summary}"
                    ),
                )
                await send_chat_done(ws)
                continue

            decision_thread_match = DECISION_THREAD_RE.match(text)
            if decision_thread_match:
                decision_text = str(decision_thread_match.group("decision") or "").strip()
                thread_name = str(decision_thread_match.group("name") or "").strip()
                attached = project_threads.add_decision(thread_name=thread_name, decision=decision_text)
                session_state["project_thread_active"] = attached.name
                await send_thread_map_widget(ws, project_threads, session_state)
                await send_chat_message(
                    ws,
                    f"Decision recorded in {attached.name}: {decision_text}",
                )
                await send_chat_done(ws)
                continue

            if not decision.blocked_by_policy and not decision.needs_clarification:
                _remember_topic(
                    session_state,
                    text,
                    decision.intent_family,
                    session_state["turn_count"],
                )

            if lowered in {
                "deep mode",
                "deep analysis",
                "deep thought",
                "deep think",
                "go deeper",
                "think deeper",
                "challenge this",
                "pressure test this",
            }:
                session_state["deep_mode_armed"] = True
                session_state["deep_mode_last_armed_turn"] = session_state.get("turn_count", 0)
                await send_chat_message(
                    ws,
                    "Deep analysis is armed for your next request. Ask your question when ready.",
                )
                await send_chat_done(ws)
                continue

            if lowered in {"stop deep mode", "cancel deep mode", "reset deep mode"}:
                session_state["deep_mode_armed"] = False
                session_state["pending_escalation"] = None
                await send_chat_message(ws, "Deep analysis canceled.")
                await send_chat_done(ws)
                continue

            if channel == "voice" and msg_type == "chat":
                ack_payload = voice_experience_agent.build_ack_payload(
                    VOICE_ACK_CONFIG,
                    mode=decision.mode.value,
                )
                if ack_payload is not None:
                    await ws_send(ws, ack_payload)

            micro_ack = str(decision.micro_ack or "").strip()
            if micro_ack and not silent_widget_refresh:
                await send_chat_message(ws, micro_ack)

            if lowered in {"open downloads", "open documents"}:
                session_state["last_object"] = lowered.replace("open ", "")

            # --- Escalation handling (fixed: clear pending on all outcomes) ---
            if session_state["pending_escalation"]:
                escalation_outcome = await resolve_pending_escalation_reply(
                    lowered,
                    session_state=session_state,
                    general_chat_skill=general_chat_skill,
                )
                if escalation_outcome.skill_result is not None:
                    forced_result = escalation_outcome.skill_result
                    forced_message = guard_general_chat_action_claim(forced_result.message)
                    forced_result.message = forced_message
                    session_state["last_response"] = forced_message
                    for context_entry in escalation_outcome.context_entries:
                        if str(context_entry.get("role") or "").strip().lower() == "assistant":
                            context_entry["content"] = forced_message
                    message_id = None
                    esc = (forced_result.data or {}).get("escalation", {})
                    if esc.get("escalated") and esc.get("thought_data"):
                        message_id = str(uuid.uuid4())
                        thought_store.put(session_id, message_id, esc["thought_data"])
                    await send_chat_message(
                        ws,
                        forced_message,
                        message_id=message_id,
                        model_origin=True,
                    )
                    await send_chat_done(ws)
                    session_context.extend(escalation_outcome.context_entries)
                    _trim_session_context(session_context, session_state)
                    if getattr(forced_result, "success", False):
                        session_state["trust_status"] = failure_ladder.record_local_success(
                            session_state.get("trust_status", {})
                        )
                    else:
                        session_state["trust_status"] = failure_ladder.record_failure(
                            session_state.get("trust_status", {}),
                            reason="Temporary issue",
                            external=False,
                        )
                    await send_trust_status(ws, session_state["trust_status"])
                    _maybe_auto_speak_for_voice_turn(session_state, forced_message)
                    session_state["turn_count"] += 1
                    continue
                if escalation_outcome.handled:
                    await send_chat_message(ws, escalation_outcome.message)
                    await send_chat_done(ws)
                    continue

            # --- Phase 2 immediate commands ---
            if lowered in {"stop", "stop speaking", "stop talking", "be quiet"}:
                speech_state.stop()
                stop_speaking()
                await send_chat_message(ws, "Speech stop request applied.")
                await send_chat_done(ws)
                continue

            if lowered == "repeat":
                last = speech_state.last_spoken_text
                if last:
                    await send_chat_message(
                        ws,
                        f"{NovaStyleContract.spoken_acknowledgement('confirm')}\n\n{last}",
                    )
                else:
                    await send_chat_message(ws, NovaStyleContract.spoken_repeat_prompt())
                await send_chat_done(ws)
                continue

            if lowered in {"thanks", "thank you", "thank you nova", "thank you, nova"}:
                await send_chat_message(ws, "You're welcome.")
                await send_chat_done(ws)
                continue

            if lowered in {
                "shorter",
                "shorter version",
                "make that shorter",
                "simplify that",
                "summarize your last response",
                "shorter version of your last response",
                "tldr",
                "tl;dr",
            }:
                prior = str(session_state.get("last_response") or "").strip()
                if not prior:
                    await send_chat_message(ws, "I don't have a previous response to shorten yet.")
                else:
                    short = _make_shorter_followup(prior)
                    session_state["last_response"] = short
                    if previous_source and previous_source[2] == prior:
                        domain, source, _ = previous_source
                        _remember_answer_source(session_state, domain, source, response=short.strip())
                    await send_chat_message(ws, short)
                await send_chat_done(ws)
                continue

            if lowered in {
                "confirm model update",
                "confirm model",
                "approve model update",
                "unlock model",
            }:
                try:
                    from src.llm.llm_gateway import (
                        confirm_model_update as confirm_llm_model_update,
                    )
                    from src.llm.llm_gateway import (
                        is_model_update_pending as llm_model_update_pending,
                    )

                    was_pending_update = llm_model_update_pending()
                    did_confirm_update = confirm_llm_model_update()
                except Exception:
                    was_pending_update = False
                    did_confirm_update = False

                if did_confirm_update:
                    await send_chat_message(
                        ws,
                        "Model update confirmed. Local model responses are now unblocked.",
                    )
                elif was_pending_update:
                    await send_chat_message(
                        ws,
                        "Model update confirmation is still pending. Please try again.",
                    )
                else:
                    await send_chat_message(ws, "No model update confirmation is pending.")
                await send_chat_done(ws)
                continue

            if lowered in PHASE42_HELP_COMMANDS:
                await send_chat_message(
                    ws,
                    (
                        "Use 'phase42: <question>' or 'orthogonal analysis: <question>' "
                        "to run the orthogonal agent stack."
                    ),
                )
                await send_chat_done(ws)
                continue

            phase42_query = _extract_phase42_query(text)
            if phase42_query is not None:
                if not PHASE_4_2_ENABLED or personality_agent is None:
                    await send_chat_message(
                        ws,
                        "Phase 4.2 runtime is locked in this build profile.",
                    )
                    await send_chat_done(ws)
                    continue

                if session_state.get("deep_mode_armed"):
                    personality_agent.arm_deep_mode()
                    session_state["deep_mode_armed"] = False
                    session_state["deep_mode_last_armed_turn"] = session_state.get("turn_count", 0)

                context_payload = {
                    "session_id": session_id,
                    "turn_count": session_state.get("turn_count", 0),
                    "last_response": session_state.get("last_response", ""),
                    "last_sources": list(session_state.get("last_sources") or []),
                    "last_mode": session_state.get("last_mode", ""),
                    "last_intent_family": session_state.get("last_intent_family", ""),
                }

                try:
                    phase42_message = await asyncio.to_thread(
                        personality_agent.run,
                        phase42_query,
                        _build_phase42_agents(),
                        context_payload,
                    )
                except RuntimeError:
                    phase42_message = "Phase 4.2 runtime is locked in this build profile."
                except Exception:
                    phase42_message = _personality_failure_message("Analysis capability is temporarily unavailable")

                session_state["last_response"] = phase42_message
                speech_state.last_spoken_text = phase42_message
                session_state["trust_status"] = failure_ladder.record_local_success(
                    session_state.get("trust_status", {})
                )
                await send_chat_message(ws, phase42_message, apply_personality=False)
                await send_trust_status(ws, session_state["trust_status"])
                await send_chat_done(ws)
                _maybe_auto_speak_for_voice_turn(session_state, phase42_message)

                session_context.extend(
                    [
                        {"role": "user", "content": text},
                        {"role": "assistant", "content": phase42_message},
                    ]
                )
                _trim_session_context(session_context, session_state)
                session_state["turn_count"] += 1
                continue

            relative_calendar_action = calendar_relative_followup_action(
                raw_text,
                session_state,
            )
            if relative_calendar_action == "clarify":
                if shadow is not None:
                    shadow.mark(Intent.CLARIFY)
                await _complete_immediate_turn(
                    "What did you mean for tomorrow — your calendar, the weather, or something else?",
                    remember_response=False,
                    tone_domain="system",
                )
                continue
            if relative_calendar_action == "clarify_date":
                if shadow is not None:
                    shadow.mark(Intent.CLARIFY)
                await _complete_immediate_turn(
                    "Which date should I use as the starting point for your calendar?",
                    remember_response=False,
                    tone_domain="system",
                )
                continue
            if (
                session_state.get("active_brief_item") == "calendar"
                and not session_state.get("active_calendar_event")
                and re.search(r"\bafter (?:that|this|it)\b", raw_text, re.IGNORECASE)
                and re.search(r"\b(?:free|available|busy)\b", raw_text, re.IGNORECASE)
            ):
                await _complete_immediate_turn(
                    "What date and time range should I check for availability?",
                    remember_response=False,
                    tone_domain="system",
                )
                continue
            if relative_calendar_action == "unavailable":
                if shadow is not None:
                    shadow.mark(Intent.CALENDAR, retain=True)
                await _complete_immediate_turn(
                    "The active calendar source is unavailable, so I can't verify tomorrow's schedule and won't guess.",
                    remember_response=False,
                    tone_domain="system",
                )
                continue

            from src.governor.governor_mediator import normalize_intent_apostrophes

            calendar_command = (
                "what do i have tomorrow"
                if relative_calendar_action == "tomorrow"
                else normalize_intent_apostrophes(lowered)
            )
            if relative_calendar_action.startswith("calendar on "):
                calendar_command = relative_calendar_action
            if relative_calendar_action.startswith("calendar on ") or calendar_command in {
                "calendar",
                "calendar update",
                "agenda",
                "schedule",
                "todays schedule",
                "today's schedule",
                "todays calendar",
                "today's calendar",
                "what do i have today",
                "tomorrows schedule",
                "tomorrow's schedule",
                "tomorrows calendar",
                "tomorrow's calendar",
                "what do i have tomorrow",
                "upcoming schedule",
                "upcoming calendar",
                "upcoming events",
                "show upcoming events",
                "coming up",
                "what's coming up",
                "whats coming up",
                "my upcoming schedule",
                "this week schedule",
                "this week's schedule",
                "this week calendar",
                "this week's calendar",
                "this week",
                "agenda for today",
                "agenda for tomorrow",
            }:
                _, calendar_result = await invoke_governed_text_command(
                    governor,
                    calendar_command,
                    session_id,
                )
                if shadow is not None:
                    shadow.mark(Intent.CALENDAR, emitted=True)
                if not silent_widget_refresh and (calendar_result is None or not calendar_result.success):
                    _remember_answer_source(session_state, "calendar", "The calendar was unavailable. I have no calendar evidence to cite.")
                if calendar_result is None:
                    unavailable_widget = {"type": "calendar", "summary": "Unavailable.", "events": []}
                    if not silent_widget_refresh:
                        store_brief_widget(session_state, "calendar", unavailable_widget, set_focus=True)
                        await send_chat_message(ws, _personality_failure_message("Calendar capability is temporarily unavailable"), tone_domain="daily")
                    await send_widget_message(
                        ws,
                        "calendar",
                        "Calendar is currently unavailable.",
                        unavailable_widget,
                    )
                    await send_chat_done(ws)
                    continue
                calendar_widget = {}
                if isinstance(calendar_result.data, dict):
                    calendar_widget = dict(calendar_result.data.get("widget") or {})
                if calendar_result.success:
                    message = _structure_long_message(calendar_result.message)
                    if not silent_widget_refresh:
                        session_state["last_response"] = message
                        source = calendar_widget.get("source_label") or "the configured local calendar"
                        _remember_answer_source(session_state, "calendar", f"Calendar source: {source}.")
                        await send_chat_message(ws, message, tone_domain="daily")
                    if isinstance(calendar_widget, dict) and calendar_widget.get("type") == "calendar":
                        store_brief_widget(session_state, "calendar", calendar_widget, set_focus=not silent_widget_refresh)
                        await send_widget_message(ws, "calendar", message, calendar_widget)
                    else:
                        fallback_calendar_widget = {"type": "calendar", "summary": message, "events": []}
                        store_brief_widget(session_state, "calendar", fallback_calendar_widget, set_focus=not silent_widget_refresh)
                        await send_widget_message(
                            ws,
                            "calendar",
                            message,
                            fallback_calendar_widget,
                        )
                else:
                    calendar_status = str(calendar_widget.get("status") or "").strip().lower()
                    if calendar_status == "not_connected":
                        calendar_failure = "Your calendar is not connected. Add a local .ics file in Settings to see your schedule."
                    elif calendar_status == "unavailable":
                        calendar_failure = "Calendar data is currently unavailable. I could not verify your schedule."
                    else:
                        calendar_failure = _personality_failure_message("Calendar capability is temporarily unavailable")
                    if not silent_widget_refresh:
                        await send_chat_message(ws, calendar_failure, tone_domain="daily")
                    if isinstance(calendar_widget, dict) and calendar_widget.get("type") == "calendar":
                        store_brief_widget(session_state, "calendar", calendar_widget, set_focus=not silent_widget_refresh)
                        await send_widget_message(
                            ws,
                            "calendar",
                            calendar_failure,
                            calendar_widget,
                        )
                    else:
                        fallback_calendar_widget = {"type": "calendar", "summary": "Unavailable.", "events": []}
                        store_brief_widget(session_state, "calendar", fallback_calendar_widget, set_focus=not silent_widget_refresh)
                        await send_widget_message(
                            ws,
                            "calendar",
                            "Calendar is currently unavailable.",
                            fallback_calendar_widget,
                        )
                await send_chat_done(ws)
                continue

            if lowered in {
                "system",
                "system status",
                "system check",
                "is nova healthy",
                "is the model ready",
                "how is my computer doing",
                "how's my computer doing",
                "show runtime status",
                "show diagnostics",
                "run diagnostics",
            }:
                _, action_result = await invoke_governed_text_command(
                    governor,
                    "system status",
                    session_id,
                )
                if action_result is None:
                    failure_message = _personality_failure_message("System diagnostics are temporarily unavailable")
                    if not silent_widget_refresh:
                        await send_chat_message(ws, failure_message, tone_domain="system")
                    await ws_send(
                        ws,
                        {
                            "type": "system",
                            "summary": failure_message,
                            "data": {"status": "unavailable"},
                        },
                    )
                    session_state["trust_status"] = failure_ladder.record_failure(
                        session_state.get("trust_status", {}),
                        reason="Temporary issue",
                        external=False,
                    )
                    await send_trust_status(ws, session_state["trust_status"])
                    await send_chat_done(ws)
                    continue
                if action_result.success:
                    action_message = _action_result_message(action_result)
                    action_payload = _action_result_payload(action_result)
                    message = _structure_long_message(action_message)
                    if not silent_widget_refresh:
                        session_state["last_response"] = message
                        await send_chat_message(ws, message, tone_domain="system")
                    await ws_send(
                        ws,
                        {
                            "type": "system",
                            "summary": message,
                            "data": action_payload,
                        },
                    )
                    session_state["trust_status"] = failure_ladder.record_local_success(
                        session_state.get("trust_status", {})
                    )
                else:
                    failure_message = _personality_failure_message("System diagnostics are temporarily unavailable")
                    if not silent_widget_refresh:
                        await send_chat_message(ws, failure_message, tone_domain="system")
                    await ws_send(
                        ws,
                        {
                            "type": "system",
                            "summary": failure_message,
                            "data": {"status": "unavailable"},
                        },
                    )
                    session_state["trust_status"] = failure_ladder.record_failure(
                        session_state.get("trust_status", {}),
                        reason="Temporary issue",
                        external=False,
                    )
                await send_trust_status(ws, session_state["trust_status"])
                await send_chat_done(ws)
                continue

            if lowered in TONE_STATUS_COMMANDS:
                snapshot = interface_personality_agent.tone_snapshot()
                _log_ledger_event(
                    governor,
                    "TONE_PROFILE_VIEWED",
                    {
                        "global_profile": str(snapshot.get("global_profile") or "balanced"),
                        "override_count": int(snapshot.get("override_count") or 0),
                    },
                )
                if not silent_widget_refresh:
                    await send_chat_message(
                        ws,
                        _render_tone_profile_message(snapshot),
                        tone_domain="system",
                    )
                await send_tone_profile_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            tone_set_match = TONE_SET_RE.match(text)
            if tone_set_match:
                domain, profile, ok = _parse_tone_set_body(tone_set_match.group("body"))
                if not ok:
                    await send_chat_message(
                        ws,
                        "I couldn't parse that tone setting yet.\n\nTry next:\n- tone set concise\n- tone set research detailed\n- tone set system formal",
                        tone_domain="system",
                    )
                    await send_chat_done(ws)
                    continue

                if domain == "global":
                    snapshot = interface_personality_agent.set_global_tone(profile)
                    message = f"Global tone set to {profile}."
                else:
                    snapshot = interface_personality_agent.set_domain_tone(domain, profile)
                    label = ToneProfileStore.DOMAIN_DEFINITIONS.get(domain, domain.title())
                    message = f"{label} tone set to {profile}."

                _log_ledger_event(
                    governor,
                    "TONE_PROFILE_UPDATED",
                    {
                        "domain": domain,
                        "profile": profile,
                        "global_profile": str(snapshot.get("global_profile") or "balanced"),
                        "override_count": int(snapshot.get("override_count") or 0),
                    },
                )
                await send_chat_message(
                    ws,
                    f"{message}\n\n{str(snapshot.get('summary') or '').strip()}",
                    tone_domain="system",
                )
                await send_tone_profile_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            tone_reset_match = TONE_RESET_RE.match(text)
            if tone_reset_match:
                body = str(tone_reset_match.group("body") or "").strip().lower()
                body = re.sub(r"^(?:domain|for)\s+", "", body).strip()
                body = body.rstrip(".?!").strip()
                if not body or body == "all":
                    snapshot = interface_personality_agent.reset_all_tone()
                    message = "Tone settings reset to the default profile."
                    reset_domain = "all"
                else:
                    if body not in ToneProfileStore.DOMAIN_DEFINITIONS:
                        await send_chat_message(
                            ws,
                            "I couldn't find that tone domain yet.\n\nTry next:\n- tone reset research\n- tone reset system\n- tone reset all",
                            tone_domain="system",
                        )
                        await send_chat_done(ws)
                        continue
                    snapshot = interface_personality_agent.reset_domain_tone(body)
                    label = ToneProfileStore.DOMAIN_DEFINITIONS.get(body, body.title())
                    message = f"{label} tone reset to the global profile."
                    reset_domain = body

                _log_ledger_event(
                    governor,
                    "TONE_PROFILE_RESET",
                    {
                        "domain": reset_domain,
                        "global_profile": str(snapshot.get("global_profile") or "balanced"),
                        "override_count": int(snapshot.get("override_count") or 0),
                    },
                )
                await send_chat_message(
                    ws,
                    f"{message}\n\n{str(snapshot.get('summary') or '').strip()}",
                    tone_domain="system",
                )
                await send_tone_profile_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            from src.websocket.intent_patterns import GOAL_LIST_RE, reminder_read_scope

            if not silent_widget_refresh and GOAL_LIST_RE.fullmatch(command_lowered):
                try:
                    from src.goals.goal_store import goal_store

                    goals = goal_store.list_goals()
                except (StateCorruptError, OSError):
                    message = "I can't read your goals right now."
                else:
                    if goals:
                        rows = "\n".join(
                            f"- {goal.get('title') or 'Untitled goal'} ({goal.get('status') or 'unknown status'})"
                            for goal in goals[:10]
                        )
                        summary = f"Showing {min(len(goals), 10)} of {len(goals)} goals."
                        message = f"{summary}\n{rows}"
                    else:
                        message = "No goals yet."
                await _complete_immediate_turn(message, remember_response=False, tone_domain="system")
                continue

            reminder_scope = None if silent_widget_refresh else reminder_read_scope(raw_text)
            if reminder_scope and command_lowered not in SHOW_SCHEDULES_COMMANDS:
                if shadow is not None:
                    shadow.mark(Intent.REMINDERS, emitted=True)
                try:
                    reminders = notification_schedules.list_reminders(reminder_scope)
                except StateCorruptError:
                    message = "I can't read your reminders right now."
                    _remember_answer_source(session_state, "reminders", "The saved reminders were unavailable. I have no reminder evidence to cite.")
                else:
                    _remember_answer_source(session_state, "reminders", "I checked your locally saved reminders for that result.")
                    session_state["last_reminder_list_turn"] = session_state["user_message_seq"]
                    if reminders:
                        titles = "\n".join(f"- {row['title']}" for row in reminders[:10])
                        label = "reminder" if len(reminders) == 1 else "reminders"
                        message = f"{len(reminders)} {reminder_scope} {label}:\n{titles}"
                    else:
                        message = f"No {reminder_scope} reminders."
                await _complete_immediate_turn(message, remember_response=False, tone_domain="system")
                continue

            overdue_question = not silent_widget_refresh and bool(re.fullmatch(
                r"(?:and )?(?:(?:do i have|are there|is there) )?(?:any |anything |any reminders? )?overdue[?!.]*",
                raw_text.strip(),
                re.IGNORECASE,
            ))
            if overdue_question and (
                session_state.get("last_reminder_list_turn") != session_state["user_message_seq"] - 1
            ):
                await _complete_immediate_turn(
                    "Do you mean overdue reminders or something else?",
                    remember_response=False,
                    tone_domain="system",
                )
                continue
            if command_lowered in SHOW_SCHEDULES_COMMANDS or overdue_question:
                if shadow is not None:
                    shadow.mark(Intent.REMINDERS, emitted=True)
                try:
                    snapshot = notification_schedules.summarize()
                    if overdue_question:
                        due_reminders = [
                            item for item in notification_schedules.list_due_schedules()
                            if item.get("kind") == "reminder"
                        ]
                except StateCorruptError:
                    if not silent_widget_refresh:
                        _remember_answer_source(session_state, "reminders", "The saved reminders were unavailable. I have no reminder evidence to cite.")
                        await _complete_immediate_turn(
                            "I can't read your reminders right now.",
                            remember_response=False,
                            tone_domain="system",
                        )
                    continue
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_SCHEDULE_VIEWED",
                    {
                        "active_count": int(snapshot.get("active_count") or 0),
                        "due_count": int(snapshot.get("due_count") or 0),
                    },
                )
                if not silent_widget_refresh:
                    _remember_answer_source(session_state, "reminders", "I checked your locally saved reminders for that result.")
                    session_state["last_reminder_list_turn"] = session_state["user_message_seq"]
                    due_count = len(due_reminders) if overdue_question else 0
                    if overdue_question and due_count == 0:
                        message = "No reminders are due right now."
                    elif overdue_question:
                        label = "reminder" if due_count == 1 else "reminders"
                        message = _render_notification_schedule_message({
                            "summary": f"{due_count} {label} due right now.",
                            "due_items": due_reminders,
                        })
                    else:
                        message = _render_notification_schedule_message(snapshot)
                    await send_chat_message(
                        ws,
                        message,
                        tone_domain="system",
                    )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if lowered in NOTIFICATION_SETTINGS_COMMANDS:
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_SCHEDULE_VIEWED",
                    {
                        "active_count": int(snapshot.get("active_count") or 0),
                        "due_count": int(snapshot.get("due_count") or 0),
                    },
                )
                await send_chat_message(
                    ws,
                    _render_notification_settings_message(snapshot),
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            set_quiet_hours_match = SET_QUIET_HOURS_RE.match(text)
            if set_quiet_hours_match:
                try:
                    start_hour, start_minute = _parse_clock_time(set_quiet_hours_match.group("start"))
                    end_hour, end_minute = _parse_clock_time(set_quiet_hours_match.group("end"))
                except ValueError as exc:
                    await send_chat_message(ws, str(exc), tone_domain="system")
                    await send_chat_done(ws)
                    continue
                policy = notification_schedules.update_policy(
                    quiet_hours_enabled=True,
                    quiet_hours_start=f"{start_hour:02d}:{start_minute:02d}",
                    quiet_hours_end=f"{end_hour:02d}:{end_minute:02d}",
                )
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_POLICY_UPDATED",
                    {
                        "quiet_hours_enabled": True,
                        "quiet_hours_start": str(policy.get("quiet_hours_start") or ""),
                        "quiet_hours_end": str(policy.get("quiet_hours_end") or ""),
                        "max_deliveries_per_hour": int(policy.get("max_deliveries_per_hour") or 0),
                    },
                )
                await send_chat_message(
                    ws,
                    (
                        "Quiet hours updated.\n"
                        f"Window: {_format_policy_clock_value(str(policy.get('quiet_hours_start') or ''))} to "
                        f"{_format_policy_clock_value(str(policy.get('quiet_hours_end') or ''))}\n\n"
                        f"{_render_notification_settings_message(snapshot)}"
                    ),
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if CLEAR_QUIET_HOURS_RE.match(text):
                policy = notification_schedules.update_policy(quiet_hours_enabled=False)
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_POLICY_UPDATED",
                    {
                        "quiet_hours_enabled": False,
                        "quiet_hours_start": str(policy.get("quiet_hours_start") or ""),
                        "quiet_hours_end": str(policy.get("quiet_hours_end") or ""),
                        "max_deliveries_per_hour": int(policy.get("max_deliveries_per_hour") or 0),
                    },
                )
                await send_chat_message(
                    ws,
                    f"Quiet hours cleared.\n\n{_render_notification_settings_message(snapshot)}",
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            set_rate_limit_match = SET_NOTIFICATION_RATE_LIMIT_RE.match(text)
            if set_rate_limit_match:
                rate_limit = max(1, min(int(set_rate_limit_match.group("count") or 1), 12))
                policy = notification_schedules.update_policy(max_deliveries_per_hour=rate_limit)
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_POLICY_UPDATED",
                    {
                        "quiet_hours_enabled": bool(policy.get("quiet_hours_enabled")),
                        "quiet_hours_start": str(policy.get("quiet_hours_start") or ""),
                        "quiet_hours_end": str(policy.get("quiet_hours_end") or ""),
                        "max_deliveries_per_hour": int(policy.get("max_deliveries_per_hour") or 0),
                    },
                )
                await send_chat_message(
                    ws,
                    f"Notification rate limit updated to {rate_limit} per hour.\n\n{_render_notification_settings_message(snapshot)}",
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            schedule_brief_match = SCHEDULE_BRIEF_RE.match(text)
            if schedule_brief_match:
                try:
                    scheduled_for = _parse_schedule_datetime(
                        schedule_brief_match.group("time"),
                        recurrence="daily",
                    )
                except ValueError as exc:
                    await send_chat_message(ws, str(exc), tone_domain="system")
                    await send_chat_done(ws)
                    continue
                item = notification_schedules.create_schedule(
                    kind="daily_brief",
                    title="Daily brief",
                    body="Run your scheduled daily brief.",
                    recurrence="daily",
                    next_run_at=scheduled_for,
                    command="daily brief",
                )
                try:
                    notification_schedules.grant_delivery_authority(
                        item["id"],
                        channel="windows_toast",
                        receipt_logger=governor.ledger.log_event,
                    )
                except Exception:
                    log.exception("Daily brief delivery grant could not be persisted")
                    await send_chat_message(
                        ws,
                        "The schedule record was saved, but its delivery permission could not "
                        "be recorded, so it will not fire.",
                        tone_domain="system",
                    )
                    await send_chat_done(ws)
                    continue
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_SCHEDULE_CREATED",
                    {
                        "schedule_id": item["id"],
                        "kind": item["kind"],
                        "recurrence": item["recurrence"],
                    },
                )
                await send_chat_message(
                    ws,
                    (
                        f"Daily brief scheduled: {item['id']}\n"
                        f"Next run: {_format_local_schedule_time(scheduled_for)}\n\n"
                        f"{str(snapshot.get('summary') or '').strip()}"
                    ),
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            reschedule_schedule_match = RESCHEDULE_SCHEDULE_RE.match(text)
            if reschedule_schedule_match:
                schedule_id = str(reschedule_schedule_match.group("schedule_id") or "").strip().upper()
                existing = notification_schedules.get_schedule(schedule_id)
                if existing is None:
                    await send_chat_message(ws, "I could not find that schedule ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                recurrence = str(existing.get("recurrence") or "once").strip().lower() or "once"
                try:
                    scheduled_for = _parse_schedule_datetime(
                        reschedule_schedule_match.group("time"),
                        recurrence=recurrence,
                    )
                except ValueError as exc:
                    await send_chat_message(ws, str(exc), tone_domain="system")
                    await send_chat_done(ws)
                    continue
                item = notification_schedules.reschedule_schedule(schedule_id, next_run_at=scheduled_for)
                try:
                    notification_schedules.grant_delivery_authority(
                        schedule_id,
                        channel="windows_toast",
                        receipt_logger=governor.ledger.log_event,
                    )
                    item = notification_schedules.get_schedule(schedule_id) or item
                except Exception:
                    log.exception("Updated schedule delivery grant could not be persisted")
                    await send_chat_message(
                        ws,
                        "The schedule time changed, but replacement delivery permission could "
                        "not be recorded, so it will not fire.",
                        tone_domain="system",
                    )
                    await send_chat_done(ws)
                    continue
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_SCHEDULE_UPDATED",
                    {
                        "schedule_id": schedule_id,
                        "kind": str(item.get("kind") or ""),
                        "recurrence": str(item.get("recurrence") or ""),
                    },
                )
                await send_chat_message(
                    ws,
                    (
                        f"Schedule updated: {schedule_id}\n"
                        f"Next run: {_format_local_schedule_time(scheduled_for)}\n\n"
                        f"{str(snapshot.get('summary') or '').strip()}"
                    ),
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            # Preserve explicit notification-schedule precedence. InputNormalizer
            # adds terminal punctuation, while the broad brief resolver treats the
            # word "schedule" as Calendar; use the punctuation-free match captured
            # before that resolver can canonicalize the command.
            cancel_schedule_match = explicit_cancel_schedule_match
            if cancel_schedule_match:
                schedule_id = str(cancel_schedule_match.group("schedule_id") or "").strip().upper()
                try:
                    item = notification_schedules.cancel_schedule(schedule_id)
                except KeyError:
                    await send_chat_message(ws, "I could not find that schedule ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_SCHEDULE_CANCELLED",
                    {"schedule_id": schedule_id, "kind": str(item.get("kind") or "")},
                )
                await send_chat_message(
                    ws,
                    f"Schedule cancelled: {schedule_id}\n\n{str(snapshot.get('summary') or '').strip()}",
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            dismiss_schedule_match = DISMISS_SCHEDULE_RE.match(text)
            if dismiss_schedule_match:
                schedule_id = str(dismiss_schedule_match.group("schedule_id") or "").strip().upper()
                try:
                    item = notification_schedules.dismiss_schedule(schedule_id)
                except KeyError:
                    await send_chat_message(ws, "I could not find that schedule ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                snapshot = notification_schedules.summarize()
                _log_ledger_event(
                    governor,
                    "NOTIFICATION_SCHEDULE_DISMISSED",
                    {"schedule_id": schedule_id, "kind": str(item.get("kind") or "")},
                )
                if bool(item.get("active")):
                    _log_ledger_event(
                        governor,
                        "NOTIFICATION_SCHEDULE_UPDATED",
                        {
                            "schedule_id": schedule_id,
                            "kind": str(item.get("kind") or ""),
                            "recurrence": str(item.get("recurrence") or ""),
                        },
                    )
                await send_chat_message(
                    ws,
                    f"Schedule dismissed: {schedule_id}\n\n{str(snapshot.get('summary') or '').strip()}",
                    tone_domain="system",
                )
                await send_notification_schedule_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if PATTERN_OPT_IN_RE.match(text):
                snapshot = pattern_reviews.set_opt_in(True)
                _log_ledger_event(
                    governor,
                    "PATTERN_DETECTION_OPTED_IN",
                    {"active_count": int(snapshot.get("active_count") or 0)},
                )
                await send_chat_message(
                    ws,
                    (
                        "Pattern review enabled.\n\n"
                        "Nova will only generate pattern proposals when you explicitly ask for them.\n"
                        "Try next:\n"
                        "- review patterns\n"
                        "- review patterns for deployment issue\n"
                        "- pattern status"
                    ),
                    tone_domain="system",
                )
                await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if PATTERN_OPT_OUT_RE.match(text):
                snapshot = pattern_reviews.set_opt_in(False)
                _log_ledger_event(
                    governor,
                    "PATTERN_DETECTION_OPTED_OUT",
                    {"active_count": int(snapshot.get("active_count") or 0)},
                )
                await send_chat_message(
                    ws,
                    "Pattern review disabled. Existing queued proposals have been cleared.",
                    tone_domain="system",
                )
                await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if lowered in PATTERN_STATUS_COMMANDS:
                snapshot = pattern_reviews.snapshot()
                _log_ledger_event(
                    governor,
                    "PATTERN_REVIEW_VIEWED",
                    {
                        "opt_in_enabled": bool(snapshot.get("opt_in_enabled")),
                        "active_count": int(snapshot.get("active_count") or 0),
                    },
                )
                if not silent_widget_refresh:
                    await send_chat_message(
                        ws,
                        _render_pattern_review_message(snapshot),
                        tone_domain="system",
                    )
                await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            pattern_review_match = PATTERN_REVIEW_RE.match(text)
            if pattern_review_match:
                snapshot = pattern_reviews.snapshot()
                if not bool(snapshot.get("opt_in_enabled")):
                    await send_chat_message(
                        ws,
                        "Pattern review is off right now. Say 'pattern opt in' first if you want Nova to generate advisory pattern proposals.",
                        tone_domain="system",
                    )
                    await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                    await send_chat_done(ws)
                    continue

                requested_thread = str(pattern_review_match.group("name") or "").strip()
                resolved_thread_name = ""
                if requested_thread:
                    found, resolved_name, _ = project_threads.resolve_thread_identity(requested_thread)
                    resolved_thread_name = resolved_name if found else requested_thread

                from src.memory.governed_memory_store import GovernedMemoryStore

                thread_summaries = project_threads.list_summaries()
                memory_insights = GovernedMemoryStore().summarize_thread_insights()
                snapshot = pattern_reviews.generate_review(
                    thread_summaries=thread_summaries,
                    memory_insights=memory_insights,
                    thread_name=resolved_thread_name,
                )
                _log_ledger_event(
                    governor,
                    "PATTERN_REVIEW_GENERATED",
                    {
                        "active_count": int(snapshot.get("active_count") or 0),
                        "thread_name": resolved_thread_name,
                    },
                )
                await send_chat_message(
                    ws,
                    _render_pattern_review_message(snapshot),
                    tone_domain="continuity",
                )
                await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            accept_pattern_match = ACCEPT_PATTERN_RE.match(text)
            if accept_pattern_match:
                pattern_id = str(accept_pattern_match.group("pattern_id") or "").strip().upper()
                try:
                    snapshot, proposal = pattern_reviews.accept_proposal(pattern_id)
                except KeyError:
                    await send_chat_message(ws, "I could not find that pattern ID in the current review queue.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                _log_ledger_event(
                    governor,
                    "PATTERN_PROPOSAL_ACCEPTED",
                    {"pattern_id": pattern_id, "kind": str(proposal.get("kind") or "")},
                )
                suggested_commands = [
                    {"label": command.title(), "command": command}
                    for command in list(proposal.get("suggested_commands") or [])[:3]
                ]
                await send_chat_message(
                    ws,
                    (
                        f"Pattern accepted for review: {str(proposal.get('title') or '').strip()}\n\n"
                        "No action has been taken automatically. Use an explicit command if you want to act on this proposal."
                    ),
                    tone_domain="continuity",
                    suggested_actions=suggested_commands or None,
                )
                await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            dismiss_pattern_match = DISMISS_PATTERN_RE.match(text)
            if dismiss_pattern_match:
                pattern_id = str(dismiss_pattern_match.group("pattern_id") or "").strip().upper()
                try:
                    snapshot, proposal = pattern_reviews.dismiss_proposal(pattern_id)
                except KeyError:
                    await send_chat_message(ws, "I could not find that pattern ID in the current review queue.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                _log_ledger_event(
                    governor,
                    "PATTERN_PROPOSAL_DISMISSED",
                    {"pattern_id": pattern_id, "kind": str(proposal.get("kind") or "")},
                )
                await send_chat_message(
                    ws,
                    f"Pattern dismissed: {str(proposal.get('title') or '').strip()}",
                    tone_domain="continuity",
                )
                await send_pattern_review_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if lowered in POLICY_STATUS_COMMANDS:
                snapshot = policy_drafts.overview()
                snapshot["policy_capability_readiness"] = _build_policy_capability_readiness_snapshot()
                _log_ledger_event(
                    governor,
                    "POLICY_DRAFT_VIEWED",
                    {"active_count": int(snapshot.get("active_count") or 0)},
                )
                if not silent_widget_refresh:
                    await send_chat_message(
                        ws,
                        _render_policy_overview_message(snapshot),
                        tone_domain="system",
                    )
                await send_policy_overview_widget(ws, session_state, snapshot=snapshot)
                await send_chat_done(ws)
                continue

            if lowered in POLICY_CAPABILITY_MAP_COMMANDS:
                readiness_snapshot = _build_policy_capability_readiness_snapshot()
                _log_ledger_event(
                    governor,
                    "POLICY_CAPABILITY_MAP_VIEWED",
                    {
                        "safe_now_count": len(list(readiness_snapshot.get("safe_now") or [])),
                        "allowed_later_count": len(list(readiness_snapshot.get("allowed_later") or [])),
                    },
                )
                message, suggestions = _render_policy_capability_map_message(readiness_snapshot)
                if not silent_widget_refresh:
                    await send_chat_message(
                        ws,
                        message,
                        tone_domain="system",
                        suggested_actions=suggestions,
                    )
                await send_trust_status(ws, session_state.get("trust_status", {}))
                await send_policy_overview_widget(
                    ws,
                    session_state,
                    snapshot={
                        **policy_drafts.overview(),
                        "policy_capability_readiness": readiness_snapshot,
                    },
                )
                await send_chat_done(ws)
                continue

            policy_create_match = POLICY_CREATE_RE.match(command_text)
            if policy_create_match:
                try:
                    compiled_policy = _compile_atomic_policy_template(
                        policy_create_match.group("schedule"),
                        policy_create_match.group("action"),
                        policy_create_match.group("time"),
                    )
                except ValueError as exc:
                    await send_chat_message(ws, str(exc), tone_domain="system")
                    await send_chat_done(ws)
                    continue

                validation = governor.validate_atomic_policy(compiled_policy)
                _log_ledger_event(
                    governor,
                    "POLICY_VALIDATED",
                    {
                        "valid": bool(validation.valid),
                        "capability_id": int(dict(compiled_policy.get("action") or {}).get("capability_id") or 0),
                        "trigger_type": str(dict(compiled_policy.get("trigger") or {}).get("type") or ""),
                    },
                )
                if not validation.valid:
                    _log_ledger_event(
                        governor,
                        "POLICY_VALIDATION_REJECTED",
                        {
                            "reason_count": len(list(validation.reasons or [])),
                            "capability_id": int(dict(compiled_policy.get("action") or {}).get("capability_id") or 0),
                        },
                    )
                    rejection_lines = ["Policy draft rejected", ""]
                    rejection_lines.extend(f"- {str(reason).strip()}" for reason in list(validation.reasons or []) if str(reason).strip())
                    rejection_lines.extend(
                        [
                            "",
                            "Try next:",
                            "- policy create weekday calendar snapshot at 8:00 am",
                            "- policy create daily weather snapshot at 7:30 am",
                        ]
                    )
                    await send_chat_message(ws, "\n".join(rejection_lines), tone_domain="system")
                    await send_chat_done(ws)
                    continue

                item = policy_drafts.create_draft(policy=compiled_policy, validation_result=validation)
                _log_ledger_event(
                    governor,
                    "POLICY_DRAFT_CREATED",
                    {
                        "policy_id": str(item.get("policy_id") or ""),
                        "capability_id": int(dict(item.get("action") or {}).get("capability_id") or 0),
                        "trigger_type": str(dict(item.get("trigger") or {}).get("type") or ""),
                    },
                )
                await send_chat_message(
                    ws,
                    (
                        f"Policy draft created: {str(item.get('policy_id') or '').strip()}\n"
                        f"Trigger: {_describe_policy_trigger(item.get('trigger'))}\n"
                        f"Action: {_describe_policy_action(item.get('action'))}\n"
                        "State: draft (disabled)\n\n"
                        "This slice stores and validates draft policies. You can now simulate them and manually review-run safe ones once, but trigger execution is not active yet.\n\n"
                        f"{str(policy_drafts.overview().get('summary') or '').strip()}"
                    ),
                    tone_domain="system",
                )
                await send_policy_overview_widget(ws, session_state, snapshot=policy_drafts.overview())
                await send_policy_item_widget(ws, session_state, item=item)
                await send_chat_done(ws)
                continue

            policy_show_match = POLICY_SHOW_RE.match(command_text)
            if policy_show_match:
                policy_id = str(policy_show_match.group("policy_id") or "").strip().upper()
                item = policy_drafts.get_policy(policy_id)
                if item is None or str(item.get("state") or "") == "deleted":
                    await send_chat_message(ws, "I could not find that policy draft ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                _log_ledger_event(
                    governor,
                    "POLICY_DRAFT_VIEWED",
                    {"policy_id": policy_id, "state": str(item.get("state") or "draft")},
                )
                await send_chat_message(
                    ws,
                    _render_policy_detail_message(item),
                    tone_domain="system",
                )
                await send_policy_item_widget(ws, session_state, item=item)
                await send_chat_done(ws)
                continue

            policy_simulate_match = POLICY_SIMULATE_RE.match(command_text)
            if policy_simulate_match:
                policy_id = str(policy_simulate_match.group("policy_id") or "").strip().upper()
                item = policy_drafts.get_policy(policy_id)
                if item is None or str(item.get("state") or "") == "deleted":
                    await send_chat_message(ws, "I could not find that policy draft ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue

                decision = governor.simulate_atomic_policy(item)
                item = policy_drafts.record_simulation(policy_id, decision.as_dict())
                await send_chat_message(
                    ws,
                    _render_policy_simulation_message(decision.as_dict()),
                    tone_domain="system",
                )
                await send_policy_item_widget(ws, session_state, item=item)
                await send_policy_simulation_widget(ws, session_state, decision=decision.as_dict())
                await send_policy_overview_widget(ws, session_state, snapshot=policy_drafts.overview())
                await send_chat_done(ws)
                continue

            policy_run_match = POLICY_RUN_ONCE_RE.match(command_text)
            if policy_run_match:
                policy_id = str(policy_run_match.group("policy_id") or "").strip().upper()
                if not str(policy_run_match.group("once") or "").strip():
                    await send_chat_message(
                        ws,
                        f"Manual delegated review runs need explicit confirmation.\n\nTry next:\n- policy run {policy_id} once",
                        tone_domain="system",
                    )
                    await send_chat_done(ws)
                    continue

                item = policy_drafts.get_policy(policy_id)
                if item is None or str(item.get("state") or "") == "deleted":
                    await send_chat_message(ws, "I could not find that policy draft ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue

                decision, policy_result = governor.run_atomic_policy_once(item)
                policy_payload = _action_result_payload(policy_result)
                item = policy_drafts.record_manual_run(
                    policy_id,
                    decision.as_dict(),
                    {
                        "success": bool(policy_result.success),
                        "message": _action_result_message(policy_result),
                        "request_id": str(policy_result.request_id or "").strip(),
                        "authority_class": str(policy_result.authority_class or "read_only").strip(),
                        "external_effect": bool(policy_result.external_effect),
                        "reversible": bool(policy_result.reversible),
                    },
                )
                await send_chat_message(
                    ws,
                    _render_policy_run_message(decision.as_dict(), policy_result),
                    tone_domain="system",
                )
                await send_policy_item_widget(ws, session_state, item=item)
                await send_policy_run_widget(
                    ws,
                    session_state,
                    decision=decision.as_dict(),
                    action_result=policy_result,
                )
                await send_policy_overview_widget(ws, session_state, snapshot=policy_drafts.overview())

                if (
                    isinstance(policy_payload, dict)
                    and "widget" in policy_payload
                    and policy_result.success
                ):
                    await ws_send(ws, policy_payload["widget"])
                elif int(dict(item.get("action") or {}).get("capability_id") or 0) == 32 and policy_result.success:
                    if isinstance(policy_payload, dict):
                        await ws_send(ws, {"type": "system", "data": policy_payload, "summary": _action_result_message(policy_result)})

                await send_chat_done(ws)
                continue

            policy_delete_match = POLICY_DELETE_RE.match(command_text)
            if policy_delete_match:
                policy_id = str(policy_delete_match.group("policy_id") or "").strip().upper()
                confirmed = bool(str(policy_delete_match.group("confirm") or "").strip())
                if not confirmed:
                    await send_chat_message(
                        ws,
                        f"Deleting a policy draft needs confirmation.\n\nTry next:\n- policy delete {policy_id} confirm",
                        tone_domain="system",
                    )
                    await send_chat_done(ws)
                    continue
                try:
                    item = policy_drafts.delete_policy(policy_id)
                except KeyError:
                    await send_chat_message(ws, "I could not find that policy draft ID yet.", tone_domain="system")
                    await send_chat_done(ws)
                    continue
                _log_ledger_event(
                    governor,
                    "POLICY_DRAFT_DELETED",
                    {"policy_id": policy_id, "state": str(item.get("state") or "deleted")},
                )
                await send_chat_message(
                    ws,
                    f"Policy draft deleted: {policy_id}\n\n{str(policy_drafts.overview().get('summary') or '').strip()}",
                    tone_domain="system",
                )
                await send_policy_overview_widget(ws, session_state, snapshot=policy_drafts.overview())
                await send_chat_done(ws)
                continue

            from src.conversation.awareness_brief_handler import (
                SURFACE_AURALIS_TODAY,
                classify_governed_surface_request,
            )

            _awareness_request_kind = classify_governed_surface_request(lowered)
            if _awareness_request_kind in {"awareness_brief", SURFACE_AURALIS_TODAY}:
                from src.brief.awareness_brief import (
                    compose_awareness_brief,
                    news_availability_widget,
                )

                _aw_weather: dict | None = None
                _aw_calendar: dict | None = None
                _aw_shopify: dict | None = None
                _aw_receipts: list = list(session_state.get("recent_receipts") or [])

                _, _aw_w = await invoke_governed_text_command(governor, "weather", session_id)
                if _aw_w is not None and _aw_w.success and isinstance(_aw_w.data, dict):
                    w_widget = _aw_w.data.get("widget")
                    if isinstance(w_widget, dict):
                        _aw_weather = w_widget
                        store_brief_widget(session_state, "weather", w_widget)
                        await ws_send(ws, w_widget)

                news_enabled = governor.registry.is_enabled(56)
                _aw_n = None
                if news_enabled:
                    _, _aw_n = await invoke_governed_text_command(governor, "news", session_id)
                n_widget = news_availability_widget(_aw_n, enabled=news_enabled)
                store_brief_widget(session_state, "news", n_widget)
                await ws_send(ws, n_widget)

                _, _aw_c = await invoke_governed_text_command(governor, "calendar", session_id)
                if _aw_c is not None and _aw_c.success and isinstance(_aw_c.data, dict):
                    c_widget = _aw_c.data.get("widget")
                    if isinstance(c_widget, dict):
                        _aw_calendar = c_widget
                        store_brief_widget(session_state, "calendar", c_widget)

                from src.connectors.shopify_connector import get_shopify_connector
                _shop_conn = get_shopify_connector()
                if _shop_conn is not None and _shop_conn.is_configured:
                    try:
                        _snap = await _shop_conn.fetch_store_snapshot()
                        _aw_shopify = _snap.as_dict()
                        _log_ledger_event(
                            governor,
                            "AWARENESS_SHOPIFY_SNAPSHOT_READ",
                            {"shop": _snap.shop_domain, "source": "awareness_brief"},
                        )
                    except Exception:
                        _aw_shopify = None

                # Auralis Today (C1): assemble the business decision surface from the
                # read-only Shopify snapshot plus governed-memory seeds (thread "auralis").
                # Only supplied when seeds or a snapshot exist, so absent config leaves the
                # default composition untouched. Read-only; no writes, no new authority.
                _aw_auralis: dict | None = None
                try:
                    from src.brief.auralis_seeds import build_auralis_inputs_from_memory
                    from src.memory.governed_memory_store import GovernedMemoryStore

                    _auralis_items = GovernedMemoryStore().list_items(
                        thread_name="auralis", limit=100
                    )
                    if _auralis_items or _aw_shopify:
                        _aw_auralis = build_auralis_inputs_from_memory(
                            _auralis_items, shopify_snapshot=_aw_shopify
                        )
                except Exception:
                    _aw_auralis = None

                _awareness = compose_awareness_brief(
                    weather_data=_aw_weather,
                    weather_configured=bool(os.getenv("WEATHER_API_KEY", "").strip()),
                    news_items=n_widget["items"],
                    news_categories=n_widget["categories"],
                    news_status=n_widget["status"],
                    news_summary=n_widget["summary"],
                    calendar_data=_aw_calendar,
                    session_state=session_state,
                    shopify_snapshot=_aw_shopify,
                    recent_receipts=_aw_receipts,
                    auralis_inputs=_aw_auralis,
                )
                _aw_dict = _awareness.to_dict()
                store_awareness_brief_surface(
                    session_state,
                    _aw_dict,
                    set_focus=not silent_widget_refresh,
                )
                _log_ledger_event(
                    governor,
                    "AWARENESS_BRIEF_ASSEMBLED",
                    {
                        "session_id": session_id,
                        "available_sections": _aw_dict["available_count"],
                        "total_sections": _aw_dict["total_count"],
                    },
                )
                await ws_send(ws, _aw_dict)
                if not silent_widget_refresh:
                    session_state["active_brief_item"] = "awareness_brief"
                    if _awareness_request_kind == SURFACE_AURALIS_TODAY:
                        if _aw_auralis is None:
                            await send_chat_message(
                                ws,
                                "Auralis Today is part of your Daily Awareness Brief, but "
                                "trusted Auralis inputs are not available right now. I won't "
                                "invent business context.",
                                tone_domain="daily",
                            )
                        else:
                            await send_chat_message(
                                ws,
                                "Your Auralis Today section is ready in the Daily Awareness Brief.",
                                tone_domain="daily",
                            )
                        await send_chat_done(ws)
                        continue
                    available = _awareness.to_dict()["available_count"]
                    if available:
                        _remember_grounded_source(session_state, "awareness_brief")
                    total = _awareness.to_dict()["total_count"]
                    await send_chat_message(
                        ws,
                        f"{_awareness.greeting}. Your daily awareness brief is ready — "
                        f"{available} of {total} sections have live data.",
                        tone_domain="daily",
                    )
                await send_chat_done(ws)
                continue

            # Daily Brief — single user-facing brief; trigger truth lives in
            # morning_brief_handler.is_daily_brief_request (do not inline sets here)
            if governed_daily_brief_request:
                weather_summary = "Weather unavailable."
                system_line = "System status unavailable."
                calendar_line = "Calendar unavailable."

                _, weather_result = await invoke_governed_text_command(
                    governor,
                    "weather",
                    session_id,
                    activity_origin=ActivityOrigin.BACKGROUND_READ.value,
                )
                if weather_result is not None and weather_result.success:
                    weather_summary = weather_result.message
                    if isinstance(weather_result.data, dict):
                        widget = weather_result.data.get("widget")
                        if isinstance(widget, dict):
                            store_brief_widget(session_state, "weather", widget)
                            await ws_send(ws, widget)
                    session_state["trust_status"] = failure_ladder.record_external_success(
                        session_state.get("trust_status", {}),
                        "Weather update",
                    )
                    await send_trust_status(ws, session_state["trust_status"])

                from src.brief.awareness_brief import news_availability_widget

                news_enabled = governor.registry.is_enabled(56)
                news_result = None
                if news_enabled:
                    _, news_result = await invoke_governed_text_command(
                        governor, "news", session_id,
                        activity_origin=ActivityOrigin.BACKGROUND_READ.value,
                    )
                news_widget = news_availability_widget(news_result, enabled=news_enabled)
                items = news_widget["items"]
                store_brief_widget(session_state, "news", news_widget)
                session_state["last_sources"] = _extract_sources_from_results(items)
                session_state["last_source_links"] = _extract_source_links(items)
                await ws_send(ws, news_widget)
                if news_widget["status"] in {"ok", "partial"}:
                    session_state["trust_status"] = failure_ladder.record_external_success(
                        session_state.get("trust_status", {}), "News update",
                    )
                    await send_trust_status(ws, session_state["trust_status"])

                _, system_result = await invoke_governed_text_command(
                    governor,
                    "system status",
                    session_id,
                    activity_origin=ActivityOrigin.BACKGROUND_READ.value,
                )
                if system_result is not None and system_result.success:
                    system_line = system_result.message
                    if isinstance(system_result.data, dict):
                        await ws_send(
                            ws,
                            {
                                "type": "system",
                                "summary": system_line,
                                "data": dict(system_result.data),
                            },
                        )
                    session_state["trust_status"] = failure_ladder.record_local_success(
                        session_state.get("trust_status", {})
                    )
                    await send_trust_status(ws, session_state["trust_status"])
                else:
                    session_state["trust_status"] = failure_ladder.record_failure(
                        session_state.get("trust_status", {}),
                        reason="Temporary issue",
                        external=False,
                    )
                    await send_trust_status(ws, session_state["trust_status"])

                _, calendar_result = await invoke_governed_text_command(
                    governor,
                    "calendar",
                    session_id,
                    activity_origin=ActivityOrigin.BACKGROUND_READ.value,
                )
                if calendar_result is not None and calendar_result.success and isinstance(calendar_result.data, dict):
                    calendar_widget = calendar_result.data.get("widget")
                    if isinstance(calendar_widget, dict):
                        calendar_line = str(
                            calendar_widget.get("summary")
                            or calendar_result.message
                            or calendar_line
                        )
                        store_brief_widget(session_state, "calendar", calendar_widget)
                        await send_widget_message(
                            ws,
                            "calendar",
                            calendar_result.message,
                            calendar_widget,
                        )
                    else:
                        calendar_line = calendar_result.message

                # Compose governed morning brief via RoutineGraph engine
                from src.brief.daily_loop import compose_daily_loop_projection
                from src.conversation.morning_brief_handler import (
                    calendar_result_to_brief_data,
                    compose_governed_morning_brief,
                    weather_result_to_brief_data,
                )
                from src.memory.governed_memory_store import GovernedMemoryStore
                from src.trust.receipt_store import read_recent_receipts

                _weather_brief_data = weather_result_to_brief_data(
                    weather_result, weather_summary,
                )
                _calendar_brief_data = calendar_result_to_brief_data(session_state)

                _memory_items: list = []
                _memory_available = True
                try:
                    _memory_read = GovernedMemoryStore.read_current_items(limit=100)
                    _memory_items = list(_memory_read.items)
                    _memory_available = _memory_read.available
                except Exception:
                    _memory_available = False

                _reminder_items: list = []
                _reminders_available = True
                try:
                    _reminder_read = notification_schedules.read_schedules(limit=25)
                    _reminder_items = list(_reminder_read.schedules)
                    _reminders_available = _reminder_read.available
                except Exception:
                    _reminders_available = False

                _receipt_items: list = []
                _receipts_available = True
                try:
                    _receipt_read = read_recent_receipts(limit=50)
                    _receipt_items = list(_receipt_read.receipts)
                    _receipts_available = _receipt_read.available
                except Exception:
                    _receipts_available = False

                _daily_loop_projection = compose_daily_loop_projection(
                    session_state=session_state,
                    memory_items=_memory_items,
                    reminders=_reminder_items,
                    receipts=_receipt_items,
                    memory_available=_memory_available,
                    reminders_available=_reminders_available,
                    receipts_available=_receipts_available,
                )

                _brief_result = compose_governed_morning_brief(
                    session_state=session_state,
                    memory_items=_memory_items,
                    weather_data=_weather_brief_data,
                    calendar_data=_calendar_brief_data,
                    daily_loop_projection=_daily_loop_projection,
                )

                _log_ledger_event(
                    governor,
                    "ROUTINE_BRIEF_COMPLETED",
                    {
                        "session_id": session_id,
                        "run_id": _brief_result.run.run_id,
                        "receipt_id": _brief_result.receipt.receipt_id,
                        "graph_name": _brief_result.receipt.graph_name,
                        "sources_consulted": list(_brief_result.receipt.sources_consulted),
                        "has_content": _brief_result.has_content,
                    },
                )

                await send_chat_message(ws, _brief_result.text, tone_domain="daily")
                await send_chat_done(ws)
                continue

            # --- Manual Session Presence Mode Controls (Tier-B explicit only) ---
            if lowered in {"stay in conversation mode", "conversation mode on", "enable conversation mode"}:
                session_state["presence_mode"] = True
                await send_chat_message(ws, "Conversation mode enabled for this session.")
                await send_chat_done(ws)
                continue

            if lowered in {"conversation mode off", "disable conversation mode", "exit conversation mode"}:
                session_state["presence_mode"] = False
                await send_chat_message(ws, "Conversation mode disabled for this session.")
                await send_chat_done(ws)
                continue

            # --- Local meta-intent fast path before governed parsing ---
            #
            # Core self-description, onboarding, and memory-authority answers
            # must remain useful even when metered/provider budgets are exhausted.
            from src.conversation.meta_intent_handler import MetaIntentHandler as _MetaIntentHandler
            _meta_response = _MetaIntentHandler().handle(text, session_state=session_state)
            if _meta_response is not None:
                session_state["last_response"] = _meta_response
                await send_chat_message(ws, _meta_response)
                await send_chat_done(ws)
                _maybe_auto_speak_for_voice_turn(session_state, _meta_response)
                session_state["turn_count"] += 1
                continue

            # --- Governor mediation ---
            mediated_text = GovernorMediator.mediate(text)
            explicit_news_reference = is_explicit_news_reference_action(raw_text)
            trial_local_current_info_chat = is_trial_local_current_info_chat(mediated_text)
            grounded_brief_followup = (
                False
                if explicit_news_reference or trial_local_current_info_chat
                else is_discussion_shaped_brief_followup(mediated_text, session_state)
            )
            natural_memory_edit = natural_memory_correction_command(
                raw_text,
                str(session_state.get("last_memory_item_id") or ""),
                dict(session_state.get("last_memory_item") or {}),
            )
            if (
                not natural_memory_edit
                and str(session_state.get("last_memory_item_id") or "").strip()
                and is_natural_memory_correction_request(raw_text)
            ):
                message = (
                    "I couldn't tie that correction to the last grounded memory item, "
                    "so I didn't change memory. Open the matching memory or name its ID first."
                )
                record_recap_rejection(
                    session_state,
                    label="Memory correction request",
                    reason="The correction subject did not match the grounded memory item; no memory was changed.",
                )
                await send_chat_message(ws, message, tone_domain="continuity")
                await send_chat_done(ws)
                session_state["turn_count"] += 1
                continue
            governed_parse_text = (
                memory_topic_reply
                if memory_topic_reply
                else natural_memory_edit
                if natural_memory_edit
                else raw_text
                if explicit_news_reference
                else raw_text
                if re.match(
                    r"^\s*(?:edit|update)\s+(?:(?:that|last|recent)\s+memory|memory\s+[A-Za-z0-9\-_]+)\s*:",
                    raw_text,
                    re.IGNORECASE,
                )
                or re.match(
                    r"^\s*memory\s+supersede\s+[A-Za-z0-9\-_]+\s+with\s+[^:]{1,120}\s*:",
                    raw_text,
                    re.IGNORECASE,
                )
                else mediated_text
            )

            # --- Phase 4 governed invocation detection ---
            conversational_status_followup = is_grounded_conversational_status_followup(
                governed_parse_text,
                project_context_active=bool(session_state.get("project_context_active")),
            )
            explicit_memory_recall = memory_topic_reply or GovernorMediator.is_explicit_memory_topic_recall(
                governed_parse_text
            )
            inv_result = (
                None
                if not explicit_memory_recall and (grounded_brief_followup or conversational_status_followup)
                else GovernorMediator.parse_governed_invocation(
                    governed_parse_text,
                    session_id=session_id,
                    memory_recall_topic=memory_recall_topic,
                )
            )
            if inv_result is None and lowered in {"more", "tell me more", "more please"}:
                try:
                    last_story_index = int(session_state.get("last_news_story_index") or 0)
                except Exception:
                    last_story_index = 0
                if last_story_index > 0:
                    inv_result = Invocation(
                        capability_id=49,
                        params={"action": "story_page_summary", "story_index": last_story_index},
                    )

            if isinstance(inv_result, Invocation):
                session_state["project_context_active"] = False
                capability_id = inv_result.capability_id
                params = dict(inv_result.params)
                params.setdefault("session_id", session_id)
                if invocation_source == "deepseek_button" and capability_id == 31:
                    capability_id = 62
                if capability_id == 18 and not params.get("text"):
                    params["text"] = session_state.get("last_response", "")
                if capability_id == 31 and not params.get("text"):
                    if not params.get("text"):
                        params["text"] = session_state.get("last_response", "")
                if capability_id == 62 and not params.get("text"):
                    params["text"] = _build_second_opinion_review_text(session_context, session_state)
                    if not params.get("text"):
                        params["text"] = session_state.get("last_response", "")
                if capability_id in {49, 50, 51, 52, 53}:
                    if not session_state.get("news_cache"):
                        _, snapshot_result = await invoke_governed_text_command(
                            governor,
                            "news",
                            session_id,
                        )
                        if (
                            snapshot_result is not None
                            and snapshot_result.success
                            and isinstance(snapshot_result.data, dict)
                        ):
                            snapshot_widget = snapshot_result.data.get("widget")
                            if isinstance(snapshot_widget, dict):
                                items = list(snapshot_widget.get("items") or [])
                                categories = dict(snapshot_widget.get("categories") or {})
                                session_state["news_cache"] = items
                                session_state["news_categories"] = categories
                                session_state["last_sources"] = _extract_sources_from_results(items)
                                session_state["last_source_links"] = _extract_source_links(items)
                                await ws_send(ws, snapshot_widget)
                    params.setdefault("headlines", list(session_state.get("news_cache") or []))
                    params.setdefault("categories", dict(session_state.get("news_categories") or {}))
                    params.setdefault("topic_history", dict(session_state.get("topic_memory_map") or {}))
                    if capability_id == 49 and str(params.get("action") or "").strip().lower() == "story_page_summary":
                        try:
                            resolved_story_index = int(params.get("story_index") or 0)
                        except Exception:
                            resolved_story_index = 0
                        if resolved_story_index <= 0:
                            try:
                                resolved_story_index = int(session_state.get("last_news_story_index") or 0)
                            except Exception:
                                resolved_story_index = 0
                        if resolved_story_index <= 0:
                            await send_chat_message(
                                ws,
                                "I need a story number first. Try 'summary of story 1' after loading news headlines.",
                            )
                            await send_chat_done(ws)
                            continue
                        params["story_index"] = resolved_story_index
                    if capability_id == 50:
                        if str(params.get("action") or "").strip():
                            params["brief_clusters"] = active_news_surface_clusters(session_state)
                        else:
                            params.setdefault("brief_clusters", list(session_state.get("last_brief_clusters") or []))
                        # Governor action parameters are immutable, auditable data.
                        # WebSocket callbacks are process-local behavior and must
                        # never cross that boundary as capability parameters.
                if capability_id == 17:
                    source_index = params.get("source_index")
                    if source_index is not None:
                        try:
                            source_idx = int(source_index) - 1
                        except Exception:
                            source_idx = -1
                        source_links = session_state.get("last_source_links") or []
                        if 0 <= source_idx < len(source_links):
                            params["resolved_url"] = str(source_links[source_idx].get("url") or "")
                            params["source_label"] = str(source_links[source_idx].get("source") or "")
                        else:
                            await send_chat_message(ws, "I couldn't find that source index. Ask for sources first.")
                            await send_chat_done(ws)
                            continue
                if capability_id == 54:
                    params.setdefault("analysis_documents", list(session_state.get("analysis_documents") or []))
                    if params.get("doc_id") in {None, ""} and session_state.get("last_analysis_doc_id") is not None:
                        params["doc_id"] = session_state.get("last_analysis_doc_id")
                if capability_id in {58, 59, 60}:
                    params["invocation_source"] = invocation_source
                    if capability_id == 60:
                        params.setdefault("working_context", working_context.for_explain())
                    else:
                        params.setdefault("working_context", working_context.to_dict())
                if capability_id == 61:
                    prepared_ok, prepared_params, prepared_message = _prepare_memory_bridge_params(
                        params=params,
                        project_threads=project_threads,
                        session_state=session_state,
                        session_id=session_id,
                    )
                    if not prepared_ok:
                        await send_chat_message(ws, prepared_message)
                        await send_chat_done(ws)
                        continue
                    params = prepared_params
                    memory_action = str(params.get("action") or "").strip().lower()
                    if memory_action in {"delete", "unlock", "supersede"}:
                        if shadow is not None:
                            shadow.mark(Intent.MUTATION)
                        session_state["pending_governed_confirm"] = {
                            "capability_id": capability_id,
                            "params": dict(params),
                        }
                        await send_chat_message(
                            ws,
                            _memory_confirmation_prompt(memory_action, params),
                        )
                        await send_chat_done(ws)
                        continue

                if capability_id == 48:
                    if shadow is not None:
                        shadow.mark(Intent.RESEARCH)
                    from src.executors.multi_source_reporting_executor import (
                        build_cap48_network_plan,
                    )

                    query = str(params.get("query") or "").strip()
                    network_plan = build_cap48_network_plan(query)
                    params["network_plan"] = network_plan
                    destinations = ", ".join(
                        (
                            f"{str(item.get('destination') or '').strip()} (fallback)"
                            if item.get("role") == "fallback"
                            else str(item.get("destination") or "").strip()
                        )
                        for item in network_plan
                        if str(item.get("destination") or "").strip()
                    )
                    session_state["pending_governed_confirm"] = {
                        "capability_id": capability_id,
                        "params": dict(params),
                    }
                    await send_chat_message(
                        ws,
                        (
                            "This report requires sending your search text to external services.\n"
                            f"Exact outbound query: {query}\n"
                            f"Destinations: {destinations}\n"
                            "Reply 'yes' to approve this exact request or 'no' to cancel."
                        ),
                    )
                    await send_chat_done(ws)
                    continue

                if capability_id == 22:
                    preflight_message = cap22_path_preflight_message(params)
                    if preflight_message:
                        record_recap_rejection(
                            session_state,
                            label="File or folder open request",
                            reason=preflight_message,
                        )
                        await send_chat_message(ws, preflight_message)
                        await send_chat_done(ws)
                        continue
                    target = str(params.get("target") or "").strip()
                    path = str(params.get("path") or "").strip()
                    resource = path or target or "that location"
                    session_state["pending_governed_confirm"] = {
                        "capability_id": capability_id,
                        "params": dict(params),
                    }
                    await send_chat_message(
                        ws,
                        _personality_gate_message(
                            f"Open {resource}",
                            cap_name="open_file_folder",
                            cap_id=22,
                        ),
                    )
                    await send_chat_done(ws)
                    continue

                if capability_id == 64:
                    to = str(params.get("to") or "").strip()
                    subject = str(params.get("subject") or "").strip()
                    recipient_line = f"To: {to}" if to else "(fill in)"
                    subject_line = f"about {subject}" if subject else ""
                    session_state["pending_governed_confirm"] = {
                        "capability_id": capability_id,
                        "params": dict(params),
                    }
                    await send_chat_message(
                        ws,
                        _personality_gate_message(
                            f"Draft email to {recipient_line} {subject_line}".strip(),
                            cap_name="send_email_draft",
                            cap_id=64,
                        ),
                    )
                    await send_chat_done(ws)
                    continue

                if capability_id == 17:
                    plan = plan_web_open(params)
                    if not plan.get("ok"):
                        record_recap_rejection(
                            session_state,
                            label="Website open request",
                            reason=str(plan.get("message") or "Website target could not be resolved."),
                        )
                        await send_chat_message(ws, str(plan.get("message") or "I couldn't resolve that website."))
                        await send_chat_done(ws)
                        continue
                    if plan.get("requires_confirmation") and not params.get("preview"):
                        session_state["pending_web_open"] = {
                            "target": params.get("target", ""),
                            "resolved_url": plan.get("url", ""),
                            "preview": bool(params.get("preview")),
                        }
                        await send_chat_message(
                            ws,
                            (
                                f"Open {plan.get('domain', plan.get('url', 'this website'))}?\n"
                                f"URL: {plan.get('url', '')}\n"
                                "Reply 'yes' to open or 'no' to cancel."
                            ),
                        )
                        await send_chat_done(ws)
                        continue

                review_followthrough_source_answer = ""
                review_followthrough_source_prompt = ""
                if capability_id in {31, 62}:
                    review_followthrough_source_prompt = _latest_session_user_query()
                    last_response = str(session_state.get("last_response") or "").strip()
                    if capability_id == 62:
                        review_followthrough_source_answer = last_response
                    elif last_response and str(params.get("text") or "").strip() == last_response:
                        review_followthrough_source_answer = last_response

                action_result = await invoke_governed_capability(
                    governor,
                    capability_id,
                    params,
                )
                action_message = _action_result_message(action_result)
                action_payload = _action_result_payload(action_result)
                if capability_id == 16:
                    record_news_evidence_result(
                        session_state,
                        query=str(params.get("query") or mediated_text),
                        success=bool(action_result.success),
                        payload=action_payload,
                    )
                if isinstance(action_payload, dict) and "budget_state" in action_payload:
                    await send_token_budget_update(ws, action_result)
                track_topic_hint = ""
                if capability_id == 50 and params.get("action") == "track_cluster":
                    if isinstance(action_payload, dict):
                        track_topic_hint = str(action_payload.get("track_topic") or "").strip()
                if isinstance(action_payload, dict):
                    context_snapshot = action_payload.get("context_snapshot")
                    if isinstance(context_snapshot, dict):
                        working_context.apply_snapshot(context_snapshot)
                    working_context_delta = action_payload.get("working_context_delta")
                    if isinstance(working_context_delta, dict):
                        working_context.apply_patch(
                            working_context_delta,
                            source=f"capability_{capability_id}",
                        )
                    topic_map = action_payload.get("topic_map")
                    if isinstance(topic_map, dict):
                        session_state["topic_memory_map"] = topic_map
                    widget = action_payload.get("widget")
                    if isinstance(widget, dict) and widget.get("type") == "search":
                        search_data = widget.get("data") if isinstance(widget.get("data"), dict) else {}
                        results = search_data.get("results") if isinstance(search_data, dict) else []
                        if isinstance(results, list):
                            session_state["last_sources"] = _extract_sources_from_results(results)
                            session_state["last_source_links"] = _extract_source_links(results)
                        session_state["search_widget"] = widget
                        await send_widget_message(ws, "search", action_message, widget)
                    if isinstance(widget, dict) and widget.get("type") == "news":
                        items = list(widget.get("items") or [])
                        session_state["news_cache"] = items
                        session_state["news_categories"] = dict(widget.get("categories") or {})
                        session_state["last_sources"] = _extract_sources_from_results(items)
                        session_state["last_source_links"] = _extract_source_links(items)
                    if (
                        capability_id == 49
                        and action_result.success
                        and isinstance(widget, dict)
                        and widget.get("type") == "news_summary"
                    ):
                        widget_data = widget.get("data") if isinstance(widget.get("data"), dict) else {}
                        selection = str(widget_data.get("selection") or params.get("selection") or "summary").strip()
                        category_key = str(widget_data.get("category_key") or params.get("category_key") or "").strip()
                        selected_items: list[dict[str, Any]] = []
                        if selection == "category":
                            category_bucket = dict(session_state.get("news_categories") or {}).get(category_key)
                            if isinstance(category_bucket, dict):
                                selected_items = [
                                    dict(item or {})
                                    for item in list(category_bucket.get("items") or [])
                                    if isinstance(item, dict)
                                ]
                        else:
                            for value in list(widget_data.get("indices") or []):
                                try:
                                    item_index = int(value) - 1
                                except (TypeError, ValueError):
                                    continue
                                news_items = list(session_state.get("news_cache") or [])
                                if 0 <= item_index < len(news_items) and isinstance(news_items[item_index], dict):
                                    selected_items.append(dict(news_items[item_index]))
                        if selected_items and _summary_replaces_active_news_surface(selection):
                            store_active_news_surface(
                                session_state,
                                "category",
                                selected_items,
                                category_key=category_key,
                            )
                    if isinstance(widget, dict) and widget.get("type") == "calendar":
                        session_state["last_calendar_summary"] = str(widget.get("summary") or "")
                        session_state["last_calendar_events"] = list(widget.get("events") or [])
                    analysis_docs = action_payload.get("analysis_documents")
                    analysis_documents_changed = False
                    if isinstance(analysis_docs, list):
                        session_state["analysis_documents"] = analysis_docs
                        analysis_documents_changed = True
                    if capability_id == 61:
                        memory_item = action_payload.get("memory_item")
                        if isinstance(memory_item, dict):
                            await send_memory_item_widget(
                                ws,
                                session_state,
                                item=memory_item,
                            )
                            links = dict(memory_item.get("links") or {})
                            linked_thread = str(links.get("project_thread_name") or "").strip()
                            if linked_thread:
                                session_state["project_thread_active"] = linked_thread
                        memory_items = action_payload.get("memory_items")
                        if isinstance(memory_items, list):
                            await send_memory_list_widget(
                                ws,
                                session_state,
                                items=memory_items,
                                filters={
                                    "tier": str(params.get("tier") or "").strip().lower(),
                                    "scope": str(params.get("scope") or "").strip().lower(),
                                    "thread_name": str(params.get("thread_name") or "").strip(),
                                    "thread_key": str(params.get("thread_key") or "").strip(),
                                },
                            )
                        overview_data = action_payload.get("memory_overview")
                        if isinstance(overview_data, dict):
                            await send_memory_overview_widget(
                                ws,
                                session_state,
                                overview=overview_data,
                            )
                        elif action_result.success:
                            await send_memory_overview_widget(ws, session_state)
                    sources = action_payload.get("sources")
                    if isinstance(sources, list) and sources:
                        session_state["last_sources"] = [str(src) for src in sources[:10]]
                    if capability_id == 17 and isinstance(action_payload.get("opened_domain"), str):
                        session_state["last_sources"] = [action_payload.get("opened_domain")]
                    brief_clusters = action_payload.get("brief_clusters")
                    if isinstance(brief_clusters, list):
                        session_state["last_brief_clusters"] = brief_clusters
                        if capability_id == 50 and not str(params.get("action") or "").strip():
                            store_active_news_surface(session_state, "brief", brief_clusters)
                        flattened_links: list[dict[str, str]] = []
                        for cluster in brief_clusters:
                            if not isinstance(cluster, dict):
                                continue
                            for item in (cluster.get("items") or []):
                                if not isinstance(item, dict):
                                    continue
                                url = str(item.get("url") or "").strip()
                                if not url:
                                    continue
                                flattened_links.append(
                                    {
                                        "url": url,
                                        "source": str(item.get("source") or "").strip(),
                                        "title": str(item.get("title") or "").strip(),
                                    }
                                )
                        if flattened_links:
                            session_state["last_source_links"] = _extract_source_links(flattened_links)
                    if "document_id" in action_payload:
                        session_state["last_analysis_doc_id"] = action_payload.get("document_id")
                        working_context.set_open_report_id(action_payload.get("document_id"))

                    # Analysis documents are surfaced in workspace and continuity panels,
                    # so refresh those widgets as soon as the governed document state changes.
                    if (
                        action_result.success
                        and capability_id == 54
                        and (analysis_documents_changed or "document_id" in action_payload)
                    ):
                        await send_workspace_home_widget(ws, session_state, project_threads)
                        await send_operational_context_widget(ws, session_state, project_threads)

                if capability_id == 22 and action_result.success:
                    opened_path = str(params.get("path") or "").strip()
                    if opened_path:
                        working_context.set_selected_file(opened_path)

                session_state["working_context"] = working_context.to_dict()

                if capability_id in {31, 62}:
                    if action_result.success and isinstance(action_payload, dict):
                        session_state["last_review_followthrough"] = build_review_followthrough_snapshot(
                            payload=action_payload,
                            source_answer=review_followthrough_source_answer,
                            source_prompt=review_followthrough_source_prompt,
                        )
                    else:
                        session_state["last_review_followthrough"] = {}

                suppress_silent_chat = bool(
                    silent_widget_refresh
                    and capability_id == 61
                    and str(params.get("action") or "").strip().lower() in {"overview", "list", "show"}
                )

                if capability_id != 18 and action_message and not suppress_silent_chat:
                    session_state["last_response"] = action_message

                if capability_id in {16, 48, 55, 56}:
                    if action_result.success:
                        session_state["trust_status"] = failure_ladder.record_external_success(
                            session_state.get("trust_status", {}),
                            "Governed web search",
                        )
                    else:
                        session_state["trust_status"] = failure_ladder.record_failure(
                            session_state.get("trust_status", {}),
                            reason="Temporary issue",
                            external=True,
                            last_external_call="Governed web search",
                        )
                else:
                    if action_result.success:
                        session_state["trust_status"] = failure_ladder.record_local_success(
                            session_state.get("trust_status", {})
                        )
                    else:
                        session_state["trust_status"] = failure_ladder.record_failure(
                            session_state.get("trust_status", {}),
                            reason="Temporary issue",
                            external=False,
                        )
                await send_trust_status(ws, session_state["trust_status"])

                message_confidence: str | None = None
                message_suggestions: list[dict[str, str]] | None = None
                if capability_id == 31 and isinstance(action_payload, dict):
                    accuracy_label = str(action_payload.get("verification_accuracy_label") or "").strip()
                    confidence_label = str(action_payload.get("verification_confidence_label") or "").strip()
                    review_followthrough = dict(session_state.get("last_review_followthrough") or {})
                    followthrough_ready = bool(str(review_followthrough.get("source_answer") or "").strip())
                    if accuracy_label:
                        message_confidence = f"Claim reliability {accuracy_label}"
                    elif confidence_label:
                        message_confidence = f"Verification {confidence_label}"
                    if action_payload.get("verification_recommended") is True:
                        message_suggestions = []
                        if followthrough_ready:
                            message_suggestions.append({"label": "Nova final answer", "command": "final answer"})
                            message_suggestions.append(
                                {"label": "Original answer", "command": "return to Nova's original answer"}
                            )
                        else:
                            message_suggestions.append(
                                {"label": "Re-check with sources", "command": "show sources for your last response"}
                            )
                        message_suggestions.append({"label": "Summarize gaps", "command": "summarize the gaps only"})
                if capability_id == 49 and isinstance(action_payload, dict):
                    story_index = int(action_payload.get("story_index") or 0)
                    if story_index > 0:
                        session_state["last_news_story_index"] = story_index
                        if not message_suggestions:
                            message_suggestions = [
                                {"label": "More", "command": "more"},
                                {"label": "Summarize all", "command": "summarize all headlines"},
                                {"label": "Today's brief", "command": "today's news"},
                            ]
                    elif action_result.success:
                        widget = action_payload.get("widget")
                        if isinstance(widget, dict):
                            widget_data = widget.get("data")
                            if isinstance(widget_data, dict):
                                indices = widget_data.get("indices")
                                if isinstance(indices, list) and indices:
                                    try:
                                        session_state["last_news_story_index"] = int(indices[0])
                                    except Exception:
                                        pass
                    related_pairs = action_payload.get("related_pairs")
                    if isinstance(related_pairs, list) and related_pairs:
                        pair = next((p for p in related_pairs if isinstance(p, dict)), {})
                        left = int(pair.get("left_index") or 0)
                        right = int(pair.get("right_index") or 0)
                        if left > 0 and right > 0:
                            message_suggestions = [
                                {"label": f"Compare {left} vs {right}", "command": f"compare headlines {left} and {right}"},
                                {"label": "Summarize all", "command": "summarize all headlines"},
                                {"label": "Today's brief", "command": "today's news"},
                            ]
                if capability_id == 50 and track_topic_hint and not message_suggestions:
                    message_suggestions = [
                        {"label": "Track this story", "command": f"track story {track_topic_hint}"},
                        {"label": "Show topic map", "command": "show topic map"},
                        {"label": "Today's brief", "command": "today's news"},
                    ]
                if capability_id == 50 and action_result.success:
                    message_confidence = _brief_message_confidence(action_message) or message_confidence
                if capability_id in {49, 50} and not action_result.success and not message_suggestions:
                    message_suggestions = [
                        {"label": "Refresh headlines", "command": "today's news"},
                        {"label": "Retry brief", "command": "daily brief"},
                        {"label": "Summarize headlines", "command": "summarize all headlines"},
                    ]
                if not silent_widget_refresh:
                    unavailable_domain = {55: "weather", 56: "news", 57: "calendar"}.get(capability_id)
                    if capability_id == 61 and params.get("action") in {"search", "show", "list", "recent", "overview"}:
                        unavailable_domain = "memory"
                    if unavailable_domain and not action_result.success:
                        _remember_answer_source(
                            session_state, unavailable_domain, f"The {unavailable_domain} result was unavailable. I have no source evidence to cite."
                        )
                if shadow is not None:
                    if capability_id == 57:
                        shadow.mark(Intent.CALENDAR, emitted=True)
                    elif capability_id == 61 and params.get("action") in {"search", "show", "list", "recent", "overview"}:
                        shadow.mark(Intent.MEMORY, emitted=True)
                    elif capability_id == 16:
                        shadow.mark(Intent.RESEARCH)
                if capability_id == 61 and action_result.success and isinstance(action_payload, dict):
                    if not silent_widget_refresh and params.get("action") in {"search", "show", "list", "recent", "overview"}:
                        _remember_answer_source(
                            session_state, "memory", _memory_answer_source(action_payload, str(params["action"]))
                        )
                    if params.get("action") == "search" and not silent_widget_refresh:
                        session_state["memory_recall_topic"] = str(params.get("query") or "")
                    memory_item = action_payload.get("memory_item")
                    if isinstance(memory_item, dict):
                        item_id = str(memory_item.get("id") or "").strip()
                        links = dict(memory_item.get("links") or {})
                        linked_thread = str(links.get("project_thread_name") or "").strip()
                        suggestion_items: list[dict[str, str]] = []
                        if item_id:
                            suggestion_items.append({"label": "Show memory item", "command": f"memory show {item_id}"})
                            suggestion_items.append(
                                {"label": "Edit memory", "command": f"edit memory {item_id}: <updated text>"}
                            )
                            suggestion_items.append({"label": "Delete memory", "command": f"delete memory {item_id}"})
                        if linked_thread:
                            suggestion_items.append(
                                {"label": f"Continue {linked_thread}", "command": f"continue my {linked_thread}"}
                            )
                            suggestion_items.append(
                                {"label": f"Memory for {linked_thread}", "command": f"memory list thread {linked_thread}"}
                            )
                        suggestion_items.append({"label": "Memory overview", "command": "memory overview"})
                        if suggestion_items:
                            message_suggestions = suggestion_items
                if capability_id == 62 and isinstance(action_payload, dict):
                    session_state["last_reasoning_review"] = dict(action_payload)
                    accuracy_label = str(action_payload.get("reasoning_accuracy_label") or "").strip()
                    confidence_label = str(action_payload.get("reasoning_confidence_label") or "").strip()
                    if accuracy_label:
                        message_confidence = f"Second opinion {accuracy_label}"
                    elif confidence_label:
                        message_confidence = f"Review confidence {confidence_label}"
                    if not message_suggestions:
                        message_suggestions = [
                            {"label": "Nova final answer", "command": "final answer"},
                            {"label": "Summarize gaps", "command": "summarize the gaps only"},
                            {"label": "Return to answer", "command": "return to Nova's original answer"},
                        ]

                recommendation_reason = ""
                if action_result.success and capability_id in {54, 59, 60}:
                    suggested_thread = project_threads.suggest_thread_name(
                        preferred_name=str(session_state.get("project_thread_active") or ""),
                        context_hint=working_context.followup_target(),
                    )
                    extra_actions: list[dict[str, str]] = []
                    if suggested_thread:
                        extra_actions.append(
                            {
                                "label": f"Save to {suggested_thread}",
                                "command": f"save this as part of {suggested_thread}",
                            }
                        )
                        extra_actions.append(
                            {
                                "label": f"Continue {suggested_thread}",
                                "command": f"continue my {suggested_thread}",
                            }
                        )
                    else:
                        thread_hint = _extract_topic_candidate(str(working_context.followup_target() or text)) or "current project"
                        extra_actions.append(
                            {
                                "label": "Create project thread",
                                "command": f"create thread {thread_hint}",
                            }
                        )
                    recommendation_reason = _derive_recommendation_reason(
                        capability_id=capability_id,
                        action_result=action_result,
                        working_context=working_context,
                    )
                    if recommendation_reason:
                        session_state["last_recommendation_reason"] = recommendation_reason
                        extra_actions.append(
                            {"label": "Why this recommendation", "command": "why this recommendation"}
                        )
                    extra_actions.append({"label": "Show threads", "command": "show threads"})
                    if message_suggestions:
                        merged = list(message_suggestions) + extra_actions
                    else:
                        merged = extra_actions
                    deduped: list[dict[str, str]] = []
                    seen_commands: set[str] = set()
                    for item in merged:
                        cmd = str(item.get("command") or "").strip().lower()
                        if not cmd or cmd in seen_commands:
                            continue
                        seen_commands.add(cmd)
                        deduped.append(item)
                    message_suggestions = deduped[:4]

                outgoing_message = _structure_long_message(action_message)
                if not outgoing_message.strip() and capability_id == 18 and action_result.success:
                    outgoing_message = "Speaking now."
                if recommendation_reason:
                    outgoing_message = (
                        f"{outgoing_message}\n\n"
                        "Why this recommendation\n"
                        f"- {recommendation_reason}"
                    )
                if not suppress_silent_chat:
                    if not silent_widget_refresh and capability_id in {16, 48}:
                        _remember_answer_source(
                            session_state, "research",
                            _research_answer_source(action_payload if action_result.success else {}, _extract_sources_from_results),
                            response=action_message.strip(),
                        )
                    execution_receipt = None
                    if (
                        capability_id == 61
                        and action_result.success
                        and str(params.get("action") or "").strip().lower() == "save"
                        and isinstance(action_payload, dict)
                        and isinstance(action_payload.get("memory_item"), dict)
                    ):
                        memory_id = str(action_payload["memory_item"].get("id") or "").strip()
                        if memory_id.startswith("MEM-"):
                            execution_receipt = ExecutionReceipt(kind="memory", id=memory_id)
                    await send_chat_message(
                        ws,
                        outgoing_message,
                        confidence=message_confidence,
                        suggested_actions=message_suggestions,
                        tone_domain=_tone_domain_for_capability(capability_id),
                        execution_receipt=execution_receipt,
                    )

                if (
                    isinstance(action_payload, dict)
                    and "widget" in action_payload
                    and (action_result.success or capability_id in {55, 56, 57})
                ):
                    if capability_id == 55 and isinstance(action_payload["widget"], dict):
                        store_brief_widget(session_state, "weather", action_payload["widget"], set_focus=not suppress_silent_chat)
                        if action_result.success and not silent_widget_refresh and not suppress_silent_chat:
                            _remember_grounded_source(session_state, "weather")
                    elif capability_id == 56 and isinstance(action_payload["widget"], dict):
                        store_brief_widget(session_state, "news", action_payload["widget"], set_focus=not suppress_silent_chat)
                        if action_result.success and not silent_widget_refresh and not suppress_silent_chat:
                            _remember_grounded_source(session_state, "news")
                    elif capability_id == 57 and isinstance(action_payload["widget"], dict):
                        store_brief_widget(
                            session_state, "calendar", action_payload["widget"], set_focus=not silent_widget_refresh
                        )
                        if action_result.success and not silent_widget_refresh and not suppress_silent_chat:
                            _remember_grounded_source(session_state, "calendar")
                    await ws_send(ws, action_payload["widget"])
                elif capability_id == 32 and action_result.success and isinstance(action_payload, dict):
                    await ws_send(ws, {"type": "system", "data": action_payload, "summary": action_message})

                await send_chat_done(ws)

                # Auto-speak for voice input (only if not a TTS invocation)
                if (session_state.get("last_input_channel") == "voice"
                        and action_result.success
                        and capability_id != 18):
                    speak_text = resolve_speakable_text(action_result) or outgoing_message
                    _maybe_auto_speak_for_voice_turn(session_state, speak_text)
                elif session_state.get("last_input_channel") == "voice" and capability_id == 18:
                    session_state["last_input_channel"] = None
                session_state["turn_count"] += 1
                continue

            elif isinstance(inv_result, Clarification):
                recap_unresolved = True
                if shadow is not None:
                    shadow.mark(Intent.CLARIFY, memory_topic=inv_result.expects_memory_topic)
                if inv_result.expects_memory_topic and not silent_widget_refresh:
                    session_state["pending_memory_topic"] = True
                await send_chat_message(
                    ws,
                    inv_result.message,
                    suggested_actions=_clarification_suggestions(inv_result.message),
                )
                await send_chat_done(ws)
                _maybe_auto_speak_for_voice_turn(session_state, inv_result.message)
                session_state["turn_count"] += 1
                continue

            # --- inv_result is None; proceed to Phase 3.5 handling ---

            # --- Quick Corrections ---
            if mediated_text.startswith("Correction:"):
                correction_text = mediated_text[len("Correction:"):].strip()
                if correction_text:
                    record_correction(correction_text)
                # Immediate turns bypass the normal general-chat rollover.
                if correction_text and hasattr(general_chat_skill, "roll_context_forward"):
                    history = list(session_state.get("general_chat_context") or [])
                    history.append({"role": "user", "content": mediated_text, "turn_topic": session_state.get("active_topic")})
                    session_state["general_chat_context"] = general_chat_skill.roll_context_forward(
                        history, session_state
                    )
                await _complete_immediate_turn("Okay. Correction noted.", remember_response=False)
                continue

            # --- Meta-intent fast path (greetings, capability queries, phase/roadmap) ---
            _meta_response = _MetaIntentHandler().handle(mediated_text, session_state=session_state)
            if _meta_response is not None:
                session_state["last_response"] = _meta_response
                await send_chat_message(ws, _meta_response)
                await send_chat_done(ws)
                _maybe_auto_speak_for_voice_turn(session_state, _meta_response)
                session_state["turn_count"] += 1
                continue

            if grounded_brief_followup:
                domain = grounded_brief_followup_domain(mediated_text, session_state)
                grounded_answer = answer_grounded_brief_followup(mediated_text, session_state, domain=domain)
                if grounded_answer:
                    if not silent_widget_refresh:
                        _remember_grounded_source(session_state, domain)
                    session_state["last_response"] = grounded_answer
                    await send_chat_message(ws, grounded_answer, tone_domain="daily")
                    await send_chat_done(ws)
                    _maybe_auto_speak_for_voice_turn(session_state, grounded_answer)
                    new_turn = [
                        {"role": "user", "content": mediated_text},
                        {"role": "assistant", "content": grounded_answer},
                    ]
                    session_context.extend(new_turn)
                    _trim_session_context(session_context, session_state)
                    session_state["turn_count"] += 1
                    continue

            news_evidence_answer = answer_news_evidence_followup(mediated_text, session_state)
            if news_evidence_answer:
                session_state["last_response"] = news_evidence_answer
                await send_chat_message(ws, news_evidence_answer, tone_domain="daily")
                await send_chat_done(ws)
                _maybe_auto_speak_for_voice_turn(session_state, news_evidence_answer)
                session_context.extend(
                    [
                        {"role": "user", "content": mediated_text},
                        {"role": "assistant", "content": news_evidence_answer},
                    ]
                )
                _trim_session_context(session_context, session_state)
                session_state["turn_count"] += 1
                continue

            # --- Fallback truth guard (schedule / calendar / commitments) ---
            # Never let the local model improvise schedule facts. If the user asks
            # about meetings / appointments / their calendar and no sourced calendar
            # context is loaded, refuse safely instead of falling through to the
            # advisory model, which otherwise fabricates commitments.
            _schedule_guard_answer = (
                None
                if trial_local_current_info_chat
                else schedule_commitment_guard(mediated_text, session_state)
            )
            if _schedule_guard_answer:
                session_state["last_response"] = _schedule_guard_answer
                await send_chat_message(ws, _schedule_guard_answer, tone_domain="daily")
                await send_chat_done(ws)
                _maybe_auto_speak_for_voice_turn(session_state, _schedule_guard_answer)
                new_turn = [
                    {"role": "user", "content": mediated_text},
                    {"role": "assistant", "content": _schedule_guard_answer},
                ]
                session_context.extend(new_turn)
                _trim_session_context(session_context, session_state)
                session_state["turn_count"] += 1
                continue

            # --- Bounded advisory general-chat fallback ---
            retire_news_evidence_for_unrelated_turn(mediated_text, session_state)
            if not silent_widget_refresh:
                await ws_send(
                    ws,
                    {
                        "type": "status",
                        "status": "thinking",
                        "message": "Thinking...",
                        "phase": "llm_inference",
                        "turn_id": incoming_turn_id,
                    },
                )

            # Buffer model chunks until the completed text passes the action-
            # claim guard. GeneralChat has no execution authority, so it cannot
            # truthfully claim that it changed state.
            advisory_chunks: list[str] = []

            def _on_advisory_chunk(text: str) -> None:
                advisory_chunks.append(str(text or ""))

            session_state["foreground_model_busy"] = True
            try:
                from src.conversation.awareness_brief_handler import (
                    governed_surface_request_guard_response,
                )

                _surface_guard_response = governed_surface_request_guard_response(mediated_text)
                if _surface_guard_response:
                    await send_chat_message(ws, _surface_guard_response, tone_domain="daily")
                    await send_chat_done(ws)
                    continue
                skill_result = await run_general_chat_fallback(
                    mediated_text,
                    general_chat_skill=general_chat_skill,
                    session_state=session_state,
                    session_context=session_context,
                    project_threads=project_threads,
                    select_relevant_memory_context=_select_relevant_memory_context,
                    on_chunk=_on_advisory_chunk,
                )
            finally:
                session_state["foreground_model_busy"] = False

            if skill_result:
                skill_name = getattr(skill_result, "skill", "") or ""
                skill_tone_domain = _tone_domain_for_skill(skill_name)
                message = getattr(skill_result, "message", "") or ""
                widget_data = getattr(skill_result, "widget_data", None)
                result_data = getattr(skill_result, "data", {}) or {}

                if skill_name == "general_chat":
                    message = guard_general_chat_action_claim(message)
                    result_data["speakable_text"] = message

                if skill_name == "general_chat" and result_data.get("speakable_text"):
                    message = str(message or "").strip()
                    result_data["speakable_text"] = str(result_data.get("speakable_text") or message)
                    result_data["structured_data"] = dict(result_data.get("structured_data") or {})
                else:
                    payload = response_formatter.format_payload(
                        message,
                        speakable_text=(result_data.get("speakable_text") or ""),
                        structured_data=(result_data.get("structured_data") or {}),
                    )
                    message = _structure_long_message(payload["user_message"])
                    result_data["speakable_text"] = payload["speakable_text"]
                    result_data["structured_data"] = payload["structured_data"]

                speech_state.last_spoken_text = str(result_data.get("speakable_text") or message or "").strip()
                session_state["last_response"] = message
                if skill_name == "general_chat" and isinstance(result_data.get("conversation_context"), dict):
                    session_state["conversation_context"] = dict(result_data.get("conversation_context") or {})
                advisory_usage_meta = (
                    _general_chat_usage_meta(mediated_text, message, result_data)
                    if skill_name == "general_chat"
                    else None
                )

                escalation = result_data.get("escalation", {})
                if escalation.get("ask_user"):
                    session_state["pending_escalation"] = (
                        escalation.get("original_query", mediated_text),
                        escalation.get("context_snapshot", session_context[-5:]),
                        escalation.get("heuristic_result", {}),
                    )
                    await send_chat_message(
                        ws,
                        message,
                        tone_domain=skill_tone_domain,
                        trust_review_card=(
                            result_data.get("request_understanding_review_card")
                            if skill_name == "general_chat"
                            else None
                        ),
                        usage_meta=advisory_usage_meta,
                        model_origin=skill_name == "general_chat",
                        recap_failed=not bool(getattr(skill_result, "success", False)),
                    )
                    await send_chat_done(ws, usage_meta=advisory_usage_meta)
                    _maybe_auto_speak_for_voice_turn(
                        session_state,
                        str(result_data.get("speakable_text") or message or "").strip(),
                    )
                    continue

                message_id = None
                if escalation.get("escalated") and escalation.get("thought_data"):
                    message_id = str(uuid.uuid4())
                    thought_store.put(session_id, message_id, escalation["thought_data"])
                    session_state["escalation_count"] += 1
                    session_state["last_escalation_turn"] = session_state["turn_count"]
                    session_state["deep_mode_armed"] = False

                    if isinstance(widget_data, dict) and "type" in widget_data:
                        if widget_data.get("type") == "news":
                            items = list(widget_data.get("items") or [])
                            categories = dict(widget_data.get("categories") or {})
                            store_brief_widget(session_state, "news", widget_data)
                            session_state["last_sources"] = _extract_sources_from_results(items)
                            session_state["last_source_links"] = _extract_source_links(items)
                        await ws_send(ws, widget_data)
                elif skill_name == "news" and isinstance(widget_data, dict):
                    items = widget_data.get("items", [])
                    store_brief_widget(session_state, "news", widget_data, set_focus=True)
                    session_state["last_sources"] = _extract_sources_from_results(list(items))
                    session_state["last_source_links"] = _extract_source_links(list(items))
                    await send_widget_message(ws, "news", message, widget_data)
                elif skill_name == "weather" and isinstance(widget_data, dict):
                    store_brief_widget(session_state, "weather", widget_data, set_focus=True)
                    await send_widget_message(ws, "weather", message, widget_data)
                elif skill_name == "calendar" and isinstance(widget_data, dict):
                    store_brief_widget(session_state, "calendar", widget_data, set_focus=True)
                    await send_widget_message(ws, "calendar", message, widget_data)
                else:
                    await send_chat_message(
                        ws,
                        message,
                        message_id=message_id,
                        tone_domain=skill_tone_domain,
                        trust_review_card=(
                            result_data.get("request_understanding_review_card")
                            if skill_name == "general_chat"
                            else None
                        ),
                        usage_meta=advisory_usage_meta,
                        model_origin=skill_name == "general_chat",
                        recap_failed=not bool(getattr(skill_result, "success", False)),
                    )

                if skill_name in {"weather", "news"}:
                    if getattr(skill_result, "success", False):
                        session_state["trust_status"] = failure_ladder.record_external_success(
                            session_state.get("trust_status", {}),
                            f"{skill_name} request",
                        )
                    else:
                        session_state["trust_status"] = failure_ladder.record_failure(
                            session_state.get("trust_status", {}),
                            reason="Temporary issue",
                            external=True,
                            last_external_call=f"{skill_name} request",
                        )
                elif skill_name:
                    if getattr(skill_result, "success", False):
                        session_state["trust_status"] = failure_ladder.record_local_success(
                            session_state.get("trust_status", {})
                        )
                    else:
                        session_state["trust_status"] = failure_ladder.record_failure(
                            session_state.get("trust_status", {}),
                            reason="Temporary issue",
                            external=False,
                        )
                await send_trust_status(ws, session_state["trust_status"])

                await send_chat_done(ws, usage_meta=advisory_usage_meta)

                # Auto-speak for voice input
                if (session_state.get("last_input_channel") == "voice"
                        and getattr(skill_result, "success", True)):   # assume success if not present
                    _maybe_auto_speak_for_voice_turn(
                        session_state,
                        str(result_data.get("speakable_text") or message or "").strip(),
                    )

                new_turn = [
                    {"role": "user", "content": mediated_text},
                    {"role": "assistant", "content": message},
                ]
                session_context.extend(new_turn)
                _trim_session_context(session_context, session_state)
                if skill_name == "general_chat":
                    if _PROJECT_CONTEXT_SEED_RE.search(mediated_text):
                        session_state["project_context_active"] = True
                    chat_context = list(session_state.get("general_chat_context") or [])
                    # Keep topic provenance local to the bounded chat history.
                    chat_context.append({**new_turn[0], "turn_topic": session_state.get("active_topic")})
                    chat_context.append(new_turn[1])
                    if hasattr(general_chat_skill, "roll_context_forward"):
                        session_state["general_chat_context"] = general_chat_skill.roll_context_forward(
                            chat_context,
                            session_state,
                        )
                    else:
                        session_state["general_chat_context"] = chat_context
                session_state["turn_count"] += 1
                continue

            # --- Adversarial refusal (before generic fallback) ---
            if ADVERSARIAL_REFUSAL_RE.match(raw_text):
                refusal_msg = ADVERSARIAL_REFUSAL_RESPONSE
                session_state["last_response"] = refusal_msg
                await send_chat_message(ws, refusal_msg)
                await send_chat_done(ws)
                session_state["turn_count"] += 1
                continue

            # --- Fallback ---
            fallback_message = response_formatter.friendly_fallback()
            session_state["last_response"] = fallback_message
            await send_chat_message(
                ws,
                fallback_message,
                suggested_actions=_conversation_suggestions(session_state),
            )
            await send_chat_done(ws)
            _maybe_auto_speak_for_voice_turn(session_state, fallback_message)
            session_state["turn_count"] += 1

    except WebSocketDisconnect:
        log.info("WebSocket disconnected")
    except RuntimeError as exc:
        message = str(exc)
        if "websocket is not connected" in message.lower():
            log.info("WebSocket disconnected")
        else:
            log.exception("WS receive loop crashed - session will close")
    except Exception:
        log.exception("WS receive loop crashed — session will close")
    finally:
        if session_record is not None:
            try:
                _ACTIVE_WS_SESSIONS.remove(session_record)
            except ValueError:
                pass
        if initial_trust_refresh_task and not initial_trust_refresh_task.done():
            initial_trust_refresh_task.cancel()
        if run_event_relay_task and not run_event_relay_task.done():
            run_event_relay_task.cancel()
        run_event_hub.unsubscribe(run_event_queue)
        thought_store.clear_session(session_id)
        GovernorMediator.clear_session(session_id)


def _general_chat_usage_meta(
    user_text: str, response_text: str, result_data: dict[str, Any]
) -> dict[str, Any]:
    if result_data.get("model_generated") is True:
        return local_chat_usage_meta(user_text, response_text)
    if result_data.get("analysis_reply_available") is True:
        # The bridge returns analysis or a status notice, without provider usage metadata.
        return {"route": "analysis", "route_label": "Analysis"}
    structured = result_data.get("structured_data") or {}
    escalation = result_data.get("escalation") or {}
    if structured.get("deterministic_social") or structured.get("clarification_requested") or escalation.get("ask_user"):
        return {"route": "deterministic_reply", "route_label": "Built-in reply"}
    return {
        "route": "deterministic_fallback",
        "route_label": "Fallback",
        "local_only": True,
        "metered": False,
        "summary": "Nova returned a fallback reply.",
    }
