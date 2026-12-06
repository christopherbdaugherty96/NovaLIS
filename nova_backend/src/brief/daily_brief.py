"""Daily Brief synthesis module.

Assembles a structured on-demand daily brief from session state, memory,
recent action receipts, weather, calendar, and email data. Deterministic
and non-authorizing: no LLM calls, no capability invocations, no external
effects within this module. External data (weather, calendar) must be
fetched by the caller and injected as parameters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from src.actions.action_result import ActionResult
from src.brief.recommendations import select_next_actions
from src.cognition.cognitive_layer_contract import (
    CognitiveResult,
    validate_cognitive_result,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_ITEMS_PER_SECTION = 5
_MAX_RECEIPT_LABEL_LEN = 80
_RECEIPT_LABEL_MAP: dict[str, str] = {
    "ACTION_COMPLETED": "action completed",
    "ACTION_ATTEMPTED": "action attempted",
    "EMAIL_DRAFT_CREATED": "email draft created",
    "EMAIL_DRAFT_FAILED": "email draft failed",
    "OPENCLAW_AGENT_RUN_COMPLETED": "OpenClaw run completed",
    "OPENCLAW_ACTION_APPROVED": "OpenClaw action approved",
    "OPENCLAW_ACTION_DENIED": "OpenClaw action denied",
    "MEMORY_ITEM_SAVED": "memory saved",
    "MEMORY_ITEM_DELETED": "memory deleted",
    "SCREEN_CAPTURE_COMPLETED": "screen captured",
    "POLICY_EXECUTION_COMPLETED": "policy executed",
    "POLICY_EXECUTION_BLOCKED": "policy blocked",
}

_INTENT_PATTERNS = (
    re.compile(r"\b(daily\s+brief|morning\s+brief|day\s+brief)\b", re.IGNORECASE),
    re.compile(r"\bwhat(?:'s| is)\s+(?:on\s+(?:my|the|your)?\s*)?(?:agenda|schedule|plate|today)\b", re.IGNORECASE),
    re.compile(r"\b(brief\s+me|catch\s+me\s+up|where\s+(am|are)\s+(i|we)|what\s+should\s+i\s+(do|focus))\b", re.IGNORECASE),
    re.compile(r"\b(open\s+loops?|what(?:'s|\s+is)\s+open|what(?:'s|\s+is)\s+pending)\b", re.IGNORECASE),
)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

class BriefConfidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class BriefSection:
    title: str
    items: tuple[str, ...]
    confidence: BriefConfidence = BriefConfidence.MEDIUM
    source_label: str = ""

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("BriefSection title must not be empty.")
        if not 0 <= len(self.items) <= _MAX_ITEMS_PER_SECTION * 2:
            raise ValueError(f"BriefSection items out of expected range: {len(self.items)}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "items": list(self.items),
            "confidence": self.confidence.value,
            "source_label": self.source_label,
        }

    @property
    def is_empty(self) -> bool:
        return not self.items


@dataclass(frozen=True)
class DailyBrief:
    """
    Assembled daily brief. Non-authorizing: does not execute, route through
    Governor, or call any capability. Read-only synthesis only.
    """

    date_covered: str
    timestamp_utc: str
    sections: tuple[BriefSection, ...]
    summary: str = ""
    confidence: BriefConfidence = BriefConfidence.LOW
    sources_consulted: tuple[str, ...] = ()

    # Non-authorizing invariants — must always be False
    execution_performed: bool = False
    authorization_granted: bool = False

    def __post_init__(self) -> None:
        if self.execution_performed or self.authorization_granted:
            raise ValueError(
                "DailyBrief is non-authorizing: execution_performed and "
                "authorization_granted must both be False."
            )
        if not self.date_covered.strip():
            raise ValueError("DailyBrief date_covered must not be empty.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "date_covered": self.date_covered,
            "timestamp_utc": self.timestamp_utc,
            "summary": self.summary,
            "confidence": self.confidence.value,
            "sections": [s.to_dict() for s in self.sections],
            "sources_consulted": list(self.sources_consulted),
            "execution_performed": False,
            "authorization_granted": False,
        }

    def to_speakable(self) -> str:
        if self.summary:
            return self.summary
        parts: list[str] = []
        for section in self.sections:
            if section.is_empty:
                continue
            parts.append(f"{section.title}: {', '.join(section.items[:3])}.")
        return " ".join(parts) if parts else "No brief data available."

    @property
    def has_content(self) -> bool:
        return any(not s.is_empty for s in self.sections)


# ---------------------------------------------------------------------------
# Assembly helpers
# ---------------------------------------------------------------------------

def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_label() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _clean(value: Any, *, limit: int = 200) -> str:
    text = str(value or "").strip()
    return text[:limit] if len(text) > limit else text


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _section_confidence(items: list[str]) -> BriefConfidence:
    if len(items) >= 3:
        return BriefConfidence.HIGH
    if len(items) >= 1:
        return BriefConfidence.MEDIUM
    return BriefConfidence.LOW


def _build_today_focus(
    session_state: dict[str, Any],
    working_context: dict[str, Any] | None,
) -> BriefSection:
    items: list[str] = []

    task_goal = _clean(
        (working_context or {}).get("task_goal")
        or session_state.get("task_goal")
        or session_state.get("active_topic")
        or ""
    )
    if task_goal:
        items.append(task_goal)

    active_app = _clean((working_context or {}).get("active_app") or "")
    if active_app and active_app not in items:
        items.append(f"Active: {active_app}")

    conv_topic = _clean(_as_dict(session_state.get("conversation_context")).get("topic") or "")
    if conv_topic and conv_topic not in items:
        items.append(f"Topic: {conv_topic}")

    return BriefSection(
        title="Today's Focus",
        items=tuple(items[:_MAX_ITEMS_PER_SECTION]),
        confidence=_section_confidence(items),
        source_label="session",
    )


def _build_weather(weather_data: dict[str, Any] | None) -> BriefSection:
    """Build a weather section from pre-fetched WeatherService data."""
    if not isinstance(weather_data, dict) or not weather_data:
        return BriefSection(
            title="Weather",
            items=(),
            confidence=BriefConfidence.LOW,
            source_label="weather",
        )

    status = str(weather_data.get("status") or "")
    connected = bool(weather_data.get("connected"))

    if not connected or status in {"not_configured", "unavailable", "error"}:
        hint = _clean(weather_data.get("setup_hint") or weather_data.get("message") or "", limit=120)
        if not hint and status == "error":
            hint = "Weather data is temporarily unavailable."
        items = (hint,) if hint else ()
        return BriefSection(
            title="Weather",
            items=items,
            confidence=BriefConfidence.LOW,
            source_label="weather",
        )

    summary = _clean(weather_data.get("summary") or "", limit=160)
    forecast = _clean(weather_data.get("forecast") or "", limit=120)
    alerts = [_clean(a, limit=100) for a in (weather_data.get("alerts") or []) if str(a).strip()]

    items: list[str] = []
    if summary:
        items.append(summary)
    if forecast and forecast not in items:
        items.append(forecast)
    items.extend(f"Alert: {a}" for a in alerts[:2])

    return BriefSection(
        title="Weather",
        items=tuple(items[:_MAX_ITEMS_PER_SECTION]),
        confidence=BriefConfidence.HIGH if items else BriefConfidence.LOW,
        source_label="weather",
    )


def _build_calendar(calendar_data: dict[str, Any] | None) -> BriefSection:
    """Build a calendar section from pre-fetched CalendarSkill data."""
    if not isinstance(calendar_data, dict) or not calendar_data:
        return BriefSection(
            title="Calendar",
            items=(),
            confidence=BriefConfidence.LOW,
            source_label="calendar",
        )

    connected = bool(calendar_data.get("connected"))
    status = str(calendar_data.get("status") or "")

    if not connected or status in {"not_connected", "unavailable", "error"}:
        if status == "error":
            hint = _clean(
                calendar_data.get("message") or "Calendar is temporarily unavailable.",
                limit=120,
            )
        else:
            hint = _clean(
                calendar_data.get("setup_hint")
                or "Add a local .ics file in Settings to enable calendar.",
                limit=120,
            )
        return BriefSection(
            title="Calendar",
            items=(hint,),
            confidence=BriefConfidence.LOW,
            source_label="calendar",
        )

    events = list(calendar_data.get("events") or [])
    items: list[str] = []
    for event in events[:_MAX_ITEMS_PER_SECTION]:
        if not isinstance(event, dict):
            continue
        time_label = _clean(event.get("time") or "", limit=20)
        title = _clean(event.get("title") or "Untitled", limit=80)
        entry = f"{time_label} — {title}" if time_label else title
        if entry:
            items.append(entry)

    incomplete = (calendar_data.get("coverage") or {}).get("complete") is False
    if incomplete:
        items.append("Calendar coverage is incomplete.")
    elif not items:
        scope = str(calendar_data.get("scope") or "today")
        items = [f"Nothing on your calendar {scope}."]

    return BriefSection(
        title="Calendar",
        items=tuple(items),
        confidence=BriefConfidence.HIGH if events and not incomplete else BriefConfidence.MEDIUM,
        source_label=_clean(calendar_data.get("source_label") or "calendar", limit=40),
    )


def _build_important_emails(important_emails: list[dict[str, Any]] | None) -> BriefSection:
    """
    Placeholder section for important emails.

    Will return live data once an email connector is configured.
    Currently returns a not-configured notice so the brief UI can show
    the section with a setup prompt.
    """
    emails = _as_list(important_emails)
    if emails:
        items: list[str] = []
        for email in emails[:_MAX_ITEMS_PER_SECTION]:
            if not isinstance(email, dict):
                continue
            sender = _clean(email.get("sender") or "", limit=40)
            subject = _clean(email.get("subject") or "No subject", limit=80)
            entry = f"{sender}: {subject}" if sender else subject
            if entry:
                items.append(entry)
        if items:
            return BriefSection(
                title="Important Emails",
                items=tuple(items),
                confidence=BriefConfidence.HIGH,
                source_label="email",
            )

    return BriefSection(
        title="Important Emails",
        items=("Email connector not configured. Connect Gmail or IMAP in Settings.",),
        confidence=BriefConfidence.LOW,
        source_label="email_placeholder",
    )


def _build_next_actions(memory_items: list[dict[str, Any]]) -> BriefSection:
    actions: list[str] = []
    for item in memory_items:
        if not isinstance(item, dict):
            continue
        category = _clean(item.get("category") or item.get("type") or "")
        content = _clean(item.get("content") or item.get("text") or "")
        if not content:
            continue
        if category.lower() in {"action", "task", "todo", "next_action", "next"}:
            actions.append(content)
        if len(actions) >= _MAX_ITEMS_PER_SECTION:
            break

    return BriefSection(
        title="Top Next Actions",
        items=tuple(actions),
        confidence=_section_confidence(actions),
        source_label="memory",
    )


def _build_open_loops(memory_items: list[dict[str, Any]]) -> BriefSection:
    loops: list[str] = []
    seen: set[str] = set()
    for item in memory_items:
        if not isinstance(item, dict):
            continue
        category = _clean(item.get("category") or item.get("type") or "")
        content = _clean(item.get("content") or item.get("text") or "")
        if not content or content in seen:
            continue
        if category.lower() in {"open_loop", "loop", "open", "pending", "unresolved"}:
            loops.append(content)
            seen.add(content)
        if len(loops) >= _MAX_ITEMS_PER_SECTION:
            break

    return BriefSection(
        title="Open Loops",
        items=tuple(loops),
        confidence=_section_confidence(loops),
        source_label="memory",
    )


def _build_recent_decisions(memory_items: list[dict[str, Any]]) -> BriefSection:
    decisions: list[str] = []
    for item in memory_items:
        if not isinstance(item, dict):
            continue
        category = _clean(item.get("category") or item.get("type") or "")
        content = _clean(item.get("content") or item.get("text") or "")
        if not content:
            continue
        if category.lower() in {"decision", "choice", "resolved", "decided"}:
            decisions.append(content)
        if len(decisions) >= _MAX_ITEMS_PER_SECTION:
            break

    return BriefSection(
        title="Recent Decisions",
        items=tuple(decisions),
        confidence=_section_confidence(decisions),
        source_label="memory",
    )


def _build_memory_reminders(memory_items: list[dict[str, Any]]) -> BriefSection:
    reminders: list[str] = []
    for item in memory_items:
        if not isinstance(item, dict):
            continue
        category = _clean(item.get("category") or item.get("type") or "")
        content = _clean(item.get("content") or item.get("text") or "")
        if not content:
            continue
        if category.lower() in {"reminder", "note", "remember", "context", "preference"}:
            reminders.append(content)
        if len(reminders) >= _MAX_ITEMS_PER_SECTION:
            break

    return BriefSection(
        title="Memory Reminders",
        items=tuple(reminders),
        confidence=_section_confidence(reminders),
        source_label="memory",
    )


def _action_receipt_state(receipt: dict[str, Any]) -> str:
    if str(receipt.get("event_type") or "") != "ACTION_COMPLETED":
        return ""
    outcome_state = str(receipt.get("outcome_state") or "").strip().lower()
    status = str(receipt.get("status") or "").strip().lower()
    if outcome_state == "rejected":
        return "rejected"
    if outcome_state == "failed":
        return "failed"
    if outcome_state == "unknown_unverified":
        return "unknown_unverified"
    if status in {"rejected", "refused"}:
        return "rejected"
    if status == "failed" or receipt.get("success") is False:
        return "failed"
    if outcome_state == "accepted_unverified":
        return "accepted_unverified"
    return "completed"


def _build_recent_receipts(recent_receipts: list[dict[str, Any]]) -> BriefSection:
    labels: list[str] = []
    for receipt in recent_receipts:
        if not isinstance(receipt, dict):
            continue
        event_type = str(receipt.get("event_type") or "")
        action_state = _action_receipt_state(receipt)
        if action_state == "rejected":
            label = "action rejected"
        elif action_state == "failed":
            label = "action failed"
        elif action_state == "accepted_unverified":
            label = "action accepted; outcome unverified"
        elif action_state == "unknown_unverified":
            label = "action outcome unknown; not verified"
        else:
            label = _RECEIPT_LABEL_MAP.get(event_type, event_type.lower().replace("_", " "))
        if not label.strip():
            continue
        ts = str(receipt.get("timestamp_utc") or "")
        detail = _clean(
            receipt.get("capability_name")
            or receipt.get("outcome_reason")
            or receipt.get("message")
            or "",
            limit=60,
        )
        entry = f"{label}: {detail}" if detail else label
        if ts:
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                entry = f"{dt.strftime('%H:%M')} — {entry}"
            except ValueError:
                pass
        if entry not in labels:
            labels.append(entry)
        if len(labels) >= _MAX_ITEMS_PER_SECTION:
            break

    if not labels:
        return BriefSection(
            title="Recent Actions",
            items=("No recent receipts found.",),
            confidence=BriefConfidence.LOW,
            source_label="receipts",
        )

    return BriefSection(
        title="Recent Actions",
        items=tuple(labels),
        confidence=BriefConfidence.HIGH,
        source_label="receipts",
    )


def _build_blocked_items(memory_items: list[dict[str, Any]]) -> BriefSection:
    blocked: list[str] = []
    for item in memory_items:
        if not isinstance(item, dict):
            continue
        category = _clean(item.get("category") or item.get("type") or "")
        content = _clean(item.get("content") or item.get("text") or "")
        if not content:
            continue
        if category.lower() in {"blocked", "blocker", "stuck", "waiting", "dependency"}:
            blocked.append(content)
        if len(blocked) >= _MAX_ITEMS_PER_SECTION:
            break

    return BriefSection(
        title="Blocked Items",
        items=tuple(blocked),
        confidence=_section_confidence(blocked),
        source_label="memory",
    )


_ACTION_PREFIXES = ("resolve:", "continue:", "inspect failed action:", "inspect:")


def _action_core(text: str) -> str:
    """Strip known action prefixes so deduplication is content-based, not wording-based."""
    lower = text.strip().lower()
    for prefix in _ACTION_PREFIXES:
        if lower.startswith(prefix):
            return text[len(prefix):].strip()
    return text.strip()


def _build_session_state(session_state: dict[str, Any]) -> BriefSection:
    """Surface active conversation continuity fields from session_state.

    Draws from conversation_context (topic, user_goal, mode, open_loops,
    recent_recommendations). Returns an empty section when the context is
    absent so the brief renders cleanly without any data.
    """
    conv_ctx = _as_dict(session_state.get("conversation_context"))
    items: list[str] = []

    topic = _clean(conv_ctx.get("topic") or session_state.get("active_topic") or "", limit=120)
    if topic:
        items.append(f"Topic: {topic}")

    user_goal = _clean(conv_ctx.get("user_goal") or "", limit=120)
    if user_goal and user_goal != topic:
        items.append(f"Goal: {user_goal}")

    mode = _clean(conv_ctx.get("mode") or "", limit=40)
    if mode:
        items.append(f"Mode: {mode}")

    conv_loops = [
        _clean(s, limit=120)
        for s in list(conv_ctx.get("open_loops") or [])
        if str(s).strip()
    ]
    for loop in conv_loops[:3]:
        items.append(f"Open: {loop}")

    conv_recs = [
        _clean(s, limit=120)
        for s in list(conv_ctx.get("recent_recommendations") or [])
        if str(s).strip()
    ]
    for rec in conv_recs[:2]:
        items.append(f"Rec: {rec}")

    filled = len(items)
    confidence = (
        BriefConfidence.HIGH if filled >= 3
        else BriefConfidence.MEDIUM if filled >= 1
        else BriefConfidence.LOW
    )
    return BriefSection(
        title="Session State",
        items=tuple(items[:_MAX_ITEMS_PER_SECTION]),
        confidence=confidence,
        source_label="session_context",
    )


def _build_recommended_next_step(
    next_actions: BriefSection,
    open_loops: BriefSection,
    session_state: dict[str, Any],
    recent_receipts: list[dict[str, Any]],
    memory_items: list[dict[str, Any]],
) -> BriefSection:
    items: list[str] = []

    # Memory-based priority: first explicit next action > first memory open loop
    if next_actions.items:
        items.append(next_actions.items[0])
    elif open_loops.items:
        items.append(f"Resolve: {open_loops.items[0]}")

    # Fill remaining slots with deterministic suggestions from continuity state
    if len(items) < 3:
        conv_loops = [
            str(s).strip()
            for s in list(_as_dict(session_state.get("conversation_context")).get("open_loops") or [])
            if str(s).strip()
        ]
        suggestions = select_next_actions(
            open_loops=conv_loops,
            memory_items=memory_items,
            recent_receipts=recent_receipts,
            session_state=session_state,
            max_suggestions=3 - len(items),
        )
        existing_cores = {_action_core(s).lower() for s in items}
        for suggestion in suggestions:
            candidate = suggestion.action
            if _action_core(candidate).lower() not in existing_cores:
                items.append(candidate)
                existing_cores.add(_action_core(candidate).lower())

    confidence = BriefConfidence.MEDIUM if items else BriefConfidence.LOW
    return BriefSection(
        title="Recommended Next Step",
        items=tuple(items[:3]),
        confidence=confidence,
        source_label="synthesis",
    )


def _overall_confidence(sections: list[BriefSection]) -> BriefConfidence:
    filled = [s for s in sections if not s.is_empty]
    if not filled:
        return BriefConfidence.LOW
    high_count = sum(1 for s in filled if s.confidence == BriefConfidence.HIGH)
    if high_count >= 2:
        return BriefConfidence.HIGH
    if len(filled) >= 2:
        return BriefConfidence.MEDIUM
    return BriefConfidence.LOW


def _build_summary(sections: list[BriefSection], date: str) -> str:
    filled = [s for s in sections if not s.is_empty]
    if not filled:
        return f"No brief data available for {date}."
    parts = []
    for section in filled[:3]:
        first = section.items[0] if section.items else ""
        if first:
            parts.append(first)
    if not parts:
        return f"Brief assembled for {date}."
    return f"For {date}: " + ". ".join(parts) + "."


# ---------------------------------------------------------------------------
# Public composition function
# ---------------------------------------------------------------------------

def compose_daily_brief(
    *,
    session_state: dict[str, Any] | None = None,
    memory_items: list[dict[str, Any]] | None = None,
    recent_receipts: list[dict[str, Any]] | None = None,
    working_context: dict[str, Any] | None = None,
    weather_data: dict[str, Any] | None = None,
    calendar_data: dict[str, Any] | None = None,
    important_emails: list[dict[str, Any]] | None = None,
) -> DailyBrief:
    """
    Assemble a DailyBrief from available data sources.

    All inputs are optional — returns a valid (possibly sparse) brief on
    any combination of missing data. Never raises on missing or malformed input.

    External data (weather_data, calendar_data, important_emails) must be
    fetched by the caller and injected here. This function is synchronous
    and produces no external effects.
    """
    _session = _as_dict(session_state)
    _memory = _as_list(memory_items)
    _receipts = _as_list(recent_receipts)
    _ctx = _as_dict(working_context)

    today = _today_label()
    now = _utc_now()

    focus = _build_today_focus(_session, _ctx)
    session_state_section = _build_session_state(_session)
    weather = _build_weather(weather_data)
    calendar = _build_calendar(calendar_data)
    emails = _build_important_emails(important_emails)
    next_actions = _build_next_actions(_memory)
    open_loops = _build_open_loops(_memory)
    decisions = _build_recent_decisions(_memory)
    reminders = _build_memory_reminders(_memory)
    receipts_section = _build_recent_receipts(_receipts)
    blocked = _build_blocked_items(_memory)
    recommended = _build_recommended_next_step(
        next_actions,
        open_loops,
        _session,
        _receipts,
        _memory,
    )

    all_sections = (
        focus,
        session_state_section,
        weather,
        calendar,
        emails,
        next_actions,
        open_loops,
        decisions,
        reminders,
        receipts_section,
        blocked,
        recommended,
    )

    sources: list[str] = []
    if _memory:
        sources.append("memory")
    if _receipts:
        sources.append("receipts")
    if _session:
        sources.append("session")
    if _ctx:
        sources.append("working_context")
    if isinstance(weather_data, dict) and weather_data.get("connected"):
        sources.append("weather")
    if isinstance(calendar_data, dict) and calendar_data.get("connected"):
        sources.append("calendar")

    confidence = _overall_confidence(list(all_sections))
    summary = _build_summary(list(all_sections), today)

    return DailyBrief(
        date_covered=today,
        timestamp_utc=now,
        sections=all_sections,
        summary=summary,
        confidence=confidence,
        sources_consulted=tuple(sources),
    )


# ---------------------------------------------------------------------------
# Output adapters
# ---------------------------------------------------------------------------

def brief_to_cognitive_result(brief: DailyBrief) -> CognitiveResult:
    """Convert a DailyBrief to a CognitiveResult for cognition pipeline use."""
    key_points = tuple(
        f"{s.title}: {s.items[0]}"
        for s in brief.sections
        if not s.is_empty
    )
    confidence_float = {"high": 0.85, "medium": 0.60, "low": 0.35}[brief.confidence.value]

    result = CognitiveResult(
        summary=brief.summary or brief.to_speakable(),
        key_points=key_points,
        supporting_sources=brief.sources_consulted,
        confidence=confidence_float,
        module_name="daily_brief",
        diagnostics={
            "date_covered": brief.date_covered,
            "sections_with_content": sum(1 for s in brief.sections if not s.is_empty),
            "total_sections": len(brief.sections),
        },
    )
    validate_cognitive_result(result)
    return result


def brief_to_action_result(brief: DailyBrief, *, request_id: str = "") -> ActionResult:
    """Wrap a DailyBrief in a governance-aware ActionResult."""
    return ActionResult.ok(
        message=f"Daily brief assembled for {brief.date_covered}.",
        speakable_text=brief.to_speakable(),
        structured_data=brief.to_dict(),
        request_id=request_id or None,
        authority_class="read_only",
        external_effect=False,
        reversible=True,
        risk_level="low",
    )


# ---------------------------------------------------------------------------
# Intent detection helper
# ---------------------------------------------------------------------------

def is_daily_brief_request(query: str) -> bool:
    """Return True if the query is asking for a daily brief."""
    normalized = str(query or "").strip()
    return any(pattern.search(normalized) for pattern in _INTENT_PATTERNS)
