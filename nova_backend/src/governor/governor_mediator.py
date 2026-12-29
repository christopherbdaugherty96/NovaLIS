# src/governor/governor_mediator.py

from __future__ import annotations

import os
import platform
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any, Dict, Optional, Union

from src.conversation.local_conversation_summary import LOCAL_CONVERSATION_SUMMARY_RE

if TYPE_CHECKING:
    from src.actions.action_result import ActionResult
    from src.governor.governor import Governor

PENDING_CLARIFICATION_TTL_SECONDS = 60.0
MAX_PENDING_CLARIFICATIONS = 10_000
MIN_CLARIFICATION_QUERY_CHARS = 2
MAX_CLARIFICATION_QUERY_CHARS = 500
ENABLED_CAP_CACHE_TTL_SECONDS = 5.0

_pending_clarification: Dict[str, tuple[int, float]] = {}
_enabled_capability_ids_cache: frozenset[int] | None = None
_enabled_capability_ids_cache_at = 0.0
_enabled_capability_ids_cache_profile = ""
_state_lock = threading.RLock()

TRIAL_DISABLED_CAPABILITY_LABELS: dict[int, str] = {
    16: "Web search",
    17: "Opening websites",
    18: "Speech output",
    19: "Volume control",
    20: "Media control",
    21: "Brightness control",
    22: "Opening files and folders",
    31: "Response verification",
    32: "System diagnostics",
    48: "Research reports",
    49: "Headlines",
    50: "Intelligence briefs",
    51: "Topic memory maps",
    52: "Story tracking",
    53: "Story views",
    54: "Analysis documents",
    55: "Weather",
    56: "News",
    57: "Calendar",
    58: "Screen capture",
    59: "Screen analysis",
    60: "Explain-anything",
    62: "External reasoning",
    63: "OpenClaw",
    64: "Email drafting",
    65: "Shopify reports",
}


def _evict_expired_pending_clarifications(now: float | None = None) -> None:
    t = monotonic() if now is None else now
    with _state_lock:
        stale = [
            session_id
            for session_id, (_, created_at) in _pending_clarification.items()
            if t - created_at > PENDING_CLARIFICATION_TTL_SECONDS
        ]
        for session_id in stale:
            _pending_clarification.pop(session_id, None)

        if len(_pending_clarification) <= MAX_PENDING_CLARIFICATIONS:
            return

        overflow = len(_pending_clarification) - MAX_PENDING_CLARIFICATIONS
        oldest = sorted(_pending_clarification.items(), key=lambda item: item[1][1])[:overflow]
        for session_id, _ in oldest:
            _pending_clarification.pop(session_id, None)


def _pop_pending_clarification(session_id: str | None) -> tuple[int, float] | None:
    if not session_id:
        return None
    with _state_lock:
        return _pending_clarification.pop(session_id, None)


def _set_pending_clarification(session_id: str | None, capability_id: int) -> None:
    if not session_id:
        return
    with _state_lock:
        _pending_clarification[session_id] = (capability_id, monotonic())


def _load_enabled_capability_ids() -> frozenset[int]:
    global _enabled_capability_ids_cache
    global _enabled_capability_ids_cache_at
    global _enabled_capability_ids_cache_profile
    now = monotonic()
    current_profile = str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip() or "default"
    with _state_lock:
        if (
            _enabled_capability_ids_cache is not None
            and (now - _enabled_capability_ids_cache_at) <= ENABLED_CAP_CACHE_TTL_SECONDS
            and _enabled_capability_ids_cache_profile == current_profile
        ):
            return _enabled_capability_ids_cache

    try:
        from src.governor.capability_registry import CapabilityRegistry

        registry = CapabilityRegistry()
    except Exception:
        with _state_lock:
            _enabled_capability_ids_cache = frozenset()
            _enabled_capability_ids_cache_at = now
            _enabled_capability_ids_cache_profile = current_profile
            return _enabled_capability_ids_cache

    enabled_ids = frozenset(
        int(cap.id)
        for cap in registry.all_capabilities()
        if registry.is_enabled(cap.id)
    )
    with _state_lock:
        _enabled_capability_ids_cache = enabled_ids
        _enabled_capability_ids_cache_at = now
        _enabled_capability_ids_cache_profile = current_profile
        return enabled_ids


def _invocation_if_enabled(capability_id: int, params: Dict[str, Any]) -> Invocation | Clarification | None:
    if capability_id in _load_enabled_capability_ids():
        return Invocation(capability_id=capability_id, params=params)
    if str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() == "trial":
        label = TRIAL_DISABLED_CAPABILITY_LABELS.get(capability_id, "That feature")
        return Clarification(
            capability_id=capability_id,
            message=f"{label} isn't available in this trial version.",
        )
    return None


def _platform_supports_volume_action(action: str) -> bool:
    command = (action or "").strip().lower()
    system = platform.system()
    if command in {"up", "down", "set"}:
        return system in {"Linux", "Darwin", "Windows"}
    if command in {"mute", "unmute"}:
        return system in {"Linux", "Darwin"} or (system == "Windows" and os.getenv("NOVA_CORE_AUDIO") == "1")
    return False


def _platform_supports_media_action(action: str) -> bool:
    command = (action or "").strip().lower()
    if command not in {"play", "pause", "resume"}:
        return False
    return platform.system() in {"Linux", "Darwin"}


def normalize_intent_apostrophes(text: str) -> str:
    """Normalize apostrophes in a matching copy, leaving request content intact."""
    return text.translate(str.maketrans({"‘": "'", "’": "'", "ʼ": "'"}))


