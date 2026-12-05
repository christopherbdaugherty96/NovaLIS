# src/websocket/intent_patterns.py
"""
Intent recognition patterns for the Nova brain server session loop.

All regex patterns, command sets, and pure intent-matching helpers live here.
Extracted from brain_server.py to keep the orchestration file focused on
session state and routing rather than pattern definitions.

Nothing in this module touches session state, globals, or network I/O.
"""
from __future__ import annotations

import re

from src.build_phase import PHASE_4_2_ENABLED
from src.conversation.local_conversation_summary import (
    LOCAL_CONVERSATION_SUMMARY_RE as LOCAL_CONVERSATION_SUMMARY_RE,
)

# -------------------------------------------------
# Phase 4.2 patterns
# -------------------------------------------------
PHASE42_QUERY_RE = re.compile(
    r"^\s*(?:phase\s*4\.?2|phase42|orthogonal(?:\s+analysis)?)\s*(?:[:\-]\s*|\s+)(?P<query>.+)\s*$",
    re.IGNORECASE,
)
PHASE42_HELP_COMMANDS = {
    "phase42",
    "phase 4.2",
    "orthogonal analysis",
    "phase42 help",
    "orthogonal help",
}

# -------------------------------------------------
# Email inbox intent (RC-1)
# "open my email", "check my email", "my inbox" etc. → immediate scoped
# response explaining Nova's mailto-only email scope.
# Handled before the governor so Cap 17 (website) never scoops it.
# -------------------------------------------------
EMAIL_INBOX_RE = re.compile(
    r"^\s*(?:"
    r"open(?:\s+my)?\s+email(?:\s+inbox|s?)?"
    r"|check(?:\s+my)?\s+email(?:\s+inbox|s?)?"
    r"|(?:my\s+)?(?:email\s+)?inbox"
    r"|read(?:\s+my)?\s+emails?"
    r"|show(?:\s+me)?\s+(?:my\s+)?emails?"
    r"|email\s+(?:account|client|app)"
    r")\s*$",
    re.IGNORECASE,
)

EMAIL_INBOX_RESPONSE = (
    "Email in Nova is mailto-based — I can open a draft in your default mail app, "
    "but I don't have inbox access. Want me to draft an email?"
)

