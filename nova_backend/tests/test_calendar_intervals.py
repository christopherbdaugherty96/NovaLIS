"""Regression coverage for deterministic calendar calculations and incomplete feeds."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfoNotFoundError

import pytest
from src.conversation.calendar_interval_followup import (
    answer_calendar_interval,
    calendar_interval_question,
)
from src.skills.calendar_ics import local_boundary, read_calendar_intervals
from src.tasks.local_time import resolve_local_wall_time

DAY = date(2026, 12, 7)


def snapshot(*events):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0"]
    for title, start, end in events:
        lines.extend(("BEGIN:VEVENT", f"SUMMARY:{title}", f"DTSTART:{start}"))
        if end:
            lines.append(f"DTEND:{end}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    rows, issues = read_calendar_intervals(lines, DAY, DAY)
    return {
        "connected": True,
        "status": "ok",
        "events": rows,
        "coverage": {
            "complete": not issues,
            "start": local_boundary(DAY).isoformat(),
            "end": local_boundary(date(2026, 12, 8)).isoformat(),
            "issues": issues,
        },
    }


def answer(prompt, calendar):
    decision = calendar_interval_question(prompt, calendar)
    assert decision is not None
    return answer_calendar_interval(
        decision, calendar, now=resolve_local_wall_time(DAY, time(10)),
    )


def test_between_events_and_contextual_after():
    calendar = snapshot(
        ("Dentist appointment", "20261207T100000", "20261207T110000"),
        ("Work shift", "20261207T160000", "20261207T220000"),
    )
    assert "5 hours open: 11:00 AM–4:00 PM" in answer(
        "How much free time do I have between those?", calendar,
    )
    assert "Dentist appointment starts at 10:00 AM" in answer("When is my dentist appointment?", calendar)
    assert "5 hours open: 11:00 AM–4:00 PM" in answer("Am I free after that?", calendar)


def test_before_work_and_continuous_gaps():
    calendar = snapshot(
        ("Lunch appointment", "20261207T120000", "20261207T130000"),
        ("Work shift", "20261207T160000", "20261207T220000"),
    )
    result = answer("How much time do I have before work?", calendar)
    assert "6 hours until Work shift" in result
    assert "5 hours open: 10:00 AM–12:00 PM, 1:00 PM–4:00 PM" in result
    calendar = snapshot(
        ("Appointment", "20261207T090000", "20261207T100000"),
        ("Meeting", "20261207T120000", "20261207T130000"),
        ("Work shift", "20261207T160000", "20261207T220000"),
    )
    assert "What hours" in answer("Do I have a two-hour gap tomorrow?", calendar)
    result = answer("Between 8 AM and 10 PM", calendar)
    assert "10:00 AM–12:00 PM (2 hours), 1:00 PM–4:00 PM (3 hours)" in result
    assert calendar_interval_question("Between 8 AM and 10 PM", calendar) is None


def test_overlapping_overnight_and_touching_events():
    calendar = snapshot(
        ("Previous night", "20261206T220000", "20261207T010000"),
        ("Work shift", "20261207T000000", "20261207T030000"),
        ("Adjacent", "20261207T030000", "20261207T050000"),
    )
    result = answer("Which of those overlaps with my shift?", calendar)
    assert "Previous night" in result
    assert "Adjacent" not in result


def test_incomplete_is_distinct_from_empty_and_unavailable():
    prompt = "Do I have a two-hour gap tomorrow between 8 AM and 10 PM?"
    assert "8:00 AM–10:00 PM (14 hours)" in answer(prompt, snapshot())
    assert "coverage is incomplete" in answer(
        prompt, snapshot(("Unknown duration", "20261207T100000", None)),
    )
    assert "calendar is unavailable" in answer(prompt, {"connected": False})


def test_ics_nominal_duration_all_day_and_nested_alarm():
    rows, issues = read_calendar_intervals([
        "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261207",
        "SUMMARY:All day", "BEGIN:VALARM", "DURATION:PT5M", "END:VALARM",
        "END:VEVENT", "BEGIN:VEVENT", "DTSTART:20261207T040000Z",
        "DURATION:P1D", "END:VEVENT", "END:VCALENDAR",
    ], DAY, DAY)
    assert issues == []
    all_day = next(row for row in rows if row["all_day"])
    assert datetime.fromisoformat(all_day["end"]) == local_boundary(date(2026, 12, 8))
    timed = next(row for row in rows if not row["all_day"])
    assert datetime.fromisoformat(timed["end"]) == datetime(2026, 12, 8, 4, tzinfo=timezone.utc)


@pytest.mark.parametrize("zone", ["Unknown/Test_Zone", "America/New_York"])
def test_unsupported_or_embedded_zone_makes_coverage_incomplete(zone):
    rows, issues = read_calendar_intervals([
        "BEGIN:VCALENDAR", "BEGIN:VTIMEZONE", f"TZID:{zone}", "END:VTIMEZONE",
        "BEGIN:VEVENT", f"DTSTART;TZID={zone}:20261207T100000", "DURATION:PT1H",
        "END:VEVENT", "END:VCALENDAR",
    ], DAY, DAY)
    assert rows == []
    assert issues == ["unsupported timezone definition"]

def test_eastern_dst_elapsed_time():
    from src.skills.calendar_ics import _event_zone

    try:
        _event_zone("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("Eastern timezone rules unavailable on this host")
    day = date(2027, 3, 14)
    rows, issues = read_calendar_intervals([
        "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART;TZID=America/New_York:20270314T013059",
        "DTEND;TZID=America/New_York:20270314T033059", "SUMMARY:DST transition",
        "END:VEVENT", "END:VCALENDAR",
    ], day, day)
    assert issues == []
    assert rows[0]["start"] == "2027-03-14T06:30:59+00:00"
    assert rows[0]["end"] == "2027-03-14T07:30:59+00:00"


def test_unsupported_recurrence_marks_coverage_incomplete():
    rows, issues = read_calendar_intervals([
        "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART:20261207T100000",
        "DURATION:PT1H", "RRULE:FREQ=DAILY", "END:VEVENT", "END:VCALENDAR",
    ], DAY, DAY)
    assert len(rows) == 1
    assert issues == ["unresolved recurring events"]

def test_partial_calendar_does_not_claim_order_or_complete_schedule():
    from src.brief.awareness_brief import build_calendar_section
    from src.brief.daily_brief import _build_calendar
    from src.conversation.brief_followup_grounding import (
        answer_first_foreground_calendar_event,
        answer_grounded_brief_followup,
        schedule_commitment_guard,
        store_brief_widget,
    )
    from src.conversation.morning_brief_handler import calendar_result_to_brief_data

    widget = snapshot(("Known appointment", "20261207T100000", "20261207T110000"))
    widget["coverage"]["complete"] = False
    widget["source_label"] = "fixture.ics"
    state = {}
    store_brief_widget(state, "calendar", widget, set_focus=True)

    assert "incomplete" in answer_first_foreground_calendar_event("When is the first appointment?", widget)
    for prompt in ("Tell me more about the first event.", "What do I have after that?"):
        assert "incomplete" in answer_grounded_brief_followup(prompt, state, domain="calendar")
    fallback = schedule_commitment_guard("What appointments are on my schedule?", state)
    assert "incomplete" in fallback and "Known appointment" in fallback
    brief_data = calendar_result_to_brief_data(state)
    assert "Calendar coverage is incomplete." in build_calendar_section(brief_data).items
    assert "Calendar coverage is incomplete." in _build_calendar(brief_data).items


def test_calendar_followup_renders_normalized_instant_in_local_time():
    from src.conversation.brief_followup_grounding import answer_first_foreground_calendar_event

    widget = snapshot(("Known appointment", "20261207T100000", "20261207T110000"))
    answer_text = answer_first_foreground_calendar_event("When is the first appointment?", widget)
    assert "10:00 AM" in answer_text
    assert "+00:00" not in answer_text

def test_eastern_repeated_wall_time_uses_first_occurrence():
    from src.skills.calendar_ics import _event_zone

    try:
        _event_zone("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("Eastern timezone rules unavailable on this host")
    day = date(2027, 11, 7)
    rows, issues = read_calendar_intervals([
        "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART;TZID=America/New_York:20271107T013000",
        "DTEND;TZID=America/New_York:20271107T023000", "END:VEVENT", "END:VCALENDAR",
    ], day, day)
    assert issues == []
    assert rows[0]["start"] == "2027-11-07T05:30:00+00:00"
    assert rows[0]["end"] == "2027-11-07T07:30:00+00:00"