def _normalize_spoken_request(text: str) -> str:
    normalized = re.sub(
        r"^\s*(?:hey|hi|okay|ok)[\s,.\-!?:;]*nova\b[\s,.\-!?:;]*",
        "",
        str(text or ""),
        flags=re.IGNORECASE,
    )
    # Also strip standalone "nova" at the start (e.g. "nova show me the news")
    normalized = re.sub(r"^\s*nova\b[\s,.\-!?:;]*", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"^\s*(?:can|could|would|will|do)\s+you\s+", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"^\s*please\s+", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\s+please\s*$", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\b(\d{1,3})\s*(?:percent|%)\b", r"\1", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized

SEARCH_RE = re.compile(
    r"^\s*(?:search(?:\s+for)?|look\s+up|find\s+me|find\s+(?:me\s+)?(?:information|info|details|facts)\s+(?:about|on))\s+(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
TRIAL_EXPLICIT_WEB_SEARCH_RE = re.compile(
    r"^\s*(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|google)\b",
    re.IGNORECASE,
)
TRIAL_NETWORK_UNAVAILABLE_RESPONSE = (
    "Web search and weather are not available in this trial version."
)
PRIVATE_GOOGLE_DRIVE_SOURCE_RE = re.compile(
    r"\b(?:"
    r"(?:my|our)\s+(?:google\s+)?drive"
    r"|(?:my|our)\s+(?:files?|documents?)\s+(?:in|on)\s+(?:google\s+)?drive"
    r")\b",
    re.IGNORECASE,
)
PRIVATE_GOOGLE_DRIVE_SEARCH_RESPONSE = (
    "Google Drive access isn't enabled in Nova yet. I didn't search the public web, "
    "and no Drive data was accessed."
)
PRIVATE_GOOGLE_CALENDAR_SEARCH_RESPONSE = (
    "Google Calendar access isn't enabled in Nova yet. I didn't search the public web, "
    "and no private Calendar data was accessed."
)
PRIVATE_GOOGLE_CALENDAR_SOURCE_RE = re.compile(
    r"\bgoogle\s+calendar\b",
    re.IGNORECASE,
)
PUBLIC_GOOGLE_CALENDAR_INFO_RE = re.compile(
    r"\b(?:pricing|price|cost|software|app|api|features?|documentation|docs|help|tutorial|integration)\b",
    re.IGNORECASE,
)


def is_private_google_drive_search(text: str) -> bool:
    """Identify an explicit search of the owner's private Google Drive source."""
    search_match = SEARCH_RE.match(str(text or "").strip())
    if not search_match:
        return False
    query = _normalize_search_query(search_match.group("q"))
    return bool(PRIVATE_GOOGLE_DRIVE_SOURCE_RE.search(query))


def is_private_google_calendar_search(text: str) -> bool:
    """Identify a private Google Calendar data request without claiming access."""
    clean = str(text or "").strip()
    search_match = SEARCH_RE.match(clean)
    if not search_match:
        return False
    query = _normalize_search_query(search_match.group("q"))
    if not PRIVATE_GOOGLE_CALENDAR_SOURCE_RE.search(query):
        return False
    return not bool(PUBLIC_GOOGLE_CALENDAR_INFO_RE.search(query))


SOURCE_RELIABILITY_RE = re.compile(
    r"^\s*analy[sz]e\s+source\s+reliability\s+(?:for|of|on)\s+(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
INTEL_RESEARCH_RE = re.compile(
    r"^\s*(?:research|analy[sz]e|create\s+(?:an?\s+)?intelligence\s+brief(?:\s+(?:on|about))?|intelligence\s+brief\s+(?:on|about)|report)\s+(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
NATURAL_RESEARCH_RE = re.compile(
    r"^\s*(?:what(?:'s| is)\s+going on with|tell me about|help me understand|explain\s+(?!section\b))\s+(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
WHY_RESEARCH_RE = re.compile(
    r"^\s*why\s+(?:is|are)\s+(?P<q>.+?)\s+(?:down|dropping|falling|up|rising)\s*$",
    re.IGNORECASE,
)
CURRENT_INFO_QUESTION_RE = re.compile(
    r"^\s*(?:what|who|when|where|why|how)\b.+\b(?:latest|current|recent|today|yesterday|news|update|updates|changed|happening|happened|price|forecast|status|(?:live|on)\s+right\s+now)\b.*\s*$",
    re.IGNORECASE,
)
# Availability questions need both an explicit time marker and an availability
# predicate; a bare time word must not turn local or conceptual intent into search.
CURRENT_INFO_EXISTENCE_RE = re.compile(
    r"^\s*(?:is|are)\s+there\b"
    r"(?=.*\b(?:today|tonight|currently|now|right\s+now)\b)"
    r"(?=.*\b(?:available|changes?|current|happening|live|new|open|playing|running|outages?|delays?|events?|games?|sports|updates?|on\s+(?:live\s+)?(?:today|tonight|now|right\s+now))\b)"
    r".*\s*$",
    re.IGNORECASE,
)
CURRENT_INFO_LOCAL_SOURCE_RE = re.compile(
    r"\b(?:reminders?|(?:(?:my|our|this|that|these|those)\s+|(?:the\s+)?local\s+)(?:calendar|schedule|agenda|appointments?|files?|folders?|computer|device|system|notes?|memory|email|inbox|drive|documents?|projects?|tasks?|threads?|pages?|desks?|servers?))\b",
    re.IGNORECASE,
)
TRIAL_EXPLICIT_SCHEDULE_RE = re.compile(
    r"\b(?:calendar|schedule|agenda|meetings?|appointments?|events?|plans)\b"
    r"|\b(?:booked|planned|scheduled)\s+for\s+(?:me|us)\b"
    r"|^\s*what\s+(?:do\s+i\s+have|have\s+i\s+got|am\s+i\s+doing)\b"
    r"|^\s*am\s+i\s+(?:free|busy|available|booked)\b",
    re.IGNORECASE,
)
FIND_CURRENT_INFO_RE = re.compile(
    r"^\s*find\s+(?:current|recent|latest)\s+information\s+(?:about|on|for)\s+(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
TOPICAL_LATEST_NEWS_RE = re.compile(
    r"^\s*(?:latest|current|recent)\s+(?P<q>.+?)\s+news\s*$",
    re.IGNORECASE,
)
VAGUE_CURRENT_HISTORY_RE = re.compile(
    r"^\s*what\s+(?:happened\s+(?:today|yesterday)|changed\s+since\s+yesterday)\s*\??\s*$",
    re.IGNORECASE,
)
CLAIM_CHECK_RE = re.compile(
    r"^\s*(?:is\s+this\s+claim\s+true|is\s+it\s+true)\s*:?\s*(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
LATEST_ON_RE = re.compile(
    r"^\s*(?:give me|show me|tell me)\s+(?:the\s+)?(?:latest|current|recent)(?:\s+updates?)?\s+(?:on|about)\s+(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
QUESTION_PREFIX_RE = re.compile(
    r"^\s*(?:what|who|when|where|why|how|is|are|can|do|does|did|will|would|should|could)\b",
    re.IGNORECASE,
)
OPEN_RE = re.compile(r"^\s*open\s+(?P<name>\w+)\s*$", re.IGNORECASE)
OPEN_WEBSITE_RE = re.compile(
    r"^\s*(?:open|go to|take me to)\s+(?:the\s+)?(?:website|site|webpage)\s+(?P<target>.+?)\s*$",
    re.IGNORECASE,
)
OPEN_NAME_RE = re.compile(r"^\s*open\s+(?P<target>[A-Za-z0-9_.\- ]+)\s*$", re.IGNORECASE)
OPEN_SOURCE_INDEX_RE = re.compile(
    r"^\s*open\s+(?:the\s+)?(?:(?:source|result)\s*#?\s*(?P<idx>\d{1,2})|"
    r"(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:source|result))\s*$",
    re.IGNORECASE,
)
PREVIEW_SOURCE_INDEX_RE = re.compile(r"^\s*preview\s+(?:source|result)\s+(?P<idx>\d{1,2})\s*$", re.IGNORECASE)
OPEN_ARTICLE_INDEX_RE = re.compile(
    r"^\s*open\s+(?:the\s+)?(?:(?:article|story)\s*#?\s*(?P<idx>\d{1,2})|"
    r"(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:article|story|one))\s*$",
    re.IGNORECASE,
)
PREVIEW_WEBSITE_RE = re.compile(r"^\s*preview\s+(?P<target>[A-Za-z0-9_.\- ]+)\s*$", re.IGNORECASE)
OPEN_FOLDER_RE = re.compile(r"^\s*open\s+(?P<folder>documents|downloads|desktop|pictures)\s*$", re.IGNORECASE)
OPEN_FOLDER_FRIENDLY_RE = re.compile(
    r"^\s*open\s+(?:my\s+)?(?P<folder>documents|downloads|desktop|pictures)(?:\s+folder)?\s*$",
    re.IGNORECASE,
)
OPEN_NOVA_PROJECT_FOLDER_RE = re.compile(
    r"^\s*open\s+(?:the\s+)?nova\s+project(?:\s+folder)?\s*$",
    re.IGNORECASE,
)
SHOW_FOLDER_RE = re.compile(
    r"^\s*(?:show|navigate to)\s+(?:me\s+)?(?:my\s+)?(?P<folder>documents|downloads|desktop|pictures)(?:\s+folder)?\s*$",
    re.IGNORECASE,
)
GO_TO_SITE_RE = re.compile(
    r"^\s*go\s+to\s+(?!(?:the\s+)?(?:website|site|webpage)\s)(?P<target>[A-Za-z0-9][A-Za-z0-9._\-]{1,64})\s*$",
    re.IGNORECASE,
)
GO_TO_FOLDER_RE = re.compile(
    r"^\s*(?:go\s+to|take\s+me\s+to|bring\s+up)\s+(?:my\s+)?(?P<folder>documents|downloads|desktop|pictures)(?:\s+folder)?\s*$",
    re.IGNORECASE,
)
OPEN_FILE_RE = re.compile(r"^\s*open\s+(?:file|document)\s+(?P<path>.+?)\s*$", re.IGNORECASE)
SET_VOLUME_RE = re.compile(
    r"^\s*(?:set\s+(?:the\s+)?volume(?:\s+to)?|turn\s+(?:the\s+)?volume\s+to|volume\s+(?:to|at))\s+(?P<level>\d{1,3})(?:\s*%|(?:\s+percent))?\s*$",
    re.IGNORECASE,
)
VOLUME_VALUE_RE = re.compile(r"^\s*volume\s+(?P<level>\d{1,3})\s*$", re.IGNORECASE)
SET_BRIGHTNESS_RE = re.compile(r"^\s*set\s+(?:screen\s+)?brightness(?:\s+to)?\s+(?P<level>\d{1,3})\s*$", re.IGNORECASE)
BRIGHTNESS_VALUE_RE = re.compile(r"^\s*brightness\s+(?P<level>\d{1,3})\s*$", re.IGNORECASE)
WEATHER_RE = re.compile(
    r"^\s*(?:weather|weather update|current weather|weather forecast|show me the weather|tell me the weather|check (?:the )?weather|check weather"
    r"|weather (?:in [a-z0-9 ,.\-]+)"
    r"|weather (?:today|now|tomorrow|tonight) in [a-z0-9 ,.\-]+"
    r"|weather (?:today|now|tomorrow|tonight)|todays? weather|tonight'?s? weather|tomorrow'?s? weather"
    r"|how(?:'s| is) the weather(?: (?:today|now|tomorrow|tonight))?(?: in [a-z0-9 ,.\-]+)?|what(?:'s| is) (?:the )?weather(?: (?:today|now|tomorrow|tonight))?(?: in [a-z0-9 ,.\-]+)?|forecast(?: today| tomorrow)?"
    r"|what'?s? the forecast|whats the forecast|the forecast|forecast (?:for )?today|forecast (?:for )?tomorrow"
    r"|weather (?:this )?week|(?:this )?week(?:'s| s) weather|forecast for (?:the )?week|weekly (?:weather )?forecast|weather forecast for (?:the )?week|whats the weather|hows the weather"
    r"|(?:is it|will it) (?:going to )?(?:rain|snow|hail|sleet|storm)(?: today| tomorrow| this week)?"
    r"|(?:will|is) there (?:be )?(?:rain|snow|hail|sleet)(?: today| tomorrow)?"
    r"|do i need (?:an? )?umbrella(?: today| tomorrow)?"
    r"|outside temperature|temperature (?:today|outside|right now)"
    r"|(?:is it|will it be) (?:cold|hot|warm|chilly|freezing)(?: outside| today| tomorrow)?"
    r"|should i (?:bring|wear|take) (?:an?\s+)?(?:jacket|coat|umbrella|raincoat)(?: today| tomorrow| this week)?"
    r"|what(?:'s|s) (?:the )?temperature(?: today| outside| right now)?)\s*$",
    re.IGNORECASE,
)
EXPLICIT_WEATHER_LOCATION_RE = re.compile(
    r"^\s*(?:weather|how(?:'s| is) the weather|what(?:'s| is) (?:the )?weather)"
    r"(?:\s+(?P<scope_before>today|now|tomorrow|tonight))?"
    r"\s+in\s+(?P<location>[a-z0-9][a-z0-9 ,.'\-]{0,119}?)"
    r"(?:\s+(?P<scope_after>today|now|tomorrow|tonight))?\s*$",
    re.IGNORECASE,
)
NEWS_RE = re.compile(
    r"^\s*(?:news|news\s+(?:today|this\s+week)|headlines|(?:latest|current|recent|top)\s+headlines|latest news|top news|news update|catch me up on the news|what(?:'s| is) going on in the news|what(?:'s| is) (?:the )?news(?: today| now| this\s+week)?|whats (?:the )?news(?: today| now| this\s+week)?|what\s+are\s+(?:today'?s|the\s+latest|the\s+current|the\s+top)\s+headlines"
    r"|show me (?:the )?news|any news|any headlines|give me (?:the )?news|whats new|what's new|news today|today's news|today.?s headlines|got any news|pull up (?:the )?news"
    r"|news headlines|top stories(?: today| now)?|show me today'?s? news|what(?:'s| is) (?:the )?top stories"
    r"|morning news|evening news|any news(?: today| now)?|what'?s? happening(?: in the world)?(?: today)?"
    r"|catch me up|what did i miss|anything new(?: today| now)?|is there any news(?: today| now)?|are there any headlines(?: today| now)?)\s*$",
    re.IGNORECASE,
)
CALENDAR_RE = re.compile(
    r"^\s*(?:calendar|calendar tomorrow|calendar update|agenda|schedule|my calendar|show my calendar|my schedule|show my schedule|what\s+do\s+i\s+have(?:\s+(?:going\s+on|planned|scheduled))?\s+(?:today|tomorrow)|what(?:'s| is) on today|what(?:'s| is) on tomorrow|todays schedule|today's schedule|tomorrows schedule|tomorrow's schedule|todays calendar|today's calendar|tomorrows calendar|tomorrow's calendar|upcoming schedule|upcoming calendar|upcoming events|show upcoming events|coming up|what(?:'s| is) coming up|my upcoming schedule|this week|this week(?:'s)? schedule|this week(?:'s)? calendar|agenda (?:for )?today|agenda (?:for )?tomorrow|what(?:'?s| is) on (?:my |the )?(?:calendar|schedule)(?: (?:today|tomorrow|this week))?|what(?:'?s| is) (?:my |the )?(?:calendar|schedule)(?: (?:today|tomorrow|this week))?|what(?:'?s| is) on (?:today'?s?|tomorrow'?s?) (?:calendar|schedule)|is there anything on (?:my |the )?(?:calendar|schedule)(?: (?:today|tomorrow|this week))?|are there any (?:appointments?|events?) on (?:my |the )?(?:calendar|schedule)(?: (?:today|tomorrow|this week))?)\s*$",
    re.IGNORECASE,
)


def _calendar_scope_from_text(text: str) -> str:
    value = (text or "").strip().lower()
    if "tomorrow" in value:
        return "tomorrow"
    if any(marker in value for marker in ("upcoming", "this week", "coming up")):
        return "upcoming"
    return "today"


SYSTEM_RE = re.compile(
    r"^\s*(?:system|system check|system status|how(?:'s| is) the system doing|how(?:'s| is) nova doing|what(?:'s| is) (?:the |my )?system status"
    r"|check (?:my )?system(?: status)?|os check|check (?:the )?system|system info|show (?:system|device) status|how(?:'s| is) (?:my )?system|device status"
    r"|how am i doing|how(?:'s| is) everything|whats my system status|what(?:'s| is) my system status"
    r"|is nova running|is nova healthy|is the model ready|how(?:'s| is) my computer doing|show runtime status"
    r"|is everything (?:ok|okay|working|fine)|everything ok|status check|show diagnostics|run diagnostics"
    r"|check disk space|how much storage|disk space|storage space|free space|storage usage"
    r"|battery(?: status| level| life| charge)?|check battery|how(?:'s| is) (?:my )?battery|battery percentage)\s*$",
    re.IGNORECASE,
)
SCREEN_CAPTURE_RE = re.compile(
    r"^\s*(?:screenshot|screen\s+snapshot|take\s+(?:a\s+)?screenshot|take\s+(?:a\s+)?(?:picture|photo|snap)\s+of\s+(?:the\s+)?screen|capture\s+(?:(?:the|my)\s+)?screen|capture\s+this\s+screen|grab\s+(?:the\s+)?screen|snap\s+(?:the\s+)?screen)\s*$",
    re.IGNORECASE,
)
SCREEN_ANALYSIS_RE = re.compile(
    r"^\s*(?:analy[sz]e\s+(?:the\s+)?screen|analy[sz]e\s+this\s+screen|explain\s+this\s+screen|help\s+me\s+understand\s+this\s+screen|read\s+this\s+screen"
    r"|explain\s+what(?:'?s|\s+is)\s+on\s+(?:my\s+|the\s+)?screen"
    r"|what(?:'?s| is)?\s+on\s+(?:my\s+|the\s+)?screen|whats\s+on\s+(?:my\s+|the\s+)?screen|what\s+do\s+(?:i|you)\s+see\s+on\s+(?:the\s+|my\s+)?screen|help\s+me\s+read\s+this\s+screen"
    r"|describe\s+(?:what'?s?\s+on\s+)?(?:the\s+|my\s+)?screen|look\s+at\s+(?:my\s+|the\s+)?screen"
    r"|scan\s+(?:the\s+|my\s+)?screen|read\s+(?:what(?:'s|\s+is|s)\s+on\s+)?(?:the\s+|my\s+)?screen"
    r"|what\s+does\s+(?:the\s+|my\s+)?screen\s+say|tell\s+me\s+what(?:'?s|\s+is)\s+on\s+(?:the\s+|my\s+)?screen)\s*$",
    re.IGNORECASE,
)
EXPLAIN_ANYTHING_RE = re.compile(
    r"^\s*(?:"
    r"what(?:'s| is)\s+(?:this|this\s+error|this\s+page|this\s+chart)"
    r"|what\s+(?:am\s+i|i(?:'m| am))\s+looking\s+at"
    r"|look\s+at\s+this"
    r"|read\s+this\s+page"
    r"|help\s+me\s+understand\s+this"
    r"|explain\s+(?:this|what\s+i\s+am\s+looking\s+at|what\s+i'm\s+looking\s+at|this\s+error|this\s+chart|this\s+page)"
    r"|analy[sz]e\s+this"
    r"|view\s+(?:the\s+|this\s+)?screen"
    r"|which\s+one\s+should\s+i\s+download"
    r")\s*$",
    re.IGNORECASE,
)
EXPLAIN_FOLLOWUP_RE = re.compile(
    r"^\s*(?:"
    r"help\s+me\s+do\s+(?:this|it)"
    r"|walk\s+me\s+through\s+(?:this|it)"
    r"|guide\s+me\s+through\s+(?:this|it)"
    r"|what\s+should\s+i\s+(?:do\s+next|click\s+next)"
    r"|how\s+do\s+i\s+do\s+(?:this|it)"
    r")\s*$",
    re.IGNORECASE,
)
SET_REPORT_RE = re.compile(
    r"^\s*(report|summarize)\s+"
    r"(?!(?:our\s+discussion|our\s+conversation\s+so\s+far)\s*$)"
    r"(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
INLINE_PASTED_SUMMARY_RE = re.compile(
    r"^\s*(?:can\s+you\s+)?summari[sz]e\s+this"
    r"(?:\s+(?:note|email|message|text))?(?:\s+for\s+me)?\s*:\s*\S",
    re.IGNORECASE,
)
HEADLINE_SUMMARY_RE = re.compile(
    r"^\s*summarize\s+(?:(?:headline|headlines)\s+)?(?P<sel>all|[\w\s,;&]+)\s*$",
    re.IGNORECASE,
)
LOCAL_PROJECT_SUMMARY_RE = re.compile(
    r"^\s*summarize\b.*\bproject\s+details?\b.*\s*$",
    re.IGNORECASE,
)
SOURCE_NEWS_SUMMARY_RE = re.compile(
    r"^\s*(?:summarize|summary(?:\s+of)?|details?|give me details)\s+(?P<source>.+?)\s+news\s*$",
    re.IGNORECASE,
)
SHOW_CATEGORY_NEWS_RE = re.compile(
    r"^\s*(?:show|give)\s+me\s+(?P<category>.+?)\s+(?:news|headlines?)\s*$",
    re.IGNORECASE,
)
GENERIC_NEWS_SUMMARY_RE = re.compile(
    r"^\s*(?:summarize|summary(?:\s+of)?|details?|give me details)\s+"
    r"(?:(?:the|latest|recent|today'?s|current)\s+)*news"
    r"(?:\s+(?:about|on)\s+(?P<topic>.+?))?\s*$",
    re.IGNORECASE,
)
TOPIC_UPDATES_RE = re.compile(
    r"^\s*(?:search(?:\s+for)?\s+)?(?:most\s+recent\s+updates?|recent\s+updates?|updates?)\s+(?:with|on|about)\s+(?P<topic>.+?)\s*$",
    re.IGNORECASE,
)
# "daily brief" is intentionally NOT matched here: the user-facing Daily
# Brief routes through the session-level governed RoutineGraph path
# (src/conversation/morning_brief_handler.is_daily_brief_request).
INTEL_BRIEF_RE = re.compile(
    r"^\s*(?:intelligence|news)\s+brief\s*$|^\s*give me (?:the )?intelligence\s+brief\s*$",
    re.IGNORECASE,
)
TODAY_NEWS_RE = re.compile(
    r"^\s*(?:today'?s|todays|latest|recent|current)\s+news\s*$|^\s*news\s+(?:today|updates)\s*$",
    re.IGNORECASE,
)
TOPIC_MAP_RE = re.compile(
    r"^\s*(?:show|open|view)?\s*(?:the\s+)?topic(?:\s+memory)?\s+map\s*$",
    re.IGNORECASE,
)
TRACK_STORY_RE = re.compile(
    r"^\s*(?:track\s+story\s+(?P<topic1>.+?)|track\s+(?:the\s+)?(?P<topic2>.+?)\s+story)\s*$",
    re.IGNORECASE,
)
STORY_TRACKER_SHORTHAND_RE = re.compile(
    r"^\s*story\s+tracker\s*[:\-]\s*(?P<topic>.+?)\s*$",
    re.IGNORECASE,
)
FOLLOW_STORY_RE = re.compile(r"^\s*(?:follow|keep\s+following)\s+(?:story\s+)?(?P<topic>.+?)\s*$", re.IGNORECASE)
UPDATE_STORY_RE = re.compile(
    r"^\s*(?:update\s+story\s+(?P<topic1>.+?)|update\s+(?:me\s+on|the\s+)?(?:the\s+)?(?P<topic2>.+?)\s+story"
    r"|(?:what'?s?|whats)\s+new\s+on\s+(?P<topic3>.+?)|any\s+updates?\s+on\s+(?P<topic4>.+?)"
    r"|news\s+on\s+(?P<topic5>.+?)|how(?:'s| is)\s+(?:the\s+)?(?P<topic6>.+?)\s+story\s+(?:doing|going|progressing))\s*$",
    re.IGNORECASE,
)
SHOW_STORY_RE = re.compile(r"^\s*show\s+story\s+(?P<topic>.+?)\s*$", re.IGNORECASE)
COMPARE_STORY_RE = re.compile(
    r"^\s*compare\s+story\s+(?P<topic>.+?)\s+last\s+(?P<days>\d{1,3})\s+days\s*$",
    re.IGNORECASE,
)
COMPARE_STORIES_RE = re.compile(
    r"^\s*compare\s+stories\s+(?P<left>.+?)\s+and\s+(?P<right>.+?)\s*$",
    re.IGNORECASE,
)
STOP_TRACKING_RE = re.compile(r"^\s*(?:stop\s+tracking|stop\s+following|unfollow|drop)\s+(?:the\s+)?(?P<topic>.+?)(?:\s+story)?\s*$", re.IGNORECASE)
UPDATE_TRACKED_STORIES_RE = re.compile(r"^\s*update\s+tracked\s+stories\s*$", re.IGNORECASE)
BRIEF_WITH_TRACKING_RE = re.compile(r"^\s*brief\s+with\s+story\s+tracking\s*$", re.IGNORECASE)
LINK_STORY_RE = re.compile(
    r"^\s*link\s+story\s+(?P<left>.+?)\s+to\s+(?P<right>.+?)\s*$",
    re.IGNORECASE,
)
SHOW_REL_GRAPH_RE = re.compile(
    r"^\s*show\s+(?:story\s+)?relationship\s+graph\s*$",
    re.IGNORECASE,
)
EXPAND_STORY_INDEX_RE = re.compile(
    r"^\s*(?:expand|explain|details?)(?:\s+story)?\s+(?P<idx>\d{1,2})\s*$",
    re.IGNORECASE,
)
COMPARE_STORY_INDEX_RE = re.compile(
    r"^\s*compare(?:\s+story)?\s+(?P<left>\d{1,2})\s+(?:and|vs)\s+(?:story\s+)?(?P<right>\d{1,2})\s*$",
    re.IGNORECASE,
)
COMPARE_HEADLINE_INDEX_RE = re.compile(
    r"^\s*compare\s+headlines?\s+(?P<left>\d{1,2})\s+(?:and|vs)\s+(?P<right>\d{1,2})\s*$",
    re.IGNORECASE,
)
STORY_PAGE_SUMMARY_RE = re.compile(
    r"^\s*(?:summary(?:\s+of)?|summarize|details?|more(?:\s+on)?|tell\s+me\s+more\s+about)\s+"
    r"(?:story|article)\s*#?\s*(?P<idx>\d{1,2})(?:\s+please)?\s*$",
    re.IGNORECASE,
)
STORY_PAGE_SUMMARY_ALT_RE = re.compile(
    r"^\s*(?:story|article)\s*#?\s*(?P<idx>\d{1,2})\s+"
    r"(?:summary|details?|more)(?:\s+please)?\s*$",
    re.IGNORECASE,
)
ORDINAL_STORY_PAGE_SUMMARY_RE = re.compile(
    r"^\s*(?:tell\s+me\s+more\s+about|more\s+on|details?\s+(?:on|about)|summarize|summary\s+of)\s+"
    r"(?:the\s+)?(?P<ordinal>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:story|headline|article|one)\s*$",
    re.IGNORECASE,
)
COMPARE_ORDINAL_STORIES_RE = re.compile(
    r"^\s*compare\s+(?:the\s+)?"
    r"(?P<left>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:and|vs)\s+(?:the\s+)?"
    r"(?P<right>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"(?:\s+(?:story|stories|headline|headlines|article|articles))?\s*$",
    re.IGNORECASE,
)
RECALL_STORY_INDEX_RE = re.compile(
    r"^\s*what\s+was\s+(?:story|headline|article)\s*#?\s*(?P<idx>\d{1,2})\s+again\s*\??\s*$",
    re.IGNORECASE,
)
TRACK_STORY_INDEX_RE = re.compile(
    r"^\s*track\s+story\s+(?P<idx>\d{1,2})\s*$",
    re.IGNORECASE,
)
SOURCE_SUPPORT_STORY_RE = re.compile(
    r"^\s*what\s+sources?\s+(?:support|are\s+behind|back)\s+"
    r"(?:story|article)\s*#?\s*(?P<idx>\d{1,2})\s*\??\s*$",
    re.IGNORECASE,
)
FULL_SYNTHESIS_RE = re.compile(
    r"^\s*(?:give\s+me\s+)?(?:a\s+)?full\s+synthesis\s*$",
    re.IGNORECASE,
)
ORDINAL_WORD_TO_INDEX = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
}
VERIFY_RE = re.compile(
    r"^\s*(?:verify|double\s+check|fact\s*check|validate(?:\s+sources?)?|check\s+that\s+claim|is\s+that\s+(?:true|accurate|correct|right)|is\s+it\s+(?:true|accurate|correct|right)\s+that)"
    r"(?:[\s:]+(?P<text>.+?))?\s*$",
    re.IGNORECASE,
)
SECOND_OPINION_RE = re.compile(
    r"^\s*(?:second\s+opinion|deepseek\s+second\s+opinion|review\s+this\s+answer|pressure\s*check)"
    r"(?:[\s:]+(?P<text>.+?))?\s*$",
    re.IGNORECASE,
)
DOC_CREATE_RE = re.compile(
    r"^\s*(?:write|create|generate|make)\s+(?:an?\s+)?(?:detailed\s+)?"
    r"(?:analysis(?:\s+(?:report|document))?|report|document|write[- ]?up)\s+"
    r"(?:on|about)\s+(?P<topic>.+?)\s*$",
    re.IGNORECASE,
)
DOC_SUMMARIZE_RE = re.compile(
    r"^\s*(?:summarize|sum\s+up)\s+"
    r"(?:(?:the|my|last)\s+)?(?:analysis\s+)?doc(?:ument)?(?:\s+(?P<doc_id>\d+))?\s*$",
    re.IGNORECASE,
)
DOC_EXPLAIN_SECTION_RE = re.compile(
    r"^\s*(?:explain|walk\s+me\s+through)\s+section\s+(?P<section>\d+)(?:\s+of\s+doc(?:ument)?\s+(?P<doc_id>\d+))?\s*$",
    re.IGNORECASE,
)
DOC_LIST_RE = re.compile(
    r"^\s*(?:"
    r"(?:list|show)\s+(?:my\s+)?(?:(?:analysis\s+)?docs?(?:uments)?|analysis\s+reports?)"
    r"|open\s+(?:my\s+)?(?:analysis\s+docs?(?:uments)?|analysis\s+reports?)"
    r"|what\s+(?:analysis\s+)?documents?\s+did\s+you\s+create\s+(?:in\s+)?this\s+session\??"
    r")\s*$",
    re.IGNORECASE,
)
MEMORY_SAVE_FRIENDLY_RE = re.compile(
    r"^\s*(?:remember|save)\s+this(?:\s+in\s+memory)?\s*:\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_SAVE_NATURAL_RE = re.compile(
    r"^\s*remember\s+that\s+(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_NOTE_RE = re.compile(
    r"^\s*(?:note|jot(?:\s+down)?|quick\s+note|save\s+note|add\s+(?:to\s+)?(?:my\s+)?notes?|jot\s+this)\s*[:\-]\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_I_NEED_REMEMBER_RE = re.compile(
    r"^\s*i\s+(?:need|want)\s+to\s+remember\s+(?:that\s+)?(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_SAVE_LATER_RE = re.compile(
    r"^\s*(?:save\s+(?:this|that)\s+for\s+later|write\s+(?:this|that)\s+down|log\s+(?:this|that))\s*[:\-]\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_SAVE_RE = re.compile(
    r"^\s*memory\s+save\s+(?P<title>[^:]{1,120})\s*:\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_SAVE_THREAD_SNAPSHOT_RE = re.compile(
    r"^\s*memory\s+save\s+thread\s+(?P<thread_name>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_SAVE_THREAD_DECISION_RE = re.compile(
    r"^\s*memory\s+save\s+decision\s+for\s+(?P<thread_name>[^:]{1,120})\s*:\s*(?P<decision>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_LIST_THREAD_RE = re.compile(
    r"^\s*memory\s+list\s+thread\s+(?P<thread_name>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_OVERVIEW_RE = re.compile(
    r"^\s*memory\s+(?:overview|status|review)\s*$",
    re.IGNORECASE,
)
MEMORY_LIST_RE = re.compile(
    r"^\s*memory\s+list(?:\s+(?P<tier>locked|active|deferred))?\s*$",
    re.IGNORECASE,
)
MEMORY_LIST_FRIENDLY_RE = re.compile(
    r"^\s*(?:show|list)\s+(?:me\s+)?(?:my\s+)?(?:saved\s+)?memories\s*$|^\s*what\s+have\s+you\s+saved\s*$",
    re.IGNORECASE,
)
MEMORY_RECENT_RE = re.compile(
    r"^\s*(?:recent\s+memories|recent\s+memory|memory\s+recent)\s*$",
    re.IGNORECASE,
)
MEMORY_SEARCH_RE = re.compile(
    r"^\s*(?:memory\s+search|search\s+(?:my\s+)?memories?\s+for|find\s+(?:my\s+)?memories?\s+for|find\s+in\s+(?:my\s+)?memory"
    r"|find\s+(?:my\s+)?notes?\s+(?:about|on|for)|look\s+up\s+(?:my\s+)?notes?\s+(?:on|about))\s+(?P<query>.+?)\s*$",
    re.IGNORECASE,
)
MEMORY_TOPIC_RE = re.compile(
    r"^what\s+(?:do\s+you\s+remember|did\s+i\s+tell\s+you|"
    r"did\s+i\s+save|have\s+you\s+saved|do\s+you\s+have\s+saved)"
    r"\s+about(?:\s+(?P<topic>.+))?$",
    re.IGNORECASE,
)
MEMORY_TOPIC_FOLLOWUP_RE = re.compile(
    r"^(?:and\s+)?what\s+else\s+(?:did\s+i\s+tell\s+you|do\s+you\s+remember|"
    r"do\s+you\s+have\s+saved)(?:\s+about\s+(?:that|it))?$",
    re.IGNORECASE,
)
MEMORY_TOPIC_REFERENCE_RE = re.compile(r"^(?:that|it|this)(?:\s+(?:topic|subject))?$", re.IGNORECASE)
MEMORY_RECALL_FRIENDLY_RE = re.compile(
    r"^\s*(?:what\s+do\s+you\s+remember(?:\s+about\s+me)?|show\s+(?:me\s+)?what\s+you\s+(?:remember|know)(?:\s+about\s+me)?|what(?:'s| is)\s+in\s+(?:my\s+)?memory"
    r"|recall\s+(?:my\s+)?(?:notes?|memories|memory)|show\s+me\s+my\s+(?:notes?|memories)|what\s+have\s+(?:you\s+)?(?:saved|stored)(?:\s+for\s+me)?"
    r"|what\s+have\s+i\s+(?:saved|stored)|what\s+did\s+(?:i|you)\s+(?:save|store|note|write|jot)|what\s+(?:is|was)\s+(?:saved|stored|noted))\s*$",
    re.IGNORECASE,
)
MEMORY_SHOW_FRIENDLY_RE = re.compile(
    r"^\s*(?:show|open)\s+(?:that|last|recent)\s+memory\s*$",
    re.IGNORECASE,
)
MEMORY_EXPORT_RE = re.compile(
    r"^\s*(?:memory\s+export|export\s+(?:my\s+)?memory|download\s+(?:my\s+)?memory)\s*$",
    re.IGNORECASE,
)
MEMORY_SHOW_RE = re.compile(
    r"^\s*memory\s+show\s+(?P<item_id>[A-Za-z0-9\-_]+)\s*$",
    re.IGNORECASE,
)
MEMORY_LOCK_RE = re.compile(
    r"^\s*memory\s+lock\s+(?P<item_id>[A-Za-z0-9\-_]+)\s*$",
    re.IGNORECASE,
)
MEMORY_DEFER_RE = re.compile(
    r"^\s*memory\s+defer\s+(?P<item_id>[A-Za-z0-9\-_]+)\s*$",
    re.IGNORECASE,
)
MEMORY_UNLOCK_RE = re.compile(
    r"^\s*memory\s+unlock\s+(?P<item_id>[A-Za-z0-9\-_]+)(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
MEMORY_DELETE_RE = re.compile(
    r"^\s*memory\s+delete\s+(?P<item_id>[A-Za-z0-9\-_]+)(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
MEMORY_DELETE_FRIENDLY_RE = re.compile(
    r"^\s*(?:delete|remove)\s+(?:(?:that|last|recent)\s+memory|memory\s+(?P<item_id>[A-Za-z0-9\-_]+))(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
MEMORY_FORGET_THIS_RE = re.compile(
    r"^\s*forget\s+(?P<item_ref>this|that|last|recent)(?:\s+memory)?(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
MEMORY_SUPERSEDE_RE = re.compile(
    r"^\s*memory\s+supersede\s+(?P<item_id>[A-Za-z0-9\-_]+)\s+with\s+(?P<title>[^:]{1,120})\s*:\s*(?P<body>.+?)"
    r"(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
MEMORY_EDIT_RE = re.compile(
    r"^\s*(?:edit|update)\s+(?:(?:that|last|recent)\s+memory|memory\s+(?P<item_id>[A-Za-z0-9\-_]+))\s*:\s*(?P<body>.+?)(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
COMMAND_ONLY_RE = re.compile(
    r"^\s*(?P<verb>open|search|research|summarize|compare|track|memory)\s*$",
    re.IGNORECASE,
)
RUN_TEMPLATE_RE = re.compile(
    r"^\s*(?:run|execute|start|trigger)\s+(?:home[\s\-]?agent\s+)?(?:template\s+)?(?P<template_id>[A-Za-z0-9_\-]{1,64})\s*$",
    re.IGNORECASE,
)
MORNING_BRIEF_RE = re.compile(
    r"^\s*(?:"
    r"(?:run|give me|show me|start)?\s*(?:the\s+)?morning\s+brief(?:\s+template)?"
    r"|what(?:'s| is|\s+does)\s+(?:my\s+)?day\s+look\s+like"
    r"|what\s+matters\s+today"
    r"|what\s+should\s+i\s+focus\s+on(?:\s+(?:today|this\s+morning))?"
    r"|brief\s+me"
    r")\s*[.?!]*\s*$",
    re.IGNORECASE,
)
SHOPIFY_REPORT_RE = re.compile(
    r"^\s*(?:shopify\s+(?:report|stats|status|intelligence|summary|snapshot|brief|overview|store)"
    r"|(?:store|shop)\s+(?:report|stats|status|intelligence|summary|snapshot)"
    r"|(?:show|get|fetch|pull)\s+(?:my\s+)?shopify\s+(?:data|metrics|orders?|products?|store|status|report|summary|overview)"
    r"|how(?:'s|\s+is)\s+(?:my\s+)?(?:shopify\s+)?store\s+doing"
    r")\b.*$",
    re.IGNORECASE,
)
SEND_EMAIL_DRAFT_RE = re.compile(
    # verb + "email/e-mail" (including "send" and "help me write/draft" forms)
    r"^\s*(?:(?:can\s+you\s+)?(?:help\s+(?:me\s+)?)?(?:draft|compose|write|prepare|send))\s+(?:me\s+)?(?:an?\s+)?e?-?mail\b"
    # optional "to <recipient>" — stops before keyword prepositions via negative lookahead
    r"(?:\s+to\s+(?P<to>[^\s]+(?:\s+(?!(?:about|regarding|re:|with\s+subject|subject)\b)[^\s]+)*))?"
    # optional "about / regarding / subject: <topic>"
    r"(?:\s+(?:about|regarding|re:|with\s+subject|subject[:\s]+)\s+(?P<subject>.+?))?\s*$",
    re.IGNORECASE,
)
EMAIL_SHORTHAND_RE = re.compile(
    r"^\s*email\s+(?P<to>[A-Za-z0-9._%+\-@][\w._%+\-@]*)(?:\s+about\s+(?P<subject>.+?))?\s*$",
    re.IGNORECASE,
)

_NUMBER_WORDS = {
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
}

TIME_SENSITIVITY_TERMS = (
    "latest",
    "current",
    "recent",
    "today",
    "now",
    "update",
    "updates",
    "as of",
    "this week",
    "this month",
    "this year",
)

FINANCE_TERMS = (
    "stock",
    "stocks",
    "share",
    "shares",
    "price",
    "quote",
    "market",
    "markets",
    "crypto",
    "bitcoin",
    "ethereum",
    "dogecoin",
    "solana",
    "nasdaq",
    "dow",
    "s&p",
    "earnings",
    "inflation",
    "cpi",
    "fed",
    "interest rate",
    "rate cut",
    "bond yield",
    "oil price",
    "gold price",
)

LEGAL_POLICY_TERMS = (
    "legal",
    "illegal",
    "law",
    "laws",
    "regulation",
    "regulations",
    "regulated",
    "policy",
    "bill",
    "act",
    "compliance",
    "court",
    "ruling",
    "supreme court",
    "statute",
    "tax rule",
    "license",
    "permit",
    "ban",
    "banned",
    "allowed",
)

LOCATION_HINT_RE = re.compile(r"\b(?:in|for|under)\s+[a-z][a-z\s]{2,}\b", re.IGNORECASE)

EVIDENCE_SENSITIVE_HEALTH_TERMS = (
    "alzheimer",
    "cancer",
    "disease",
    "prevents",
    "prevent",
    "cures",
    "cure",
    "supplement",
    "dosage",
    "side effects",
    "medicine",
    "medical",
    "health",
)

NEWS_CATEGORY_ALIASES: dict[str, set[str]] = {
    "global": {"global", "world", "international"},
    "politics": {
        "politics",
        "politics news",
        "political",
        "political news",
        "policy",
        "government",
        "politics left",
        "politics center",
        "politics right",
        "left politics",
        "center politics",
        "right politics",
        "progressive politics",
        "conservative politics",
        "centrist politics",
        "institutional politics",
    },
    "local": {"local", "local news", "national", "u.s.", "us news", "us"},
    "tech": {"tech", "technology", "ai"},
    "crypto": {"crypto", "crypto news", "markets", "market", "stocks", "stock", "business", "finance"},
}


def _normalize_number_words(text: str) -> str:
    out = text
    for word, digit in _NUMBER_WORDS.items():
        out = re.sub(rf"\b{word}\b", digit, out, flags=re.IGNORECASE)
    return out


def _looks_like_time_sensitive_finance_or_policy_query(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    lowered = raw.lower()
    if not QUESTION_PREFIX_RE.match(lowered):
        return False

    has_time_marker = any(term in lowered for term in TIME_SENSITIVITY_TERMS) or bool(
        re.search(r"\b20\d{2}\b", lowered)
    )
    has_finance_term = any(term in lowered for term in FINANCE_TERMS)
    has_policy_term = any(term in lowered for term in LEGAL_POLICY_TERMS)

    if has_finance_term and (has_time_marker or "price" in lowered or "stock" in lowered):
        return True
    if has_policy_term and (has_time_marker or bool(LOCATION_HINT_RE.search(lowered))):
        return True
    return False


def _looks_like_evidence_sensitive_health_query(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    lowered = raw.lower()
    if not QUESTION_PREFIX_RE.match(lowered):
        return False
    health_signal = any(term in lowered for term in EVIDENCE_SENSITIVE_HEALTH_TERMS)
    safety_signal = (" safe" in f" {lowered}" or "safety" in lowered) and any(
        term in lowered for term in ("supplement", "medicine", "medical", "drug", "dosage", "health")
    )
    return health_signal or safety_signal


def _parse_headline_selection(selection_text: str) -> dict[str, Any] | None:
    raw = _normalize_number_words(selection_text or "")
    if not raw:
        return None
    cleaned = re.sub(r"\band\b|&|;", ",", raw, flags=re.IGNORECASE)
    tokens = [token.strip() for token in cleaned.split(",") if token.strip()]

    if len(tokens) == 1 and tokens[0].isdigit():
        return {"selection": "indices", "indices": [int(tokens[0])]}

    indices: list[int] = []
    for token in tokens:
        if not token:
            continue
        match = re.search(r"\b(\d{1,2})\b", token)
        if not match:
            continue
        value = int(match.group(1))
        if value not in indices:
            indices.append(value)

    if not indices:
        return None

    return {"selection": "indices", "indices": indices}


def _normalize_source_query(source_query: str) -> str:
    normalized = re.sub(r"\s+", " ", (source_query or "").strip())
    # Convert spaced acronyms such as "A B C" -> "ABC".
    if re.fullmatch(r"(?:[A-Za-z]\s+){1,}[A-Za-z]", normalized):
        normalized = normalized.replace(" ", "")
    return normalized


def _normalize_search_query(search_query: str) -> str:
    normalized = re.sub(r"\s+", " ", (search_query or "").strip())
    normalized = re.sub(r"^(?:the\s+web|online)\s+(?:and\s+)?", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"^(?:tell\s+me|find|look\s+up)\s+", "", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\b(?:cite|include)\s+(?:your\s+)?sources?\.?$", "", normalized, flags=re.IGNORECASE)
    return normalized.strip(" .")


def _strip_news_summary_fillers(text: str) -> str:
    cleaned = (text or "").strip().lower()
    cleaned = re.sub(r"\b(?:category|categories|news|headlines?)\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _match_news_category(text: str) -> str | None:
    cleaned = _strip_news_summary_fillers(text)
    if not cleaned:
        return None

    for key, aliases in NEWS_CATEGORY_ALIASES.items():
        if cleaned == key or cleaned in aliases:
            return key

    for key, aliases in NEWS_CATEGORY_ALIASES.items():
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\b", cleaned):
                return key
    return None


def _normalize_web_target(target_text: str) -> str:
    target = re.sub(r"\b(?:website|site|webpage|homepage)\b", "", (target_text or ""), flags=re.IGNORECASE)
    target = re.sub(r"\s+", " ", target).strip()
    target = re.sub(
        r"\b(?:[A-Za-z]\s+){1,}[A-Za-z]\b",
        lambda m: re.sub(r"\s+", "", m.group(0)),
        target,
    )
    target = re.sub(r"\b(abc|fox)\s+new\b", r"\1 news", target, flags=re.IGNORECASE)
    return target


def _looks_like_local_path(target: str) -> bool:
    t = (target or "").strip()
    return bool(
        re.search(r"[\\/]", t)
        or re.match(r"^[A-Za-z]:", t)
        or re.search(r"[-_]", t)
    )


def is_trial_local_current_info_chat(text: str) -> bool:
    """Return whether a broad current-info question belongs in trial local chat."""
    t = str(text or "").strip()
    if str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() != "trial":
        return False
    if CURRENT_INFO_LOCAL_SOURCE_RE.search(t):
        return False
    if TRIAL_EXPLICIT_SCHEDULE_RE.search(t):
        return False
    if not (CURRENT_INFO_QUESTION_RE.match(t) or CURRENT_INFO_EXISTENCE_RE.match(t)):
        return False
    if (
        WEATHER_RE.match(t)
        or (NEWS_RE.match(t) and re.search(r"\b(?:news|headlines?|stories)\b", t, re.IGNORECASE))
        or SEARCH_RE.match(t)
        or LATEST_ON_RE.match(t)
        or FIND_CURRENT_INFO_RE.match(t)
        or TOPICAL_LATEST_NEWS_RE.match(t)
        or CLAIM_CHECK_RE.match(t)
        or VAGUE_CURRENT_HISTORY_RE.match(t)
        or SOURCE_RELIABILITY_RE.match(t)
        or INTEL_RESEARCH_RE.match(t)
        or WHY_RESEARCH_RE.match(t)
        or _looks_like_time_sensitive_finance_or_policy_query(t)
        or _looks_like_evidence_sensitive_health_query(t)
    ):
        return False
    return True


def _looks_like_web_target(raw_target: str, normalized_target: str) -> bool:
    source = (raw_target or "").strip()
    target = (normalized_target or "").strip().lower()
    if "." in target:
        return True
    if re.search(r"\b(?:news|website|site|webpage)\b", source, re.IGNORECASE):
        return True
    web_aliases = {
        "google",
        "github",
        "youtube",
        "facebook",
        "twitter",
        "cnn",
        "bbc",
        "reuters",
        "npr",
        "ap",
        "abc",
        "fox",
        "pandora",
    }
    return any(token in web_aliases for token in target.split())


@dataclass(frozen=True)
class Invocation:
    capability_id: int
    params: Dict[str, Any]


@dataclass(frozen=True)
class Clarification:
    capability_id: int
    message: str
    expects_memory_topic: bool = False


def _is_trial_enabled_local_route(
    result: Invocation | Clarification | None,
) -> bool:
    """Use registry governance metadata, not phrases, to preserve local routes."""

    if not isinstance(result, (Invocation, Clarification)):
        return False
    try:
        from src.governor.capability_registry import CapabilityRegistry

        registry = CapabilityRegistry()
        capability = registry.get(result.capability_id)
        return bool(
            registry.is_enabled(result.capability_id)
            and capability.authority_class != "read_only_network"
            and not capability.data_exfiltration
        )
    except Exception:
        return False


def _cap16_invocation_or_trial_unavailable(params: Dict[str, Any]) -> Invocation | Clarification | None:
    return _invocation_if_enabled(16, params)


class GovernorMediator:
    @staticmethod
    def mediate(text: str) -> str:
        if not text or not text.strip():
            return "I'm not sure right now."
        return text.strip()

    @staticmethod
    def invoke_synthetic_hosted_turn(
        governor: Governor,
        fixture: str,
        *,
        session_id: str,
        turn_id: str,
        activity_origin: str,
    ) -> ActionResult | None:
        """Admit only the explicit dashboard operation with server-bound provenance."""
        from src.providers.synthetic_hosted_pilot import SyntheticHostedPilot

        pilot = governor.synthetic_hosted_pilot
        if (
            not isinstance(pilot, SyntheticHostedPilot)
            or not pilot.profile_allows_pilot()
            or not session_id.strip()
            or not re.fullmatch(r"ui-turn-[0-9]{1,16}-[0-9]{1,10}", turn_id)
            or activity_origin != "user_action"
            or type(fixture) is not str
            or fixture not in pilot.allowed_fixtures
            or not governor.registry.is_enabled(62)
        ):
            return None

        invocation = Invocation(62, {"operation": "synthetic_hosted_chat", "fixture": fixture})
        return governor.handle_governed_invocation(
            invocation.capability_id,
            invocation.params,
            session_id=session_id,
            hosted_turn_id=turn_id,
            activity_origin=activity_origin,
        )

    @staticmethod
    def is_explicit_memory_topic_recall(text: str) -> bool:
        normalized = _normalize_spoken_request((text or "").strip().rstrip(".?!"))
        return bool(MEMORY_TOPIC_RE.fullmatch(normalized) or MEMORY_TOPIC_FOLLOWUP_RE.fullmatch(normalized))

    @staticmethod
    def parse_governed_invocation(
        text: str,
        session_id: Optional[str] = None,
        *,
        memory_recall_topic: str = "",
        _skip_trial_schedule_guard: bool = False,
    ) -> Union[Invocation, Clarification, None]:
        t = (text or "").strip()
        preserve_terminal_punctuation = bool(
            re.match(r"^\s*(?:remember|save)\s+(?:this|that)\s*[:\-]", t, re.IGNORECASE)
            or re.match(
                r"^\s*(?:edit|update)\s+(?:(?:that|last|recent)\s+memory|memory\s+[A-Za-z0-9\-_]+)\s*:",
                t,
                re.IGNORECASE,
            )
            or re.match(r"^\s*memory\s+(?:save|supersede)\b.*:\s*.+$", t, re.IGNORECASE)
        )
        if not preserve_terminal_punctuation:
            t = re.sub(r"[.?!]+$", "", t)
        t = _normalize_spoken_request(t)
        if not t:
               return None

        _evict_expired_pending_clarifications()

        # Inline content supplied after a colon is local conversation context,
        # not a web-research query. Keep it out of capability 48 entirely and
        # cancel any stale search clarification so later private text cannot be
        # consumed as that earlier search's query.
        if INLINE_PASTED_SUMMARY_RE.match(t) or LOCAL_CONVERSATION_SUMMARY_RE.match(t):
            _pop_pending_clarification(session_id)
            return None

        pending = _pop_pending_clarification(session_id)
        if pending is not None:
            cap_id, _created_at = pending
            if cap_id == 16:
                alt = GovernorMediator.parse_governed_invocation(t, session_id=None, memory_recall_topic=memory_recall_topic)
                if isinstance(alt, Invocation):
                    return alt
                if isinstance(alt, Clarification):
                    return alt
                if "\n" in t or len(t) < MIN_CLARIFICATION_QUERY_CHARS or len(t) > MAX_CLARIFICATION_QUERY_CHARS:
                    return Clarification(
                        capability_id=16,
                        message=(
                            "Please provide a short search query (2-500 characters) on a single line."
                        ),
                    )
                return _cap16_invocation_or_trial_unavailable({"query": t})
            return None

        # Memory search must be checked before SEARCH_RE — "look up my notes on X" matches
        # both SEARCH_RE ("look up ...") and MEMORY_SEARCH_RE.  Memory intent is specific.
        mem_search_early = MEMORY_SEARCH_RE.match(t)
        if mem_search_early:
            return _invocation_if_enabled(61, {"action": "search", "query": mem_search_early.group("query").strip()})

        # Explicit saved-memory recall is local even when the topic sounds time-sensitive.
        memory_topic_match = MEMORY_TOPIC_RE.fullmatch(t)
        if MEMORY_TOPIC_FOLLOWUP_RE.fullmatch(t):
            memory_topic = memory_recall_topic
        elif memory_topic_match and (memory_topic_match.group("topic") or "").lower() != "me":
            memory_topic = (memory_topic_match.group("topic") or "").strip()
            if MEMORY_TOPIC_REFERENCE_RE.fullmatch(memory_topic):
                memory_topic = memory_recall_topic
        else:
            memory_topic = None
        if memory_topic is not None:
            if not memory_topic:
                return Clarification(
                    capability_id=61,
                    message="What topic should I look for in your saved memories?",
                    expects_memory_topic=True,
                )
            return _invocation_if_enabled(61, {"action": "search", "query": memory_topic})

        if WEATHER_RE.match(t):
            weather_location = EXPLICIT_WEATHER_LOCATION_RE.match(t)
            location = (
                re.sub(r"\s+", " ", weather_location.group("location")).strip(" ,.")
                if weather_location
                else ""
            )
            weather_scope = "tomorrow" if re.search(r"\btomorrow\b", t, re.IGNORECASE) else "today"
            weather_params = {"scope": "tomorrow"} if weather_scope == "tomorrow" else {}
            if location:
                weather_params["location"] = location
            return _invocation_if_enabled(55, weather_params)

        calendar_date = re.fullmatch(r"calendar on (\d{4}-\d{2}-\d{2})", t, re.IGNORECASE)
        if calendar_date:
            return _invocation_if_enabled(57, {"scope": "date", "date": calendar_date.group(1)})
        calendar_text = normalize_intent_apostrophes(t)
        if CALENDAR_RE.match(calendar_text):
            return _invocation_if_enabled(57, {"scope": _calendar_scope_from_text(calendar_text)})

        if (
            str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() == "trial"
            and TRIAL_EXPLICIT_SCHEDULE_RE.search(t)
            and not _skip_trial_schedule_guard
        ):
            local_candidate = GovernorMediator.parse_governed_invocation(
                t,
                session_id=None,
                memory_recall_topic=memory_recall_topic,
                _skip_trial_schedule_guard=True,
            )
            if _is_trial_enabled_local_route(local_candidate):
                return local_candidate
            return None

        if is_trial_local_current_info_chat(t):
            return None

        # TODAY_NEWS_RE must fire before NEWS_RE — "today's news" is specific to Cap 50
        if TODAY_NEWS_RE.match(t):
            return _invocation_if_enabled(50, {"read_sources": True})

        if NEWS_RE.match(t):
            return _invocation_if_enabled(56, {})

        category_news = SHOW_CATEGORY_NEWS_RE.match(t)
        if category_news:
            category_key = _match_news_category(category_news.group("category") or "")
            if category_key:
                return _invocation_if_enabled(
                    49,
                    {"selection": "category", "category_key": category_key},
                )

        if SYSTEM_RE.match(t):
            return _invocation_if_enabled(32, {})

        if SCREEN_CAPTURE_RE.match(t):
            return _invocation_if_enabled(58, {"invocation_source": "text"})

        if SCREEN_ANALYSIS_RE.match(t):
            return _invocation_if_enabled(
                59,
                {
                    "invocation_source": "text",
                    "query": t.strip(),
                },
            )

        if EXPLAIN_ANYTHING_RE.match(t):
            return _invocation_if_enabled(
                60,
                {
                    "invocation_source": "text",
                    "query": t.strip(),
                },
            )

        if EXPLAIN_FOLLOWUP_RE.match(t):
            return _invocation_if_enabled(
                60,
                {
                    "invocation_source": "text",
                    "query": t.strip(),
                    "followup": True,
                },
            )

        tm = TOPIC_UPDATES_RE.match(t)
        if tm:
            topic_query = (tm.group("topic") or "").strip()
            if topic_query:
                return _invocation_if_enabled(49, {"selection": "topic", "topic_query": topic_query, "recent": True})

        m = SOURCE_RELIABILITY_RE.match(t)
        if m:
            return _invocation_if_enabled(
                48,
                {
                    "query": m.group("q").strip(),
                    "analysis_focus": "source_reliability",
                },
            )

        m = INTEL_RESEARCH_RE.match(t)
        if m:
            return _invocation_if_enabled(48, {"query": m.group("q").strip()})

        m = NATURAL_RESEARCH_RE.match(t)
        if m:
            lower_t = t.lower()
            if lower_t.startswith(("tell me about", "help me understand", "explain ")):
                if not (
                    any(term in lower_t for term in TIME_SENSITIVITY_TERMS)
                    or any(term in lower_t for term in FINANCE_TERMS)
                    or any(term in lower_t for term in LEGAL_POLICY_TERMS)
                    or _looks_like_time_sensitive_finance_or_policy_query(t)
                    or _looks_like_evidence_sensitive_health_query(t)
                ):
                    return None
            return _invocation_if_enabled(48, {"query": m.group("q").strip()})

        m = WHY_RESEARCH_RE.match(t)
        if m:
            return _invocation_if_enabled(48, {"query": f"why {m.group('q').strip()} is changing"})

        # Verify/fact-check intent must be checked BEFORE Cap 16 heuristics.
        # Phrases like "is it true that vaccines..." match CLAIM_CHECK_RE (Cap 16)
        # and health heuristics — but should route to Cap 31 (response_verification).
        vm_early = VERIFY_RE.match(t)
        if vm_early:
            _ve_candidate = (vm_early.group("text") or "").strip()
            if _ve_candidate.lower() in {"this", "that", "it"}:
                _ve_candidate = ""
            return _invocation_if_enabled(31, {"text": _ve_candidate})

        if MORNING_BRIEF_RE.match(t):
            return _invocation_if_enabled(63, {"template_id": "morning_brief", "triggered_by": "user_command"})

        m = LATEST_ON_RE.match(t)
        if m:
            return _cap16_invocation_or_trial_unavailable({"query": m.group("q").strip()})

        m = FIND_CURRENT_INFO_RE.match(t)
        if m:
            return _cap16_invocation_or_trial_unavailable({"query": m.group("q").strip()})

        if VAGUE_CURRENT_HISTORY_RE.match(t):
            if str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() == "trial":
                return _cap16_invocation_or_trial_unavailable({"query": t.strip()})
            return Clarification(
                capability_id=16,
                message=(
                    "What topic or place should I check? I won't treat an unrelated result "
                    "as evidence for a broad 'what happened' question."
                ),
            )

        m = TOPICAL_LATEST_NEWS_RE.match(t)
        if m:
            return _cap16_invocation_or_trial_unavailable(
                {"query": f"latest {m.group('q').strip()} news"}
            )

        m = CLAIM_CHECK_RE.match(t)
        if m:
            return _cap16_invocation_or_trial_unavailable({"query": m.group("q").strip()})

        if str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() == "trial" and (
            _looks_like_time_sensitive_finance_or_policy_query(t)
            or _looks_like_evidence_sensitive_health_query(t)
        ):
            return _cap16_invocation_or_trial_unavailable({"query": t.strip()})

        if (
            CURRENT_INFO_QUESTION_RE.match(t) or CURRENT_INFO_EXISTENCE_RE.match(t)
        ) and not CURRENT_INFO_LOCAL_SOURCE_RE.search(t):
            if is_trial_local_current_info_chat(t):
                return None
            return _cap16_invocation_or_trial_unavailable({"query": t.strip()})
        if _looks_like_time_sensitive_finance_or_policy_query(t):
            return _cap16_invocation_or_trial_unavailable({"query": t.strip()})
        if _looks_like_evidence_sensitive_health_query(t):
            return _cap16_invocation_or_trial_unavailable({"query": t.strip()})

        m = SEARCH_RE.match(t)
        if m:
            search_query = _normalize_search_query(m.group("q"))
            if is_private_google_drive_search(t):
                return Clarification(
                    capability_id=16,
                    message=PRIVATE_GOOGLE_DRIVE_SEARCH_RESPONSE,
                )
            if is_private_google_calendar_search(t):
                return Clarification(
                    capability_id=16,
                    message=PRIVATE_GOOGLE_CALENDAR_SEARCH_RESPONSE,
                )
            lowered_query = search_query.lower()
            if lowered_query.startswith(("memories for ", "memory for ", "memory ", "memories ")):
                memory_query = re.sub(r"^(?:my\s+)?memories?\s+for\s+", "", search_query, flags=re.IGNORECASE)
                memory_query = re.sub(r"^(?:my\s+)?memories?\s+", "", memory_query, flags=re.IGNORECASE)
                memory_query = re.sub(r"^memory\s+", "", memory_query, flags=re.IGNORECASE).strip()
                if memory_query:
                    return _invocation_if_enabled(61, {"action": "search", "query": memory_query})
            return _cap16_invocation_or_trial_unavailable({"query": search_query})

        if (
            str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip() == "trial"
            and TRIAL_EXPLICIT_WEB_SEARCH_RE.match(t)
        ):
            return Clarification(
                capability_id=16,
                message="Web search isn't available in this trial version.",
            )

        if DOC_LIST_RE.match(t):
            return _invocation_if_enabled(54, {"action": "list"})

        m = OPEN_FOLDER_RE.match(t) or OPEN_FOLDER_FRIENDLY_RE.match(t) or SHOW_FOLDER_RE.match(t) or GO_TO_FOLDER_RE.match(t)
        if m:
            return _invocation_if_enabled(22, {"target": m.group("folder").strip().lower()})

        if OPEN_NOVA_PROJECT_FOLDER_RE.match(t):
            project_root = Path(__file__).resolve().parents[3]
            return _invocation_if_enabled(22, {"path": str(project_root)})

        m = GO_TO_SITE_RE.match(t)
        if m:
            target = _normalize_web_target(m.group("target"))
            if target and _looks_like_web_target(m.group("target"), target):
                return _invocation_if_enabled(17, {"target": target.lower()})

        m = OPEN_FILE_RE.match(t)
        if m:
            return _invocation_if_enabled(22, {"path": m.group("path").strip()})

        m = OPEN_SOURCE_INDEX_RE.match(t)
        if m:
            source_index = int(m.group("idx")) if m.group("idx") else ORDINAL_WORD_TO_INDEX.get(
                str(m.group("ordinal") or "").strip().lower()
            )
            if source_index:
                return _invocation_if_enabled(17, {"source_index": source_index})

        m = OPEN_ARTICLE_INDEX_RE.match(t)
        if m:
            source_index = int(m.group("idx")) if m.group("idx") else ORDINAL_WORD_TO_INDEX.get(
                str(m.group("ordinal") or "").strip().lower()
            )
            if source_index:
                return _invocation_if_enabled(17, {"source_index": source_index})

        m = PREVIEW_SOURCE_INDEX_RE.match(t)
        if m:
            return _invocation_if_enabled(17, {"source_index": int(m.group("idx")), "preview": True})

        m = OPEN_WEBSITE_RE.match(t)
        if m:
            target = _normalize_web_target(m.group("target"))
            if target:
                return _invocation_if_enabled(17, {"target": target.lower()})

        m = OPEN_RE.match(t)
        if m:
            return _invocation_if_enabled(17, {"target": m.group("name").strip().lower()})

        m = PREVIEW_WEBSITE_RE.match(t)
        if m:
            target = _normalize_web_target(m.group("target"))
            if target:
                return _invocation_if_enabled(17, {"target": target.lower(), "preview": True})

        m = OPEN_NAME_RE.match(t)
        if m:
            raw_target = m.group("target")
            target = _normalize_web_target(raw_target)
            if len(target.split()) == 1 and len(target) <= 2:
                return Clarification(
                    capability_id=17,
                    message=(
                        f"I might have misheard '{target}'. "
                        "Please say the full website or file name."
                    ),
                )
            # Keep single-token website shorthand behavior (e.g., "open github").
            if re.fullmatch(r"[A-Za-z0-9_]+", target):
                return _invocation_if_enabled(17, {"target": target.lower()})
            if _looks_like_web_target(raw_target, target):
                return _invocation_if_enabled(17, {"target": target.lower()})
            if _looks_like_local_path(target):
                return _invocation_if_enabled(22, {"path": target})
            return Clarification(
                capability_id=17,
                message=(
                    f"I want to confirm: did you mean a website or a local file for '{target}'? "
                    f"Say 'open website {target}' or 'open file {target}'."
                ),
            )

        speak_text_match = re.match(
            r"^\s*(?:speak|say|read(?:\s+aloud)?)\s*:\s*(?P<text>.+?)\s*$",
            t,
            re.IGNORECASE,
        )
        if speak_text_match:
            return _invocation_if_enabled(18, {"text": speak_text_match.group("text").strip()})

        if re.match(r"^\s*(speak that|read that|say it|read this out loud|say this out loud|read that to me)\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(18, {})

        if re.match(r"^\s*(?:volume\s+up|turn(?: the)? volume up|turn up(?: the)? volume|make it louder|make the volume louder|louder|too quiet|it(?:'s| is) too quiet)\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(19, {"action": "up"})
        if re.match(r"^\s*(?:volume\s+down|turn(?: the)? volume down|turn down(?: the)? volume|make it quieter|make the volume quieter|make it softer|quieter|lower (?:the )?volume|too loud|it(?:'s| is) too loud)\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(19, {"action": "down"})
        if re.match(r"^\s*(?:mute|mute volume|volume mute|volume off|silence|sound off|go silent)\s*$", t, re.IGNORECASE):
            if not _platform_supports_volume_action("mute"):
                return Clarification(
                    capability_id=19,
                    message=(
                        "Explicit mute is not available on this device yet. "
                        "Try volume up, volume down, or set volume to a level."
                    ),
                )
            return _invocation_if_enabled(19, {"action": "mute"})
        if re.match(r"^\s*(?:unmute|unmute volume|volume unmute)\s*$", t, re.IGNORECASE):
            if not _platform_supports_volume_action("unmute"):
                return Clarification(
                    capability_id=19,
                    message=(
                        "Explicit unmute is not available on this device yet. "
                        "Try volume up, volume down, or set volume to a level."
                    ),
                )
            return _invocation_if_enabled(19, {"action": "unmute"})

        m = SET_VOLUME_RE.match(t)
        if m:
            return _invocation_if_enabled(19, {"action": "set", "level": int(m.group("level"))})
        m = VOLUME_VALUE_RE.match(t)
        if m:
            return _invocation_if_enabled(19, {"action": "set", "level": int(m.group("level"))})

        if re.match(r"^\s*(?:brightness\s+up|turn(?: the)? brightness up|make(?: (?:the\s+)?screen)? brighter|screen\s+brighter|brighter)\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(21, {"action": "up"})
        if re.match(r"^\s*(?:brightness\s+down|turn(?: the)? brightness down|make(?: (?:the\s+)?screen)? dimmer|screen\s+(?:brightness\s+)?down|dim\s+(?:the\s+)?screen|screen\s+dimmer)\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(21, {"action": "down"})
        if re.match(r"^\s*(?:increase|raise)\s+(?:screen\s+)?brightness\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(21, {"action": "up"})
        if re.match(r"^\s*(?:decrease|lower|dim)\s+(?:screen\s+)?brightness\s*$", t, re.IGNORECASE):
            return _invocation_if_enabled(21, {"action": "down"})

        m = SET_BRIGHTNESS_RE.match(t)
        if m:
            return _invocation_if_enabled(21, {"action": "set", "level": int(m.group("level"))})
        m = BRIGHTNESS_VALUE_RE.match(t)
        if m:
            return _invocation_if_enabled(21, {"action": "set", "level": int(m.group("level"))})

        media_action_match = re.match(
            r"^\s*(?P<action>play|pause|resume)(?:\s+(?:the\s+)?(?:music|song|playback|audio))?\s*$",
            t,
            re.IGNORECASE,
        )
        if media_action_match:
            media_action = media_action_match.group("action").lower()
            if not _platform_supports_media_action(media_action):
                return Clarification(
                    capability_id=20,
                    message="Explicit play, pause, and resume are not available on this device yet.",
                )
            return _invocation_if_enabled(20, {"action": media_action})

        if re.match(r"^\s*(?:stop|pause)\s+(?:the\s+)?(?:music|song|playback|audio)\s*$", t, re.IGNORECASE):
            if _platform_supports_media_action("pause"):
                return _invocation_if_enabled(20, {"action": "pause"})

        if INTEL_BRIEF_RE.match(t):
            return _invocation_if_enabled(50, {})

        if FULL_SYNTHESIS_RE.match(t):
            return _invocation_if_enabled(50, {"read_sources": True})

        # TODAY_NEWS_RE check removed: unreachable — early pre-check at L902 returns first.

        m = EXPAND_STORY_INDEX_RE.match(t)
        if m:
            return _invocation_if_enabled(50, {"action": "expand_cluster", "story_id": int(m.group("idx"))})

        m = COMPARE_HEADLINE_INDEX_RE.match(t)
        if m:
            return _invocation_if_enabled(
                49,
                {
                    "action": "compare_indices",
                    "left_index": int(m.group("left")),
                    "right_index": int(m.group("right")),
                },
            )

        m = STORY_PAGE_SUMMARY_RE.match(t) or STORY_PAGE_SUMMARY_ALT_RE.match(t)
        if m:
            return _invocation_if_enabled(
                49,
                {
                    "action": "story_page_summary",
                    "story_index": int(m.group("idx")),
                },
            )

        m = SOURCE_SUPPORT_STORY_RE.match(t)
        if m:
            return _invocation_if_enabled(
                49,
                {
                    "action": "story_page_summary",
                    "story_index": int(m.group("idx")),
                },
            )

        m = ORDINAL_STORY_PAGE_SUMMARY_RE.match(t)
        if m:
            story_index = ORDINAL_WORD_TO_INDEX.get(str(m.group("ordinal") or "").strip().lower())
            if story_index:
                return _invocation_if_enabled(
                    49,
                    {
                        "action": "story_page_summary",
                        "story_index": story_index,
                    },
                )

        m = COMPARE_ORDINAL_STORIES_RE.match(t)
        if m:
            left_index = ORDINAL_WORD_TO_INDEX.get(str(m.group("left") or "").strip().lower())
            right_index = ORDINAL_WORD_TO_INDEX.get(str(m.group("right") or "").strip().lower())
            if left_index and right_index:
                return _invocation_if_enabled(
                    49,
                    {
                        "action": "compare_indices",
                        "left_index": left_index,
                        "right_index": right_index,
                    },
                )

        m = RECALL_STORY_INDEX_RE.match(t)
        if m:
            return _invocation_if_enabled(
                49,
                {"selection": "indices", "indices": [int(m.group("idx"))]},
            )

        m = COMPARE_STORY_INDEX_RE.match(t)
        if m:
            if not re.search(r"\bstory\b", t, re.IGNORECASE):
                return _invocation_if_enabled(
                    50,
                    {
                        "action": "compare_clusters",
                        "left_story_id": int(m.group("left")),
                        "right_story_id": int(m.group("right")),
                    },
                )
            return _invocation_if_enabled(
                49,
                {
                    "action": "compare_indices",
                    "left_index": int(m.group("left")),
                    "right_index": int(m.group("right")),
                },
            )

        m = TRACK_STORY_INDEX_RE.match(t)
        if m:
            return _invocation_if_enabled(50, {"action": "track_cluster", "story_id": int(m.group("idx"))})

        if TOPIC_MAP_RE.match(t):
            return _invocation_if_enabled(51, {})

        m = TRACK_STORY_RE.match(t)
        if m:
            topic = (m.group("topic1") or m.group("topic2") or "").strip()
            return _invocation_if_enabled(52, {"action": "track", "topic": topic})

        m = STORY_TRACKER_SHORTHAND_RE.match(t)
        if m:
            return _invocation_if_enabled(52, {"action": "track", "topic": m.group("topic").strip()})

        m = FOLLOW_STORY_RE.match(t)
        if m:
            return _invocation_if_enabled(52, {"action": "track", "topic": m.group("topic").strip()})

        m = UPDATE_STORY_RE.match(t)
        if m:
            topic = (m.group("topic1") or m.group("topic2") or m.group("topic3") or m.group("topic4") or m.group("topic5") or m.group("topic6") or "").strip()
            return _invocation_if_enabled(52, {"action": "update", "topic": topic})

        if UPDATE_TRACKED_STORIES_RE.match(t):
            return _invocation_if_enabled(52, {"action": "update_all"})

        if BRIEF_WITH_TRACKING_RE.match(t):
            return _invocation_if_enabled(52, {"action": "brief_with_tracking"})

        m = LINK_STORY_RE.match(t)
        if m:
            return _invocation_if_enabled(
                52,
                {"action": "link", "topics": [m.group("left").strip(), m.group("right").strip()]},
            )

        m = STOP_TRACKING_RE.match(t)
        if m:
            return _invocation_if_enabled(52, {"action": "stop", "topic": m.group("topic").strip()})

        if SHOW_REL_GRAPH_RE.match(t):
            return _invocation_if_enabled(53, {"action": "show_graph"})

        som = SECOND_OPINION_RE.match(t)
        if som:
            candidate = (som.group("text") or "").strip()
            if candidate.lower() in {"this", "that", "it"}:
                candidate = ""
            return _invocation_if_enabled(62, {"text": candidate})

        # VERIFY_RE check removed: unreachable — early pre-check at L986 returns first.

        m = DOC_CREATE_RE.match(t)
        if m:
            return _invocation_if_enabled(54, {"action": "create", "topic": m.group("topic").strip()})

        m = DOC_SUMMARIZE_RE.match(t)
        if m:
            params: Dict[str, Any] = {"action": "summarize_doc"}
            if m.group("doc_id"):
                params["doc_id"] = int(m.group("doc_id"))
            return _invocation_if_enabled(54, params)

        m = DOC_EXPLAIN_SECTION_RE.match(t)
        if m:
            params: Dict[str, Any] = {"action": "explain_section", "section_number": int(m.group("section"))}
            if m.group("doc_id"):
                params["doc_id"] = int(m.group("doc_id"))
            return _invocation_if_enabled(54, params)

        if DOC_LIST_RE.match(t):
            return _invocation_if_enabled(54, {"action": "list"})

        m = MEMORY_SAVE_THREAD_DECISION_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "save_thread_decision",
                    "thread_name": m.group("thread_name").strip(),
                    "decision": m.group("decision").strip(),
                },
            )

        m = MEMORY_SAVE_THREAD_SNAPSHOT_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "save_thread_snapshot",
                    "thread_name": m.group("thread_name").strip(),
                },
            )

        m = MEMORY_LIST_THREAD_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "list",
                    "thread_name": m.group("thread_name").strip(),
                },
            )

        if MEMORY_OVERVIEW_RE.match(t):
            return _invocation_if_enabled(61, {"action": "overview"})

        m = MEMORY_SAVE_FRIENDLY_RE.match(t)
        if m:
            body = m.group("body").strip()
            title = body.split(":")[0].strip()[:80] or "Saved memory"
            return _invocation_if_enabled(
                61,
                {
                    "action": "save",
                    "title": title,
                    "body": body,
                },
            )

        m = MEMORY_SAVE_NATURAL_RE.match(t)
        if m:
            body = m.group("body").strip()
            title = body.split(":")[0].strip()[:80] or "Saved memory"
            return _invocation_if_enabled(
                61,
                {
                    "action": "save",
                    "title": title,
                    "body": body,
                },
            )

        m = MEMORY_NOTE_RE.match(t)
        if m:
            body = m.group("body").strip()
            title = body.split(":")[0].strip()[:80] or "Note"
            return _invocation_if_enabled(
                61,
                {
                    "action": "save",
                    "title": title,
                    "body": body,
                },
            )

        m = MEMORY_I_NEED_REMEMBER_RE.match(t)
        if m:
            body = m.group("body").strip()
            title = body.split(":")[0].strip()[:80] or "Saved memory"
            return _invocation_if_enabled(
                61,
                {
                    "action": "save",
                    "title": title,
                    "body": body,
                },
            )

        m = MEMORY_SAVE_LATER_RE.match(t)
        if m:
            body = m.group("body").strip()
            title = body.split(":")[0].strip()[:80] or "Note"
            return _invocation_if_enabled(
                61,
                {
                    "action": "save",
                    "title": title,
                    "body": body,
                },
            )

        m = MEMORY_SAVE_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "save",
                    "title": m.group("title").strip(),
                    "body": m.group("body").strip(),
                },
            )

        m = MEMORY_LIST_RE.match(t)
        if m:
            params: Dict[str, Any] = {"action": "list"}
            tier = (m.group("tier") or "").strip().lower()
            if tier:
                params["tier"] = tier
            return _invocation_if_enabled(61, params)

        if MEMORY_LIST_FRIENDLY_RE.match(t):
            return _invocation_if_enabled(61, {"action": "list"})

        if MEMORY_RECENT_RE.match(t):
            return _invocation_if_enabled(61, {"action": "recent"})

        if MEMORY_RECALL_FRIENDLY_RE.match(t):
            return _invocation_if_enabled(61, {"action": "overview"})

        if MEMORY_SHOW_FRIENDLY_RE.match(t):
            return _invocation_if_enabled(61, {"action": "show", "item_id": "last"})

        if MEMORY_EXPORT_RE.match(t):
            return _invocation_if_enabled(61, {"action": "export"})

        m = MEMORY_SHOW_RE.match(t)
        if m:
            return _invocation_if_enabled(61, {"action": "show", "item_id": m.group("item_id").strip()})

        m = MEMORY_LOCK_RE.match(t)
        if m:
            return _invocation_if_enabled(61, {"action": "lock", "item_id": m.group("item_id").strip()})

        m = MEMORY_DEFER_RE.match(t)
        if m:
            return _invocation_if_enabled(61, {"action": "defer", "item_id": m.group("item_id").strip()})

        m = MEMORY_UNLOCK_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "unlock",
                    "item_id": m.group("item_id").strip(),
                },
            )

        m = MEMORY_DELETE_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "delete",
                    "item_id": m.group("item_id").strip(),
                },
            )

        m = MEMORY_DELETE_FRIENDLY_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "delete",
                    "item_id": (m.group("item_id") or "last").strip(),
                },
            )

        m = MEMORY_FORGET_THIS_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "delete",
                    "item_id": m.group("item_ref").strip().lower(),
                },
            )

        m = MEMORY_SUPERSEDE_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "supersede",
                    "item_id": m.group("item_id").strip(),
                    "new_title": m.group("title").strip(),
                    "new_body": m.group("body").strip(),
                },
            )

        m = MEMORY_EDIT_RE.match(t)
        if m:
            return _invocation_if_enabled(
                61,
                {
                    "action": "supersede",
                    "item_id": (m.group("item_id") or "last").strip(),
                    "new_title": "",
                    "new_body": m.group("body").strip(),
                },
            )

        if SHOPIFY_REPORT_RE.match(t):
            tl = t.lower()
            if any(c in tl for c in ("today", "daily")):
                period = "today"
            elif any(c in tl for c in ("last_90_days", "last 90 days", "90 days", "quarter")):
                period = "last_90_days"
            elif any(c in tl for c in ("last_30_days", "last 30 days", "30 days", "month")):
                period = "last_30_days"
            else:
                period = "last_7_days"
            return _invocation_if_enabled(65, {"period": period})

        m = SEND_EMAIL_DRAFT_RE.match(t)
        if m:
            to = (m.group("to") or "").strip()
            subject = (m.group("subject") or "").strip()
            return _invocation_if_enabled(
                64,
                {
                    "to": to,
                    "subject": subject,
                    "body_intent": subject or t,
                    "session_id": session_id or "",
                },
            )

        m = EMAIL_SHORTHAND_RE.match(t)
        if m:
            to = (m.group("to") or "").strip()
            subject = (m.group("subject") or "").strip()
            return _invocation_if_enabled(
                64,
                {
                    "to": to,
                    "subject": subject,
                    "body_intent": subject or t,
                    "session_id": session_id or "",
                },
            )

        if MORNING_BRIEF_RE.match(t):
            return _invocation_if_enabled(63, {"template_id": "morning_brief", "triggered_by": "user_command"})

        m = RUN_TEMPLATE_RE.match(t)
        if m:
            template_id = (m.group("template_id") or "").strip().lower()
            if template_id not in {"open", "search", "research", "summarize", "compare", "track", "memory"}:
                return _invocation_if_enabled(63, {"template_id": template_id, "triggered_by": "user_command"})

        m = COMPARE_STORY_RE.match(t)
        if m:
            return _invocation_if_enabled(
                53,
                {"action": "compare", "topic": m.group("topic").strip(), "days": int(m.group("days"))},
            )

        m = COMPARE_STORIES_RE.match(t)
        if m:
            return _invocation_if_enabled(
                53,
                {
                    "action": "compare_stories",
                    "topics": [m.group("left").strip(), m.group("right").strip()],
                },
            )

        m = SHOW_STORY_RE.match(t)
        if m:
            return _invocation_if_enabled(53, {"action": "show", "topic": m.group("topic").strip()})

        if LOCAL_PROJECT_SUMMARY_RE.match(t) and not re.search(
            r"\b(?:news|headlines?)\b", t, re.IGNORECASE
        ):
            return None

        hm = HEADLINE_SUMMARY_RE.match(t)
        if hm:
            selection = (hm.group("sel") or "").strip().lower()
            if selection in {"all", "all headlines"}:
                return _invocation_if_enabled(49, {"selection": "all"})
            if "news headlines" in selection or "headlines on the dashboard" in selection:
                return _invocation_if_enabled(49, {"selection": "all"})
            category_key = _match_news_category(selection)
            if category_key:
                return _invocation_if_enabled(49, {"selection": "category", "category_key": category_key})
            parsed = _parse_headline_selection(selection)
            if parsed:
                return _invocation_if_enabled(49, parsed)

        gm = GENERIC_NEWS_SUMMARY_RE.match(t)
        if gm:
            topic_query = (gm.group("topic") or "").strip()
            if topic_query:
                category_key = _match_news_category(topic_query)
                if category_key:
                    return _invocation_if_enabled(49, {"selection": "category", "category_key": category_key})
                return _invocation_if_enabled(49, {"selection": "topic", "topic_query": topic_query, "recent": True})
            if re.search(r"\b(today'?s|todays|latest|recent|current)\b", t, re.IGNORECASE):
                return _invocation_if_enabled(50, {"read_sources": True})
            return _invocation_if_enabled(49, {"selection": "all"})

        sm = SOURCE_NEWS_SUMMARY_RE.match(t)
        if sm:
            source_query = _normalize_source_query(sm.group("source") or "")
            if source_query:
                if source_query.lower() in {"today", "todays", "today's", "latest", "recent", "current", "the"}:
                    return _invocation_if_enabled(49, {"selection": "all"})
                category_key = _match_news_category(source_query)
                if category_key:
                    return _invocation_if_enabled(49, {"selection": "category", "category_key": category_key})
                return _invocation_if_enabled(49, {"selection": "source", "source_query": source_query})

        m = SET_REPORT_RE.match(t)
        if m:
            return _invocation_if_enabled(48, {"query": m.group("q").strip()})

        if re.search(r"\b(search(?: for)?|look up|research)\b", t, re.IGNORECASE):
            if session_id:
                _set_pending_clarification(session_id, 16)
                _evict_expired_pending_clarifications()
                return Clarification(capability_id=16, message="What would you like to search for?")
            return None

        m = COMMAND_ONLY_RE.match(t)
        if m:
            verb = (m.group("verb") or "").strip().lower()
            prompts: dict[str, tuple[int, str]] = {
                "open": (17, "What should I open? Try 'open the github website', 'open my downloads folder', or 'open file notes.txt'."),
                "search": (16, "What should I search for? Try something like 'search for latest Michigan weather' or 'look up local tax deadline'."),
                "research": (48, "What topic should I research? You can ask naturally, like 'research AI regulation trends'."),
                "summarize": (49, "What should I summarize? Try 'summarize today's news' or 'summarize doc 2'."),
                "compare": (53, "What should I compare? Try 'compare stories AI regulation and chip exports'."),
                "track": (52, "What topic should I track? Try 'follow story AI regulation'."),
                "memory": (
                    61,
                    "Try 'memory overview', 'what do you remember', 'recent memories', "
                    "'search memories for <topic>', 'remember this: <text>', "
                    "'list memories', 'memory show <id>', or 'memory export'.",
                ),
            }
            cap_id, message = prompts.get(verb, (16, "Could you clarify that request?"))
            return Clarification(capability_id=cap_id, message=message)

        return None

    @staticmethod
    def clear_session(session_id: str) -> None:
        _pop_pending_clarification(session_id)

    @staticmethod
    def clear_stale_sessions() -> None:
        _evict_expired_pending_clarifications()
