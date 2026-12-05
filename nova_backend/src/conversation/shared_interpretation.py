"""Bounded, non-authoritative observations of conversational reads."""

import re
from collections import deque
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from time import perf_counter_ns

from src.conversation.local_conversation_summary import LOCAL_CONVERSATION_SUMMARY_RE
from src.governor.governor_mediator import MEMORY_RECALL_FRIENDLY_RE, GovernorMediator
from src.websocket.intent_patterns import (
    is_memory_topic_reply,
    relative_calendar_day,
    reminder_read_scope,
)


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
    actual: Intent | None
    foreground_candidate: ForegroundEvidence | None
    interpretation_ns: int
    completion_attempt_ns: int


def interpret(
    raw: str, foreground: ForegroundEvidence | None, pending_memory: ForegroundEvidence | None = None,
) -> Decision:
    text = " ".join(raw.casefold().replace("’", "'").split()).rstrip("?!.,")
    if re.match(r"^(?:(?:please|can you|could you) )?(?:delete|forget|remove|change|edit|"
                r"update|create|add|set|save|cancel|reschedule|send|remind me|remember that)\b", text):
        return Decision(Intent.MUTATION)
    if relative_calendar_day(raw):
        if foreground and foreground.intent == Intent.CALENDAR:
            return Decision(Intent.CALENDAR, foreground)
        if foreground is None:
            return Decision(Intent.CLARIFY, clarification=Clarification.REFERENCE)
        return Decision(Intent.DEFER)
    topic = raw.rstrip(".!?").strip()
    if pending_memory and topic.casefold() not in {"never mind", "nevermind", "no thanks", "stop"}:
        if is_memory_topic_reply(topic):
            return Decision(Intent.MEMORY, pending_memory)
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


class ObservationBuffer:
    """Local FIFO with fixed retention and no observer callback on the request path."""

    def __init__(self) -> None:
        self._rows: deque[Observation] = deque(maxlen=128)

    def append(self, observation: Observation) -> None:
        self._rows.append(observation)

    def snapshot(self) -> tuple[Observation, ...]:
        return tuple(self._rows)

    def clear(self) -> None:
        self._rows.clear()


class ShadowSession:
    """Observe server completion attempts. They do not attest to client delivery."""

    def __init__(self, buffer: ObservationBuffer):
        self.buffer = buffer
        self.foreground: ForegroundEvidence | None = None
        self.pending_memory: ForegroundEvidence | None = None
        self.turn_id: str | None = None

    def skip(self) -> None:
        self.turn_id = None

    def abandon(self, turn_id: str) -> None:
        key = correlation_id(turn_id)
        if self.turn_id == key:
            self.skip()
        if self.foreground and self.foreground.turn_id == key:
            self.foreground = None
        self.pending_memory = None

    def start(self, raw: str, turn_id: str) -> None:
        self.skip()
        pending_memory = self.pending_memory
        self.pending_memory = None
        try:
            self.started = perf_counter_ns()
            self.proposed = interpret(raw, self.foreground, pending_memory)
            self.interpretation_ns = perf_counter_ns() - self.started
            self.actual: Intent | None = None
            self.foreground_candidate: ForegroundEvidence | None = None
            self.memory_topic = False
            self.turn_id = correlation_id(turn_id)
        except Exception:
            self.foreground = None

    def mark(
        self, intent: Intent, *, emitted: bool = False, retain: bool = False, memory_topic: bool = False,
    ) -> None:
        if self.turn_id is not None:
            self.actual = intent
            self.foreground_candidate = self.foreground if retain else (
                ForegroundEvidence(intent, self.turn_id) if emitted else None
            )
            self.memory_topic = memory_topic

    def completion_attempt(self, turn_id: str) -> None:
        if self.turn_id is None or self.turn_id != correlation_id(turn_id):
            return
        observation = Observation(
            self.turn_id, self.proposed, self.actual, self.foreground_candidate, self.interpretation_ns,
            perf_counter_ns() - self.started,
        )
        if self.memory_topic:
            self.pending_memory = ForegroundEvidence(Intent.CLARIFY, self.turn_id)
        self.skip()
        self.foreground = self.foreground_candidate
        try:
            self.buffer.append(observation)
        except Exception:
            pass
