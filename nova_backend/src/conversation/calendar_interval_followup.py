"""Narrow read-only calendar questions and presentation of interval results."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.skills.calendar_intervals import elapsed_seconds, free_intervals, instant, overlap
from src.tasks.local_time import as_local, resolve_local_wall_time

_BETWEEN = re.compile(r"how much free time do i have between (?:those|them)")
_AFTER = re.compile(r"am i free after (?:that|it)")
_BEFORE = re.compile(r"how much time do i have before (work|my .+? appointment)")
_EVENT = re.compile(r"when is my (.{1,80}) appointment(?: (today|tomorrow))?")
_GAP = re.compile(r"do i have a (two|2)[ -]hour gap tomorrow(?: between (.+?) and (.+))?")
_WINDOW = re.compile(r"(?:between |from )?(.+?) (?:and|to|until) (.+)")
_CONFLICT = re.compile(r"which of (?:those|them) overlaps? with my (?:work )?shift")
_UNAVAILABLE = "The calendar is unavailable, so I can't verify that time."
_INCOMPLETE = "The calendar coverage is incomplete, so I can't verify free time or conflicts for that window."


@dataclass(frozen=True, slots=True)
class IntervalQuestion:
    kind: str
    scope: str | None = None
    target: str = ""
    bounds: tuple[str, str] | None = None


def calendar_interval_question(raw: str, preceding: dict | None) -> IntervalQuestion | None:
    text = " ".join(raw.casefold().split()).rstrip("?!.")
    if _BETWEEN.fullmatch(text):
        return IntervalQuestion("between")
    if _AFTER.fullmatch(text):
        return IntervalQuestion("after")
    if match := _BEFORE.fullmatch(text):
        return IntervalQuestion("before", "today", match[1])
    if match := _EVENT.fullmatch(text):
        return IntervalQuestion("event", match[2] or "today", match[1])
    if match := _GAP.fullmatch(text):
        return IntervalQuestion("gap", "tomorrow", bounds=(match[2], match[3]) if match[2] else None)
    if preceding and preceding.get("interval_window_pending") and (match := _WINDOW.fullmatch(text)):
        if _clock(match[1]) and _clock(match[2]):
            return IntervalQuestion("gap", bounds=(match[1], match[2]))
    if _CONFLICT.fullmatch(text):
        return IntervalQuestion("conflict", target="work")
    return None


def calendar_now() -> datetime:
    return datetime.now().astimezone()


def _clock(value: str):
    value = value.replace(".", "").strip().upper()
    for template in ("%I %p", "%I:%M %p", "%I%p", "%I:%M%p", "%H:%M"):
        try:
            return datetime.strptime(value, template).time()
        except ValueError:
            continue
    return None


def _label(value: datetime) -> str:
    return as_local(value).strftime("%I:%M %p").lstrip("0")


def _length(seconds: float) -> str:
    hours, seconds = divmod(int(seconds), 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = [f"{value} {unit}{'s' if value != 1 else ''}" for value, unit in
             ((hours, "hour"), (minutes, "minute"), (seconds, "second")) if value]
    return " ".join(parts) or "0 minutes"


def _ranges(intervals) -> str:
    return ", ".join(f"{_label(start)}–{_label(end)}" for start, end in intervals)


def _select(events, target: str):
    matches = [
        index for index, row in enumerate(events)
        if (re.search(r"\b(?:work|shift)\b", row["title"], re.I) if target == "work"
            else target.removeprefix("my ").removesuffix(" appointment") in row["title"].casefold())
    ]
    return matches[0] if len(matches) == 1 else None


def answer_calendar_interval(question: IntervalQuestion, calendar: dict | None, *, now: datetime) -> str:
    if calendar is None:
        return "Which calendar result or events should I use?"
    if calendar.get("status") not in {"ok", "partial"} or calendar.get("connected") is not True:
        return _UNAVAILABLE
    kind = question.kind
    events = calendar.get("events") or []
    coverage = calendar.get("coverage") or {}
    try:
        covered = tuple(instant(datetime.fromisoformat(coverage[key])) for key in ("start", "end"))
        starts = [instant(datetime.fromisoformat(row["start"])) for row in events]
    except (KeyError, ValueError, TypeError):
        return _INCOMPLETE

    if kind == "event":
        index = _select(events, question.target)
        if index is None:
            return "Which appointment do you mean? I don't have a unique match in this calendar result."
        calendar["interval_event_index"] = index
        return f'{events[index]["title"]} starts at {_label(starts[index])} on {as_local(starts[index]):%Y-%m-%d}.'

    if kind == "gap" and question.bounds is None:
        calendar["interval_window_pending"] = True
        return "What hours should I check tomorrow? For example, between 8 AM and 10 PM."
    calendar.pop("interval_window_pending", None)
    if not coverage.get("complete"):
        return _INCOMPLETE
    try:
        intervals = [(start, instant(datetime.fromisoformat(row["end"])))
                     for start, row in zip(starts, events, strict=True)]
    except (KeyError, ValueError, TypeError):
        return _INCOMPLETE
    if any(end <= start for start, end in intervals):
        return _INCOMPLETE
    busy = [pair for row, pair in zip(events, intervals, strict=True) if row.get("busy", True)]

    if kind == "conflict":
        shift = _select(events, question.target)
        if shift is None:
            return "Which event is your shift? I don't have a unique match."
        window = intervals[shift]
        if window[0] < covered[0] or window[1] > covered[1]:
            return _INCOMPLETE
        collisions = [
            f'{row["title"]} ({_ranges([common])})'
            for index, (row, interval) in enumerate(zip(events, intervals, strict=True))
            if index != shift and row.get("busy", True) and (common := overlap(interval, window))
        ]
        return ("These events overlap your shift: " + ", ".join(collisions) + "."
                if collisions else "No events in this calendar window overlap your shift.")
    if kind == "between":
        if len(busy) != 2:
            return "Which two events should I compare? I need two identifiable calendar commitments."
        window = (busy[0][1], busy[1][0])
    elif kind == "after":
        selected = calendar.get("interval_event_index")
        if not isinstance(selected, int) or not 0 <= selected < len(intervals):
            return "Which event do you mean, or what date and time range should I check?"
        end = intervals[selected][1]
        window = (end, covered[1])
    elif kind == "before":
        index = _select(events, question.target)
        if index is None:
            return "Which appointment or work shift should I use? I don't have a unique match."
        window = (instant(now), starts[index])
    else:
        clocks = [_clock(value) for value in question.bounds or ()]
        if len(clocks) != 2 or any(value is None for value in clocks):
            return "Please give the start and end of the time window."
        day = as_local(covered[0]).date()
        try:
            window = tuple(instant(resolve_local_wall_time(day, clock)) for clock in clocks)
        except ValueError:
            return "Those hours do not form a valid local calendar window."

    if window[0] < covered[0] or window[1] > covered[1]:
        return _INCOMPLETE
    if window[1] <= window[0]:
        return {
            "before": "That appointment or shift has already started.",
            "between": "There is no gap between those calendar commitments.",
            "after": "There is no remaining time in this calendar window after that event.",
            "gap": "What time window should I check? The end must be after the start.",
        }[kind]
    free = free_intervals(busy, window)
    if kind == "gap":
        qualifying = [pair for pair in free if elapsed_seconds(*pair) >= timedelta(hours=2).total_seconds()]
        if not qualifying:
            return "There is no continuous two-hour gap in that calendar window."
        options = ", ".join(f"{_ranges([pair])} ({_length(elapsed_seconds(*pair))})" for pair in qualifying)
        return f"Your calendar shows these gaps of at least two hours: {options}."
    if kind == "after" and (not free or free[0][0] != window[0]):
        return "Your calendar does not show you free immediately after that event."
    if kind == "after":
        free = free[:1]
    elapsed = _length(sum(elapsed_seconds(*pair) for pair in free))
    head = f"You have {_length(elapsed_seconds(*window))} until {events[index]['title']}. " if kind == "before" else ""
    if not free:
        return head + "There is no open time on the calendar in that window."
    return head + f"Your calendar shows {elapsed} open: {_ranges(free)}."