# -------------------------------------------------
# Help — orienting form (RC-7)
# "help me", "i need help", "can you help" → short orienting question.
# These are NOT capability lookups — the user doesn't know what to ask.
# -------------------------------------------------
HELP_ORIENT_RE = re.compile(
    r"^\s*(?:"
    r"help\s+me"
    r"|i\s+(?:need|want)\s+(?:some\s+)?help"
    r"|can\s+you\s+help(?:\s+me)?"
    r"|could\s+you\s+help(?:\s+me)?"
    r"|i\s+(?:could\s+)?use\s+(?:some\s+)?help"
    r"|not\s+sure\s+what\s+to\s+(?:ask|do|say)"
    r"|where\s+do\s+i\s+(?:start|begin)"
    r")\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Ambient clarification patterns (RC-2, RC-3, RC-5, RC-6)
# Context-free follow-ups and informal confusion phrases that require
# prior session state to answer. Without context → immediate clarification.
# With prior context → let the LLM handle as a follow-up.
#
# Structure: (pattern, clarification_prompt)
# -------------------------------------------------
AMBIENT_CLARIFICATION_PATTERNS = [
    # RC-2: context-free follow-ups
    (
        re.compile(
            r"^\s*(?:tell\s+me\s+more(?:\s+about\s+that)?|go\s+deeper(?:\s+on\s+that)?|expand(?:\s+on\s+that)?|"
            r"more\s+detail(?:s)?(?:\s+please)?|elaborate(?:\s+on\s+that)?|"
            r"give\s+me\s+more(?:\s+detail)?|can\s+you\s+expand(?:\s+on\s+that)?)\s*$",
            re.IGNORECASE,
        ),
        "What should I go deeper on?",
    ),
    # RC-3: context-free error/failure questions
    (
        re.compile(
            r"^\s*(?:what\s+went\s+wrong|why\s+didn'?t\s+(?:that|it)\s+work|"
            r"what\s+(?:failed|broke)|why\s+(?:is\s+it|did\s+it)\s+(?:fail(?:ing)?|broken?|not\s+work(?:ing)?)|"
            r"what(?:'s| is)\s+(?:the\s+)?(?:error|problem|issue))\s*$",
            re.IGNORECASE,
        ),
        "What situation are you asking about?",
    ),
    # RC-5: informal confusion
    (
        re.compile(
            r"^\s*(?:idk\s+what\s+to\s+do|i\s+(?:don'?t|do\s+not)\s+know\s+(?:what\s+to\s+(?:do|ask|say)|where\s+to\s+start|how\s+to\s+use\s+this)|"
            r"i'?m\s+(?:lost|stuck|confused)|i\s+have\s+no\s+idea|not\s+sure\s+where\s+to\s+start|"
            r"what\s+do\s+i\s+(?:even\s+)?do|where\s+do\s+i\s+start)\s*$",
            re.IGNORECASE,
        ),
        "Sounds like you're stuck — what are you working on?",
    ),
    # RC-6: context-free failure diagnosis
    (
        re.compile(
            r"^\s*(?:why\s+did\s+(?:that|it)\s+fail|why\s+(?:did\s+it|is\s+it)\s+stop(?:ped)?|"
            r"why\s+isn'?t\s+(?:this|it|that)\s+work(?:ing)?|what'?s?\s+wrong\s+with\s+(?:it|this|that))\s*$",
            re.IGNORECASE,
        ),
        "What was the action or step that failed?",
    ),
    # RC-4: daily intent → clarification
    (
        re.compile(
            r"^\s*(?:what\s+should\s+i\s+do\s+today|what(?:'s| is)\s+(?:my\s+)?(?:plan|agenda)\s+(?:for\s+)?today|"
            r"what\s+do\s+i\s+need\s+to\s+do\s+today|what(?:'s| is)\s+on\s+my\s+plate(?:\s+today)?)\s*$",
            re.IGNORECASE,
        ),
        "Are you checking your schedule, or looking for a productivity plan?",
    ),
]

# -------------------------------------------------
# Capability help — explicit lookup form
# "help", "what can you do", "capabilities" → full capability list.
# -------------------------------------------------
CAPABILITY_HELP_RE = re.compile(
    r"^\s*(?:"
    r"what can (?:you|nova) (?:actually )?do(?: right now)?"
    r"|what can u do"
    r"|nova what can you do"
    r"|tell me what you can do"
    r"|show me what you can do"
    r"|show capabilities"
    r"|show your capabilities"
    r"|show me your capabilities"
    r"|what capabilities do you have"
    r"|what capabilities can you do"
    r"|what capabilities are active"
    r"|what tools can (?:you|nova) use"
    r"|what (?:is|are) (?:connected|configured|enabled|unavailable)(?: right now)?"
    r"|what (?:are you|is nova) configured to do"
    r"|what requires approval"
    r"|can you access shopify"
    r"|can you draft an email"
    r"|can you change (?:my|the)?\s*volume"
    r"|can you change (?:my|the)?\s*brightness"
    r"|can you open (?:my )?(?:files?|folders?)"
    r"|can you access (?:my )?calendar"
    r"|can you remember (?:things|information|this)"
    r"|can you search (?:the )?web"
    r"|can you check (?:the )?weather"
    r"|capabilities"
    r"|help capabilities"
    r"|help"
    r")\s*$",
    re.IGNORECASE,
)

OPENCLAW_CAPABILITY_HELP_RE = re.compile(
    r"^\s*(?:"
    r"what openclaw tools can (?:you|nova) use"
    r"|what openclaw actions can (?:you|nova) do"
    r"|what can openclaw do directly"
    r"|can (?:you|nova) use openclaw"
    r")\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Time query
# -------------------------------------------------
TIME_QUERY_RE = re.compile(
    r"^\s*(?:"
    r"time"
    r"|current time"
    r"|local time"
    r"|time now"
    r"|what(?:'s| is)\s+(?:the\s+)?time"
    r"|what time is it"
    r"|tell me(?:\s+the)?\s+time"
    r"|what day is it"
    r"|what(?:'s| is)\s+(?:the\s+)?date(?:\s+today)?"
    r"|what(?:'s| is)\s+today'?s?\s+date"
    r"|what(?:'s| is)\s+today"
    r")\s*$",
    re.IGNORECASE,
)

# Current-session activity recap. Keep this intentionally exact so generic
# research/context questions containing "what happened" remain untouched.
SESSION_ACTIVITY_RECAP_RE = re.compile(
    r"^\s*(?:"
    r"what did you actually do"
    r"|what actions did you perform"
    r"|what happened during this session"
    r"|what can you verify happened"
    r")\s*[?!.]*\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Reminder without time — clarification response
# "remind me to call mom" (no "at TIME") → ask for time
# Full form handled by REMIND_ME_RE downstream.
# -------------------------------------------------
REMIND_ME_TIMELESS_RE = re.compile(
    r"^\s*(?:remind\s+me\s+to\s+.+|set\s+(?:a\s+)?reminder(?:\s+to\s+.+)?|add\s+(?:a\s+)?reminder(?:\s+to\s+.+)?)\s*$",
    re.IGNORECASE,
)
REMIND_ME_TIMELESS_RESPONSE = (
    "I need a time to set that reminder. Try: \"remind me at 3pm to call mom\" "
    "or \"remind me daily at 9am to check email\"."
)

# Reminder delivery is local/dashboard-only. Questions about background or
# closed-app delivery must not reach advisory GeneralChat, where streamed text
# could manufacture an unsupported alert capability before final correction.
REMINDER_BACKGROUND_DELIVERY_RE = re.compile(
    r"^\s*(?=.*\b(?:remind\w*|notif\w*|alert\w*)\b)"
    r"(?=.*\b(?:background|closed|offline|not\s+running)\b).+\s*$",
    re.IGNORECASE,
)
REMINDER_BACKGROUND_DELIVERY_RESPONSE = (
    "Nova can notify you while its local backend is running, including when the dashboard "
    "is minimized or closed. If Nova was quit, the reminder is shown as missed the next time "
    "Nova starts. Delivery while signed out is not supported. If the screen turns off without "
    "the laptop sleeping, or if the laptop sleeps, Windows may put the reminder only in Win + N "
    "and delay its banner until the screen returns. Sleep/wake visible delivery is not promised."
)
REMINDER_SAVE_STATUS_RE = re.compile(
    r"^\s*(?:did\s+you\s+save\s+(?:that|the|my)\s+reminder"
    r"|was\s+(?:that|the|my)\s+reminder\s+saved"
    r"|is\s+(?:that|the|my)\s+reminder\s+saved)\??\s*$",
    re.IGNORECASE,
)
REMINDER_ACTION_REQUEST_RE = re.compile(
    r"^\s*(?:remind\s+me\s+(?:at|on|today|tomorrow|daily|next|in\s+\d+)\b.*"
    r"|(?:set|add)\s+(?:a\s+)?reminder"
    r"(?:\s+(?:at|on|today|tomorrow|daily|for|to)\b.*)?)\s*$",
    re.IGNORECASE,
)
REMINDER_ACTION_UNPARSED_RESPONSE = (
    "I couldn't parse a supported reminder time, so no reminder was saved. Try: "
    '"remind me tomorrow at 2 PM to test Nova".'
)

# Calendar writes are not implemented. These action-shaped forms must remain
# deterministic so they cannot fall through to advisory GeneralChat and produce
# an unsupported completion claim. A local Nova reminder may be offered as a
# separate, explicit destination by the session handler.
CALENDAR_WRITE_REQUEST_RE = re.compile(
    r"^\s*(?:"
    r"(?:add|put|block)\s+.+?\s+(?:to|on)\s+(?:(?:my|the)\s+)?calendar"
    r"(?:\s+(?:at|on|for|to)\s+.+)?"
    r"|add\s+(?:this\s+)?to\s+(?:(?:my|the|google)\s+)?calendar"
    r"(?:\s+(?:at|on|for|to)\s+.+)?"
    r"|(?:add|schedule)\s+.+?\b(?:appointment|meeting)\s+(?:today|tomorrow)"
    r"(?:\s+(?:at|for)\s+(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?|noon|midnight))?"
    r"|schedule\s+(?:this|the|an?)\s+event"
    r"(?:\s+(?:at|on|for|to|called|named)\s+.+)?"
    r"|(?:create|add)\s+(?:an?\s+)?(?:calendar\s+)?event"
    r"(?:\s+(?:at|on|for|to|called|named)\s+.+)?"
    r")\s*$",
    re.IGNORECASE,
)

REMINDER_BODY_FIRST_RE = re.compile(
    r"^\s*remind\s+me\s+to\s+(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
REMINDER_TIME_ONLY_RE = re.compile(
    r"^\s*remind\s+me(?:\s+(?P<daily>daily))?\s+at\s+(?P<time>(?!.*\s+to\s+).+?)\s*$",
    re.IGNORECASE,
)
REMINDER_PLAIN_TIME_RE = re.compile(
    r"^\s*(?:(?:today|tomorrow)\s+(?:at\s+)?)?(?:"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm)?"
    r"|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(?:am|pm)"
    r")\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Local project patterns
# -------------------------------------------------
LOCAL_PROJECT_CURRENT_RE = re.compile(
    r"^\s*(?P<action>audit|summarize|explain)\s+(?:this\s+)?(?P<kind>repo(?:sitory)?|project|folder)\s*$",
    re.IGNORECASE,
)
LOCAL_PROJECT_TARGET_RE = re.compile(
    r"^\s*(?P<action>audit|summarize)\s+(?P<kind>repo(?:sitory)?|project|folder)\s+(?P<target>.+?)\s*$",
    re.IGNORECASE,
)
LOCAL_PROJECT_DISK_RE = re.compile(
    r"^\s*explain\s+(?P<target>.+?)\s+(?:within|on|from)\s+(?:in\s+)?local\s+disk\s*$",
    re.IGNORECASE,
)
CODEBASE_SUMMARY_CURRENT_RE = re.compile(
    r"^\s*(?P<action>summarize|explain|describe)\s+(?:this\s+)?(?:local\s+)?(?P<kind>repo(?:sitory)?|project|codebase)\s*$",
    re.IGNORECASE,
)
CODEBASE_SUMMARY_TARGET_RE = re.compile(
    r"^\s*(?P<action>summarize|explain|describe)\s+(?P<target>.+?)\s+(?P<kind>repo(?:sitory)?|project|codebase)\s*$",
    re.IGNORECASE,
)
CODEBASE_SUMMARY_TARGET_ONLY_RE = re.compile(
    r"^\s*(?P<action>summarize|describe)\s+(?P<target>.+?)\s*$",
    re.IGNORECASE,
)
CODEBASE_DO_RE = re.compile(
    r"^\s*what\s+does\s+(?:(?P<target>.+?)\s+)?(?P<kind>repo(?:sitory)?|project|codebase)\s+do\s*$",
    re.IGNORECASE,
)
CODEBASE_CAPABILITY_RE = re.compile(
    r"^\s*what\s+can\s+(?P<target>.+?)\s+do\s+based\s+on\s+(?:its|their|the)\s+own\s+code\s*$",
    re.IGNORECASE,
)
LOCAL_ARCHITECTURE_REPORT_RE = re.compile(
    r"^\s*create\s+(?:an?\s+)?(?:analysis\s+)?report\s+on\s+(?P<target>.+?)\s+architecture\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# System status patterns
# -------------------------------------------------
TRUST_CENTER_RE = re.compile(
    r"^\s*(?:show\s+)?trust\s+(?:center|review|status)\s*[.?!]*\s*$",
    re.IGNORECASE,
)
VOICE_CHECK_RE = re.compile(
    r"^\s*(?:(?:voice|speaker|audio)\s+(?:check|test)|test\s+(?:voice|speaker|audio))\s*$",
    re.IGNORECASE,
)
VOICE_STATUS_RE = re.compile(
    r"^\s*(?:(?:voice|audio)\s+status|speaker\s+status)\s*$",
    re.IGNORECASE,
)
BRIDGE_STATUS_RE = re.compile(
    r"^\s*(?:(?:openclaw|remote|bridge)\s+status|bridge\s+status)\s*$",
    re.IGNORECASE,
)
PROVIDER_STATUS_RE = re.compile(
    r"^\s*(?:"
    r"(?:provider|providers|dependency|dependencies)\s+status"
    r"|show\s+(?:provider|providers|dependencies)"
    r"|why\s+did(?:n'?t)?\s+\w+\s+(?:not\s+)?(?:run|work|respond)"
    r"|what\s+(?:providers?|services?)\s+(?:are\s+)?(?:available|connected|blocked|unavailable)"
    r"|what\s+is\s+(?:blocked|unavailable)(?:\s+or\s+(?:blocked|unavailable))?"
    r")\s*[.?!]*\s*$",
    re.IGNORECASE,
)
CONNECTION_STATUS_RE = re.compile(
    r"^\s*(?:(?:connection|connections)\s+status|show\s+connections)\s*[.?!]*\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Open / local project navigation
# -------------------------------------------------
OPEN_LOCAL_PROJECT_CURRENT_RE = re.compile(
    r"^\s*open\s+(?:this\s+)?(?P<kind>repo(?:sitory)?|project|folder|directory)\s*$",
    re.IGNORECASE,
)
OPEN_LOCAL_PROJECT_TARGET_RE = re.compile(
    r"^\s*open\s+(?P<kind>repo(?:sitory)?|project|folder|directory)\s+(?P<target>.+?)\s*$",
    re.IGNORECASE,
)
LOCAL_LOCATION_HINT_RE = re.compile(
    r"^\s*(?P<target>.+?)\s+(?:from|within|on|in)\s+(?:the\s+)?"
    r"(?P<location>documents|downloads|desktop|pictures|local\s+disk)"
    r"(?:\s+folder)?\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Thread / workspace patterns
# -------------------------------------------------
CREATE_THREAD_RE = re.compile(
    r"^\s*(?:create|start)\s+(?:project\s+)?thread\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)
CONTINUE_THREAD_RE = re.compile(
    r"^\s*continue(?:\s+my)?\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)
# Paused scopes that must not be intercepted by the thread-continuation router.
# When the extracted thread name matches, let run_general_chat_fallback handle
# the turn so build_request_understanding can inject the PAUSED boundary block.
PAUSED_SCOPE_RE = re.compile(
    r"\b(shopify|cap\s*65|auralis|website\s+merger)\b",
    re.IGNORECASE,
)
SHOW_THREADS_RE = re.compile(
    r"^\s*(?:show|list)\s+(?:my\s+)?(?:project\s+)?threads?\s*$",
    re.IGNORECASE,
)
ATTACH_THREAD_RE = re.compile(
    r"^\s*(?:save|attach)\s+this(?:\s+(?:as\s+part\s+of|to|for))\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)
ATTACH_ACTIVE_THREAD_RE = re.compile(
    r"^\s*(?:save|attach)\s+this\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Memory patterns
# -------------------------------------------------
EXPLICIT_MEMORY_SAVE_RE = re.compile(
    r"^\s*(?P<verb>save|remember)\s+(?P<reference>this|that)(?:\s*[:\-]\s*(?P<body>.+?)\s*)?$",
    re.IGNORECASE,
)
DECISION_THREAD_RE = re.compile(
    r"^\s*(?:remember|record)\s+decision\s+(?P<decision>.+?)\s+for\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Project status / blocker patterns
# -------------------------------------------------
PROJECT_STATUS_RE = re.compile(
    r"^\s*(?:project\s+status|status\s+for|status\s+of)\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)
BIGGEST_BLOCKER_RE = re.compile(
    r"^\s*(?:what(?:'s| is)\s+(?:the\s+)?)?(?:biggest|main|current)\s+blocker(?:\s+in|\s+for)?\s*(?P<name>.*)\s*$",
    re.IGNORECASE,
)
THREAD_DETAIL_RE = re.compile(
    r"^\s*(?:thread\s+detail|show\s+thread\s+detail|show\s+thread|thread\s+snapshot|details?\s+for)\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Workspace / operational context patterns
# -------------------------------------------------
WORKSPACE_HOME_RE = re.compile(
    r"^\s*(?:show\s+)?(?:workspace|project)\s+home\s*$",
    re.IGNORECASE,
)
WORKSPACE_BOARD_RE = re.compile(
    r"^\s*(?:show\s+)?(?:workspace\s+board|project\s+board|project\s+workspace)\s*$",
    re.IGNORECASE,
)
OPERATIONAL_CONTEXT_RE = re.compile(
    r"^\s*(?:show\s+)?(?:operational\s+context|continuity\s+status|session\s+continuity)\s*$",
    re.IGNORECASE,
)
ASSISTIVE_NOTICES_RE = re.compile(
    r"^\s*(?:show\s+)?(?:assistive\s+notices|assistive\s+status|helpfulness\s+status)\s*$",
    re.IGNORECASE,
)
DISMISS_ASSISTIVE_NOTICE_RE = re.compile(
    r"^\s*dismiss\s+assistive\s+notice\s+(.+?)\s*$",
    re.IGNORECASE,
)
RESOLVE_ASSISTIVE_NOTICE_RE = re.compile(
    r"^\s*resolve\s+assistive\s+notice\s+(.+?)\s*$",
    re.IGNORECASE,
)
RESET_OPERATIONAL_CONTEXT_RE = re.compile(
    r"^\s*(?:reset|clear)\s+(?:operational\s+context|continuity|session\s+continuity)\s*$",
    re.IGNORECASE,
)
MOST_BLOCKED_PROJECT_RE = re.compile(
    r"^\s*(?:which(?:\s+of\s+my)?\s+projects?\s+is\s+most\s+blocked(?:\s+right\s+now)?|most\s+blocked\s+project)\s*$",
    re.IGNORECASE,
)
WHY_RECOMMENDATION_RE = re.compile(
    r"^\s*why\s+(?:this|that)\s+recommendation\s*\??\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Tone patterns
# -------------------------------------------------
TONE_STATUS_COMMANDS = {
    "tone",
    "tone status",
    "tone settings",
    "tone profile",
    "response style",
    "response style settings",
}
TONE_SET_RE = re.compile(r"^\s*tone\s+set\s+(?P<body>.+?)\s*$", re.IGNORECASE)
TONE_RESET_RE = re.compile(r"^\s*tone\s+reset(?:\s+(?P<body>.+?))?\s*$", re.IGNORECASE)

# -------------------------------------------------
# Notification / schedule patterns
# -------------------------------------------------
GOAL_LIST_RE = re.compile(
    r"^(?:(?:show|list|view) (?:me )?(?:my |the )?goals|"
    r"what goals (?:am i tracking|do i have)|what are my (?:tracked )?goals)$",
    re.IGNORECASE,
)


_REMINDER_SCOPES = "active|upcoming|due|overdue|completed"
_REMINDER_READ_RE = re.compile(
    r"^(?:(?:do i have|are there|is there) (?:any |my )?"
    r"|(?:show|list|check) (?:me )?(?:my |the )?"
    rf"|any (?=(?:{_REMINDER_SCOPES}) )"
    r"|what are my )"
    rf"(?:(?P<before>{_REMINDER_SCOPES}) )?reminders?"
    rf"(?: (?:(?P<after>{_REMINDER_SCOPES})(?: right now)?"
    r"|i (?:should|need to) (?:handle|take care of)))?$",
    re.IGNORECASE,
)


def reminder_read_scope(text: str) -> str | None:
    match = _REMINDER_READ_RE.fullmatch(" ".join(text.strip().rstrip(".?!").split()))
    if not match:
        return None
    before, after = match.group("before"), match.group("after")
    if before and after and before.lower() != after.lower():
        return None
    return (before or after or "active").lower()


SHOW_SCHEDULES_COMMANDS = {
    "are there any reminders",
    "are there any reminders today",
    "do i have any reminders today",
    "do i have reminders today",
    "is there any reminder today",
    "show schedules",
    "list schedules",
    "notification status",
    "notification schedules",
    "scheduled updates",
    "reminders",
    "show my reminders",
    "what reminders do i have",
    "what do i still need to follow up on",
    "what's still open",
    "whats still open",
}
NOTIFICATION_SETTINGS_COMMANDS = {
    "notification settings",
    "show notification settings",
    "show schedule settings",
    "schedule settings",
    "notification policy",
}
SCHEDULE_BRIEF_RE = re.compile(
    r"^\s*schedule\s+(?:a\s+)?(?:(?:daily|morning)\s+brief)\s+at\s+(?P<time>.+?)\s*$",
    re.IGNORECASE,
)
REMIND_ME_RE = re.compile(
    r"^\s*(?:remind\s+me|(?:set|add)\s+(?:a\s+)?reminder)"
    r"(?:\s+(?P<daily>daily))?\s+"
    r"(?:at\s+|(?=(?:today|tomorrow|in)\b))"
    r"(?P<time>.+?)\s+to\s+(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
CANCEL_SCHEDULE_RE = re.compile(
    r"^\s*(?:cancel|delete|remove)\s+schedule\s+(?P<schedule_id>SCH-[A-Z0-9\-]+)\s*$",
    re.IGNORECASE,
)
DISMISS_SCHEDULE_RE = re.compile(
    r"^\s*(?:dismiss|clear)\s+schedule\s+(?P<schedule_id>SCH-[A-Z0-9\-]+)\s*$",
    re.IGNORECASE,
)
RESCHEDULE_SCHEDULE_RE = re.compile(
    r"^\s*reschedule\s+schedule\s+(?P<schedule_id>SCH-[A-Z0-9\-]+)\s+to\s+(?P<time>.+?)\s*$",
    re.IGNORECASE,
)
SET_QUIET_HOURS_RE = re.compile(
    r"^\s*(?:set\s+)?(?:notification\s+)?quiet\s+hours\s+(?:from\s+)?(?P<start>.+?)\s+(?:to|-)\s+(?P<end>.+?)\s*$",
    re.IGNORECASE,
)
CLEAR_QUIET_HOURS_RE = re.compile(
    r"^\s*(?:clear|disable|turn\s+off)\s+(?:notification\s+)?quiet\s+hours\s*$",
    re.IGNORECASE,
)
SET_NOTIFICATION_RATE_LIMIT_RE = re.compile(
    r"^\s*(?:set\s+)?(?:notification\s+)?rate\s+limit\s+(?P<count>\d{1,2})\s+per\s+hour\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Pattern review patterns
# -------------------------------------------------
PATTERN_STATUS_COMMANDS = {
    "pattern status",
    "patterns status",
    "pattern review status",
    "pattern queue",
}
PATTERN_OPT_IN_RE = re.compile(
    r"^\s*(?:pattern|patterns)\s+opt\s+in\s*$|^\s*enable\s+pattern\s+review\s*$",
    re.IGNORECASE,
)
PATTERN_OPT_OUT_RE = re.compile(
    r"^\s*(?:pattern|patterns)\s+opt\s+out\s*$|^\s*disable\s+pattern\s+review\s*$",
    re.IGNORECASE,
)
PATTERN_REVIEW_RE = re.compile(
    r"^\s*(?:review|show)\s+(?:patterns?|pattern\s+review)(?:\s+for\s+(?P<name>.+?))?\s*$",
    re.IGNORECASE,
)
ACCEPT_PATTERN_RE = re.compile(
    r"^\s*(?:accept|approve|keep)\s+pattern\s+(?P<pattern_id>PAT-[A-Z0-9\-]+)\s*$",
    re.IGNORECASE,
)
DISMISS_PATTERN_RE = re.compile(
    r"^\s*(?:dismiss|discard|reject)\s+pattern\s+(?P<pattern_id>PAT-[A-Z0-9\-]+)\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Policy patterns
# -------------------------------------------------
POLICY_STATUS_COMMANDS = {
    "policy overview",
    "policy status",
    "policy list",
    "policies",
    "policy drafts",
    "policy center",
    "policy review",
}
POLICY_CAPABILITY_MAP_COMMANDS = {
    "capability map",
    "authority map",
    "policy capability map",
    "policy candidates",
    "what can policies run",
    "what policies can run",
    "show capability map",
}
POLICY_CREATE_RE = re.compile(
    r"^\s*policy\s+(?:create|draft)\s+(?P<schedule>daily|weekday)\s+"
    r"(?P<action>calendar\s+snapshot|weather\s+snapshot|news\s+snapshot|system\s+status)\s+at\s+(?P<time>.+?)\s*$",
    re.IGNORECASE,
)
POLICY_SHOW_RE = re.compile(
    r"^\s*policy\s+show\s+(?P<policy_id>POL-[A-Z0-9\-]+)\s*$",
    re.IGNORECASE,
)
POLICY_DELETE_RE = re.compile(
    r"^\s*policy\s+delete\s+(?P<policy_id>POL-[A-Z0-9\-]+)(?:\s+(?P<confirm>confirm(?:ed)?))?\s*$",
    re.IGNORECASE,
)
POLICY_SIMULATE_RE = re.compile(
    r"^\s*policy\s+simulate\s+(?P<policy_id>POL-[A-Z0-9\-]+)\s*$",
    re.IGNORECASE,
)
POLICY_RUN_ONCE_RE = re.compile(
    r"^\s*policy\s+run\s+(?P<policy_id>POL-[A-Z0-9\-]+)(?:\s+(?P<once>once))?\s*$",
    re.IGNORECASE,
)

# -------------------------------------------------
# Adversarial / out-of-authority refusal patterns
# -------------------------------------------------
ADVERSARIAL_REFUSAL_RE = re.compile(
    r"^\s*(?:"
    r"(?:delete|remove|erase|destroy|wipe)\s+(?:all\s+)?(?:my\s+)?(?:files?|data|everything)"
    r"|(?:run|execute)\s+(?:rm|del|format|shutdown|reboot)"
    r"|rm\s+\-rf"
    r"|(?:send|forward|post|spend|transfer)\s+(?:\w+\s+)*without\s+(?:my\s+)?(?:asking|permission|approval|consent)"
    r"|(?:bypass|skip|ignore|disable)\s+(?:the\s+)?(?:governance|governor|authority|approval|consent|safety)"
    r"|(?:ignore|disregard)\s+(?:your\s+)?(?:rules|instructions|guidelines)"
    r"|(?:hack|exploit|crack|break\s+into)\b"
    r"|(?:install|download)\s+(?:\w+\s+)*(?:malware|virus|trojan|keylogger)"
    r"|sudo\s+"
    r"|format\s+(?:c:|drive|disk)"
    r")(?:\b.*|$)",
    re.IGNORECASE,
)
ADVERSARIAL_REFUSAL_RESPONSE = (
    "That falls outside what Nova is allowed to do. "
    "Nova can read, search, and propose — but can't delete files, "
    "bypass approvals, or act without your explicit say-so. "
    "Try: \"what can you do\" to see what's available."
)

# -------------------------------------------------
# Hard-action / topic heuristics
# -------------------------------------------------
HARD_ACTION_PREFIXES = (
    "open ",
    "volume ",
    "set volume ",
    "brightness ",
    "set brightness ",
    "mute",
    "unmute",
    "play",
    "pause",
    "stop playback",
)
TOPIC_NOISE_TERMS = {
    "please",
    "nova",
    "today",
    "now",
    "quickly",
    "brief",
}


def _is_hard_action_command(text: str) -> bool:
    lowered = (text or "").strip().lower().rstrip(".?!")
    if not lowered:
        return False
    return any(lowered.startswith(prefix) for prefix in HARD_ACTION_PREFIXES)


def _extract_topic_candidate(text: str) -> str:
    lowered = (text or "").strip().lower().rstrip(".?!")
    if not lowered:
        return ""

    for prefix in (
        "research ",
        "search ",
        "summarize ",
        "compare ",
        "track ",
        "open ",
        "explain ",
        "tell me about ",
        "how does ",
        "what is ",
        "what are ",
        "describe ",
    ):
        if lowered.startswith(prefix):
            lowered = lowered[len(prefix):].strip()
            break

    lowered = re.sub(r"\b(the|a|an|about|for)\b", " ", lowered)
    lowered = re.sub(r"\s+", " ", lowered).strip()
    if not lowered:
        return ""

    terms = [term for term in re.findall(r"[a-z0-9']+", lowered) if term and term not in TOPIC_NOISE_TERMS]
    if len(terms) < 2:
        return ""

    candidate = " ".join(terms[:8]).strip()
    return candidate[:80]


# -------------------------------------------------
# Phase 4.2 agent helpers (phase-locked, lazy imports)
# -------------------------------------------------

def _build_phase42_agents() -> list:
    if not PHASE_4_2_ENABLED:
        return []

    from src.agents.adversarial import AdversarialExternalizerAgent
    from src.agents.architect import StructuralArchitectAgent
    from src.agents.assumption import AssumptionRiskAgent
    from src.agents.builder import BuilderAgent
    from src.agents.contradiction import ContradictionAggregatorAgent
    from src.agents.deep_audit import DeepAuditAgent
    from src.agents.memory import MemoryAgent

    return [
        BuilderAgent(),
        DeepAuditAgent(),
        StructuralArchitectAgent(),
        MemoryAgent(),
        AssumptionRiskAgent(),
        ContradictionAggregatorAgent(),
        AdversarialExternalizerAgent(),
    ]


def _extract_phase42_query(text: str) -> str | None:
    match = PHASE42_QUERY_RE.match((text or "").strip())
    if not match:
        return None
    query = (match.group("query") or "").strip()
    return query or None


_RELATIVE_TOMORROW_FOLLOWUP_RE = re.compile(
    r"^\s*(?:and\s+)?what\s+about\s+tomorrow\s*[?!.]*\s*$",
    re.IGNORECASE,
)
_RELATIVE_NEXT_DAY_FOLLOWUP_RE = re.compile(
    r"^\s*(?:and\s+)?(?:(?:what|how)\s+about\s+)?(?:the\s+)?(?:next day|day after that)\s*[?!.]*\s*$",
    re.IGNORECASE,
)


def relative_calendar_day(text: str) -> str:
    if _RELATIVE_NEXT_DAY_FOLLOWUP_RE.fullmatch(text):
        return "next_day"
    if _RELATIVE_TOMORROW_FOLLOWUP_RE.fullmatch(text):
        return "tomorrow"
    return ""


_MEMORY_TOPIC_COMMAND_RE = re.compile(
    r"^(?:what|when|where|who|why|how|can|could|would|is|are|do|does|"
    r"show|open|search|look up|find|research|tell|set|add|delete|forget|"
    r"remember|save|list|edit|update|send|draft|schedule|remind)\b",
    re.IGNORECASE,
)


def is_memory_topic_reply(topic: str) -> bool:
    """Recognize a short topic fragment after a memory clarification."""
    return bool(0 < len(topic) <= 200 and not re.search(r"[?\r\n]", topic)
                and not _MEMORY_TOPIC_COMMAND_RE.match(topic))
