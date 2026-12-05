"""Bounded, non-authoritative observations of conversational reads."""

import re
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from time import perf_counter_ns
from typing import Callable

from src.conversation.local_conversation_summary import LOCAL_CONVERSATION_SUMMARY_RE
from src.governor.governor_mediator import MEMORY_RECALL_FRIENDLY_RE, GovernorMediator
from src.websocket.intent_patterns import reminder_read_scope


class Intent(str, Enum):
    DEFER = "defer"
    CALENDAR = "calendar"
    FIRST_EVENT = "first_calendar_event"
    REMINDERS = "reminders"
    MEMORY = "memory"
    RECAP = "recap"
    CLARIFY = "clarify"
    RESEARCH = "research"
    MUTATION = "mutation"


class Clarification(str, Enum):
    REFERENCE = "reference"
    TOPIC = "topic"


@dataclass(frozen=True, slots=True)
class ForegroundEvidence:
    intent: Intent
    turn_id: str


@dataclass(frozen=True, slots=True)
class Decision:
    intent: Intent
    reference: ForegroundEvidence | None = None
    clarification: Clarification | None = None


@dataclass(frozen=True, slots=True)
class Observation:
    turn_id: str
    proposed: Decision
    actual: Intent
    presented: ForegroundEvidence | None
    interpretation_ns: int
    completion_ns: int


def interpret(raw: str, foreground: ForegroundEvidence | None) -> Decision:
    text = " ".join(raw.casefold().replace("’", "'").split()).rstrip("?!.,")
    if re.match(r"^(?:(?:please|can you|could you) )?(?:delete|forget|remove|change|edit|"
                r"update|create|add|set|save|cancel|reschedule|send|remind me|remember that)\b", text):
        return Decision(Intent.MUTATION)
    if GovernorMediator.is_explicit_memory_topic_recall(text):
        if re.search(r"\b(?:that|it|this)(?: topic)?$", text):
            if foreground and foreground.intent == Intent.MEMORY:
                return Decision(Intent.MEMORY, foreground)
            return Decision(Intent.CLARIFY, clarification=Clarification.TOPIC)
        return Decision(Intent.MEMORY)
    if MEMORY_RECALL_FRIENDLY_RE.match(text) or re.match(r"^memory (?:overview|list|recent|search|show)\b", text):
        return Decision(Intent.MEMORY)
    if re.search(r"\b(?:public|online|on the web|search the web|research)\b", text):
        return Decision(Intent.RESEARCH)
    if LOCAL_CONVERSATION_SUMMARY_RE.match(text) or (
        re.search(r"\b(?:recap|summari[sz]e|sum up|summary|rundown)\b", text)
        and re.search(r"\b(?:our|this) (?:discussion|conversation|chat)\b", text)
    ):
        return Decision(Intent.RECAP)
    if reminder_read_scope(text):
        return Decision(Intent.REMINDERS)
    if re.match(r"^(?:what|when|which|tell me about)\b.*\b(?:first|earliest)\b", text):
        if foreground and foreground.intent == Intent.CALENDAR:
            return Decision(Intent.FIRST_EVENT, foreground)
        return Decision(Intent.CLARIFY, clarification=Clarification.REFERENCE)
    if text == "calendar" or (
        re.search(r"\b(?:my|i|me)\b", text)
        and re.search(r"\b(?:calendar|agenda|schedule|appointments?|events?|plans?|on my plate|going on)\b", text)
        and re.search(r"\b(?:today|tomorrow|this week|coming up)\b", text)
    ):
        return Decision(Intent.CALENDAR)
    if foreground is None and re.match(r"^what(?:'s| is) happening with (?:that|this|it)\b", text):
        return Decision(Intent.CLARIFY, clarification=Clarification.REFERENCE)
    return Decision(Intent.DEFER)


def correlation_id(turn_id: str) -> str:
    """Keep dashboard IDs correlatable without retaining arbitrary client strings."""
    if re.fullmatch(r"ui-turn-[0-9]{1,16}-[0-9]{1,12}|ws-turn-[0-9a-f]{32}", turn_id):
        return turn_id
    return sha256(turn_id.encode("utf-8", errors="surrogatepass")).hexdigest()


class ShadowSession:
    """Observe completed foreground turns without storing their text."""

    def __init__(self, sink: Callable[[Observation], None]):
        self.sink = sink
        self.foreground: ForegroundEvidence | None = None
        self.turn_id: str | None = None

    def start(self, raw: str, turn_id: str) -> None:
        self.turn_id = None
        try:
            self.started = perf_counter_ns()
            self.proposed = interpret(raw, self.foreground)
            self.interpretation_ns = perf_counter_ns() - self.started
            self.actual = Intent.DEFER
            self.presented: ForegroundEvidence | None = None
            self.turn_id = correlation_id(turn_id)
        except Exception:
            self.foreground = None

    def mark(self, intent: Intent, *, presented: bool = False, retain: bool = False) -> None:
        if self.turn_id is not None:
            self.actual = intent
            self.presented = self.foreground if retain else (
                ForegroundEvidence(intent, self.turn_id) if presented else None
            )

    def complete(self, turn_id: str | None = None) -> None:
        if self.turn_id is None or (turn_id is not None and self.turn_id != correlation_id(turn_id)):
            return
        observation = Observation(
            self.turn_id, self.proposed, self.actual, self.presented, self.interpretation_ns,
            perf_counter_ns() - self.started,
        )
        self.turn_id = None
        self.foreground = self.presented
        try:
            self.sink(observation)
        except Exception:
            pass
