from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from src import brain_server
from src.conversation.session_router import GateResult
from src.tasks.notification_schedule_store import NotificationScheduleStore
from tests.phase45._websocket_test_helpers import _chat_messages, _ScriptedWebSocket

pytestmark = pytest.mark.slow


class _RecordingScheduleStore:
    def __init__(self) -> None:
        self.created: list[dict] = []
        self.rescheduled: list[dict] = []
        self.grants: list[dict] = []

    def create_schedule(self, **kwargs) -> dict:
        self.created.append(dict(kwargs))
        return {
            "id": "SCH-TEST-0001",
            "kind": kwargs["kind"],
            "recurrence": kwargs["recurrence"],
        }

    def summarize(self) -> dict:
        upcoming_items = [
            {
                "id": "SCH-TEST-0001",
                "kind": str(item["kind"]),
                "title": str(item["title"]),
                "body": str(item["body"]),
                "recurrence": str(item["recurrence"]),
                "next_run_at": item["next_run_at"].isoformat(),
                "active": True,
            }
            for item in self.created
        ]
        return {
            "summary": f"0 due | {len(self.created)} upcoming",
            "active_count": len(self.created),
            "due_count": 0,
            "upcoming_count": len(self.created),
            "due_items": [],
            "upcoming_items": upcoming_items,
            "policy_summary": "",
        }

    def get_schedule(self, schedule_id: str) -> dict | None:
        if schedule_id != "SCH-TEST-0001" or not self.created:
            return None
        item = self.created[-1]
        return {
            "id": schedule_id,
            "kind": str(item["kind"]),
            "body": str(item["body"]),
            "recurrence": str(item["recurrence"]),
            "next_run_at": item["next_run_at"].isoformat(),
            "active": True,
        }

    def reschedule_schedule(self, schedule_id: str, *, next_run_at: datetime) -> dict:
        if schedule_id != "SCH-TEST-0001" or not self.created:
            raise KeyError(schedule_id)
        self.created[-1]["next_run_at"] = next_run_at
        self.rescheduled.append({"schedule_id": schedule_id, "next_run_at": next_run_at})
        return self.get_schedule(schedule_id) or {}

    def grant_delivery_authority(self, schedule_id: str, **kwargs) -> dict:
        self.grants.append({"schedule_id": schedule_id, **kwargs})
        return {"grant_id": "RDG-TEST", "schedule_id": schedule_id, "state": "active"}


class _FailingScheduleStore(_RecordingScheduleStore):
    def create_schedule(self, **kwargs) -> dict:
        raise OSError("simulated persistence failure")


class _SummaryFailingScheduleStore(_RecordingScheduleStore):
    def summarize(self) -> dict:
        raise OSError("simulated summary failure after persistence")


class _TimeoutScheduleStore(_RecordingScheduleStore):
    def create_schedule(self, **kwargs) -> dict:
        raise TimeoutError("simulated persistence timeout")


class _ReadFailingScheduleStore(_RecordingScheduleStore):
    def get_schedule(self, schedule_id: str) -> dict | None:
        raise OSError("simulated reminder verification failure")


class _GrantFailingScheduleStore(_RecordingScheduleStore):
    def grant_delivery_authority(self, schedule_id: str, **_kwargs) -> dict:
        raise OSError("simulated delivery grant failure")


class _ReplacementGrantFailingScheduleStore(_RecordingScheduleStore):
    def grant_delivery_authority(self, schedule_id: str, **kwargs) -> dict:
        if self.grants:
            raise OSError("simulated replacement delivery grant failure")
        return super().grant_delivery_authority(schedule_id, **kwargs)


class _UtcNormalizingScheduleStore(_RecordingScheduleStore):
    def reschedule_schedule(self, schedule_id: str, *, next_run_at: datetime) -> dict:
        return super().reschedule_schedule(
            schedule_id,
            next_run_at=next_run_at.astimezone(timezone.utc),
        )


class _ChangedBeforeCorrectionConfirmationStore(_RecordingScheduleStore):
    def __init__(self) -> None:
        super().__init__()
        self.read_count = 0

    def get_schedule(self, schedule_id: str) -> dict | None:
        item = super().get_schedule(schedule_id)
        if item is None:
            return None
        self.read_count += 1
        if self.read_count >= 3:
            changed = dict(item)
            changed["next_run_at"] = (
                datetime.fromisoformat(str(item["next_run_at"])) + timedelta(hours=1)
            ).isoformat()
            return changed
        return item


def _run_session(
    monkeypatch,
    prompts: list[str],
    store: _RecordingScheduleStore,
    *,
    general_chat_response: str | None = None,
) -> _ScriptedWebSocket:
    monkeypatch.setattr(brain_server, "NotificationScheduleStore", lambda: store)
    monkeypatch.setattr(
        brain_server.SessionRouter,
        "evaluate_gate",
        staticmethod(lambda *args, **kwargs: GateResult(handled=False)),
    )
    monkeypatch.setattr(
        "src.memory.governed_memory_store.GovernedMemoryStore.list_items",
        lambda self, **kwargs: [],
    )
    ws = _ScriptedWebSocket(prompts)
    model_behavior = (
        {"return_value": general_chat_response}
        if general_chat_response is not None
        else {"side_effect": AssertionError("GeneralChat must not run for reminder handoff")}
    )
    with patch("src.skills.general_chat.generate_chat", **model_behavior):
        asyncio.run(brain_server.websocket_endpoint(ws))
    return ws


def test_calendar_offer_preserves_subject_then_persists_real_reminder(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "add to my calendar to complete onboarding for work at 3:00 PM",
            "yes, set a reminder",
            "remind me at two pm",
        ],
        store,
    )

    assert len(store.created) == 1
    created = store.created[0]
    assert created["kind"] == "reminder"
    assert created["body"] == "complete onboarding for work"
    assert created["recurrence"] == "once"
    assert created["next_run_at"].hour == 14

    messages = _chat_messages(ws)
    assert any("Calendar writing isn't enabled" in message for message in messages)
    assert any("No calendar event was created" in message for message in messages)
    assert any("What time should Nova save this reminder for?" in message for message in messages)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)
    assert any("Text: complete onboarding for work" in message for message in messages)
    assert any("local backend is running" in message for message in messages)
    assert any("shown as missed the next time Nova starts" in message for message in messages)


def test_reminder_body_with_negation_is_saved_as_content(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me at 5 PM", "call mom, not dad"],
        store,
    )

    assert len(store.created) == 1
    assert store.created[0]["body"] == "call mom, not dad"
    messages = _chat_messages(ws)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)
    assert not any("No Nova reminder was created" in message for message in messages)


def test_reminder_time_text_with_negation_is_not_treated_as_cancel(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me to pick up the kids", "5 PM, no later"],
        store,
    )

    assert store.created == []
    messages = _chat_messages(ws)
    assert not any("I still need a reminder time" in message for message in messages)
    assert not any("No Nova reminder was created" in message for message in messages)


def test_reminder_offer_mixed_reply_reprompts_and_preserves_offer(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "add to my calendar to call mom at 5 PM",
            "yes, don't",
            "yes",
            "5 PM",
        ],
        store,
    )

    assert len(store.created) == 1
    assert store.created[0]["body"] == "call mom"
    messages = _chat_messages(ws)
    assert any("Reply 'yes' to continue or 'no' to cancel" in message for message in messages)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)


def test_reminder_body_stage_accepts_common_cancel_command(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me at 5 PM", "cancel reminder"],
        store,
    )

    assert store.created == []
    messages = _chat_messages(ws)
    assert any("No Nova reminder was created" in message for message in messages)
    assert not any("Reminder saved:" in message for message in messages)


@pytest.mark.parametrize(
    "management_command",
    ["show schedules", "reminders", "are there any reminders today?"],
)
def test_notification_management_command_displays_persisted_reminder(
    monkeypatch,
    management_command: str,
):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "add to my calendar to complete onboarding for work at 3:00 PM",
            "yes, set a reminder",
            "remind me at two pm",
            management_command,
        ],
        store,
    )

    assert len(store.created) == 1
    messages = _chat_messages(ws)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)
    assert any("Scheduled Updates" in message for message in messages)

    schedule_widgets = [
        message for message in ws.sent_messages if message.get("type") == "notification_schedule"
    ]
    assert len(schedule_widgets) == 2
    assert schedule_widgets[-1]["active_count"] == 1
    assert schedule_widgets[-1]["upcoming_items"][0]["id"] == "SCH-TEST-0001"
    assert schedule_widgets[-1]["upcoming_items"][0]["body"] == "complete onboarding for work"
    assert not any(message.get("type") == "calendar" for message in ws.sent_messages)


def test_cancel_schedule_id_uses_local_store_before_calendar_routing(monkeypatch, tmp_path):
    store = NotificationScheduleStore(tmp_path / "notification_schedules.json")
    ledger_events: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        brain_server,
        "_log_ledger_event",
        lambda _governor, event_type, payload: ledger_events.append(
            (event_type, dict(payload))
        ),
    )
    item = store.create_schedule(
        kind="reminder",
        title="Cancel routing proof",
        body="Cancel routing proof reminder",
        recurrence="once",
        next_run_at=datetime.now(timezone.utc) + timedelta(days=1),
    )

    ws = _run_session(monkeypatch, [f"cancel schedule {item['id']}"], store)

    persisted = store.get_schedule(item["id"])
    assert persisted is not None
    assert persisted["active"] is False
    assert any(
        f"Schedule cancelled: {item['id']}" in message
        for message in _chat_messages(ws)
    )
    assert any(message.get("type") == "notification_schedule" for message in ws.sent_messages)
    assert not any(message.get("type") == "calendar" for message in ws.sent_messages)
    assert (
        "NOTIFICATION_SCHEDULE_CANCELLED",
        {"schedule_id": item["id"], "kind": "reminder"},
    ) in ledger_events


def test_cancel_unknown_schedule_id_fails_truthfully_without_calendar_routing(
    monkeypatch,
    tmp_path,
):
    store = NotificationScheduleStore(tmp_path / "notification_schedules.json")

    ws = _run_session(monkeypatch, ["cancel schedule SCH-NOT-FOUND"], store)

    assert any(
        "I could not find that schedule ID yet." in message
        for message in _chat_messages(ws)
    )
    assert not any("Schedule cancelled:" in message for message in _chat_messages(ws))
    assert not any(message.get("type") == "calendar" for message in ws.sent_messages)


@pytest.mark.parametrize(
    "phrase",
    [
        "what's my schedule today?",
        "show my calendar",
        "what do I have scheduled tomorrow?",
    ],
)
def test_calendar_awareness_queries_remain_calendar_queries(monkeypatch, phrase: str):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, [phrase], store)

    assert store.created == []
    assert any(message.get("type") == "calendar" for message in ws.sent_messages)
    assert not any(message.get("type") == "notification_schedule" for message in ws.sent_messages)


@pytest.mark.parametrize(
    "phrase",
    [
        "add this to my calendar",
        "put this on my calendar",
        "schedule this event",
        "create a calendar event",
        "block this time on my calendar",
        "add an event",
        "add a dentist appointment tomorrow at 3 PM",
        "put dinner on my calendar at 7",
        "schedule a meeting tomorrow at noon",
        "add this to Google Calendar",
    ],
)
def test_calendar_write_forms_are_blocked_before_general_chat(monkeypatch, phrase: str):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, [phrase], store)

    assert store.created == []
    messages = _chat_messages(ws)
    assert any("Calendar writing isn't enabled" in message for message in messages)
    assert any("No calendar event was created" in message for message in messages)


def test_google_calendar_boundary_hands_off_to_local_reminder_without_claiming_write(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "add this to Google Calendar",
            "yes, set a reminder",
            "dentist appointment",
            "tomorrow at 3 PM",
        ],
        store,
    )

    assert len(store.created) == 1
    assert store.created[0]["body"] == "dentist appointment"
    messages = _chat_messages(ws)
    assert any("Google Calendar writing isn't enabled" in message for message in messages)
    assert any("No calendar event was created" in message for message in messages)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)
    assert not any(message.get("type") == "chat_stream" for message in ws.sent_messages)


@pytest.mark.parametrize(
    "prompts, expected_body",
    [
        (["remind me to call mom", "2 PM"], "call mom"),
        (["remind me at 2 PM", "call mom"], "call mom"),
        (["remind me at 2 PM to complete onboarding"], "complete onboarding"),
        (["set a reminder tomorrow at 2 PM to test Nova"], "test Nova"),
    ],
)
def test_reminder_slots_are_preserved_until_persistence(monkeypatch, prompts, expected_body):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, prompts, store)

    assert len(store.created) == 1
    assert store.created[0]["body"] == expected_body
    assert store.created[0]["next_run_at"].hour == 14
    assert any("Reminder saved: SCH-TEST-0001" in message for message in _chat_messages(ws))


def test_natural_tomorrow_reminder_never_streams_a_prepersistence_promise(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, ["remind me tomorrow at 2 PM to test Nova"], store)

    assert len(store.created) == 1
    assert store.created[0]["body"] == "test Nova"
    assert not any(message.get("type") == "chat_stream" for message in ws.sent_messages)
    messages = _chat_messages(ws)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)
    assert any("local backend is running" in message for message in messages)
    assert any("Delivery while signed out is not supported" in message for message in messages)


def test_saved_reminder_followup_uses_persisted_session_evidence(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to test Nova",
            "show schedules",
            "did you save that reminder?",
        ],
        store,
    )

    assert len(store.created) == 1
    messages = _chat_messages(ws)
    assert any(
        'Yes. Nova saved reminder SCH-TEST-0001: "test Nova"' in message
        for message in messages
    )
    assert any("will not fire automatically while Nova is closed" in message for message in messages)


def test_failed_reminder_followup_never_claims_persistence(monkeypatch):
    store = _FailingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me at 2 PM to call mom", "did you save that reminder?"],
        store,
    )

    messages = _chat_messages(ws)
    assert any("did not save the most recent reminder request" in message for message in messages)
    assert not any("Yes. Nova saved reminder" in message for message in messages)


def test_unparsed_reminder_followup_does_not_inherit_prior_success(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to test Nova",
            "remind me on August 13 at 2 PM to test Nova",
            "did you save that reminder?",
        ],
        store,
    )

    messages = _chat_messages(ws)
    assert len(store.created) == 1
    assert any("no reminder was saved" in message for message in messages)
    assert any("did not save the most recent reminder request" in message for message in messages)
    assert sum("Yes. Nova saved reminder" in message for message in messages) == 0


def test_reminder_followup_fails_conservatively_when_store_cannot_be_verified(monkeypatch):
    store = _ReadFailingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me tomorrow at 2 PM to test Nova", "did you save that reminder?"],
        store,
    )

    messages = _chat_messages(ws)
    assert len(store.created) == 1
    assert any("couldn't verify the reminder store" in message for message in messages)
    assert not any("Yes. Nova saved reminder" in message for message in messages)


def test_unparsed_reminder_action_fails_truthfully_without_general_chat_stream(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, ["remind me on August 13 at 2 PM to test Nova"], store)

    assert store.created == []
    messages = _chat_messages(ws)
    assert any("no reminder was saved" in message for message in messages)
    assert not any("Reminder saved:" in message for message in messages)
    assert not any(message.get("type") == "chat_stream" for message in ws.sent_messages)


def test_persistence_failure_never_claims_success(monkeypatch):
    store = _FailingScheduleStore()
    ws = _run_session(monkeypatch, ["remind me at 2 PM to call mom"], store)

    messages = _chat_messages(ws)
    assert any("No reminder was created" in message for message in messages)
    assert not any("Reminder saved:" in message for message in messages)
    assert not any("SCH-" in message for message in messages)
    assert not any("scheduled" in message.lower() for message in messages)
    assert not any("done" in message.lower() for message in messages)
    assert not any(message.get("type") == "chat_stream" for message in ws.sent_messages)


def test_persistence_timeout_reports_unknown_without_streaming_success(monkeypatch):
    store = _TimeoutScheduleStore()
    ws = _run_session(monkeypatch, ["remind me tomorrow at 2 PM to test Nova"], store)

    messages = _chat_messages(ws)
    assert any("persistence timed out" in message for message in messages)
    assert any("won't claim one was created" in message for message in messages)
    assert not any("Reminder saved:" in message for message in messages)
    assert not any("I'll remind" in message for message in messages)
    assert not any("done" in message.lower() for message in messages)
    assert not any(message.get("type") == "chat_stream" for message in ws.sent_messages)


def test_delivery_grant_failure_reports_saved_record_but_no_delivery(monkeypatch):
    store = _GrantFailingScheduleStore()
    ws = _run_session(monkeypatch, ["remind me at 2 PM to call mom"], store)

    messages = _chat_messages(ws)
    assert len(store.created) == 1
    assert any("record was saved" in message for message in messages)
    assert any("will not fire" in message for message in messages)
    assert not any("Reminder saved:" in message for message in messages)


@pytest.mark.parametrize(
    "question",
    [
        "can reminders alert me while Nova is closed?",
        "will you notify me tomorrow if Nova is closed?",
    ],
)
def test_background_delivery_questions_distinguish_dashboard_from_quit_state(monkeypatch, question):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, [question], store)

    messages = _chat_messages(ws)
    assert any("dashboard is minimized or closed" in message for message in messages)
    assert any("If Nova was quit" in message for message in messages)
    assert any("shown as missed the next time Nova starts" in message for message in messages)
    assert any("only in Win + N" in message for message in messages)
    assert any("delay its banner until the screen returns" in message for message in messages)
    assert not any(message.get("type") == "chat_stream" for message in ws.sent_messages)


def test_summary_failure_does_not_retract_successful_persistence(monkeypatch):
    store = _SummaryFailingScheduleStore()
    ws = _run_session(monkeypatch, ["remind me at 2 PM to call mom"], store)

    assert len(store.created) == 1
    messages = _chat_messages(ws)
    assert any("Reminder saved: SCH-TEST-0001" in message for message in messages)
    assert any("Text: call mom" in message for message in messages)
    assert any("Schedule overview is temporarily unavailable" in message for message in messages)
    assert not any("No reminder was created" in message for message in messages)


def test_body_first_reminder_with_time_suffix_saves_without_prompt(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, ["remind me to call insurance tomorrow at 3pm"], store)

    assert len(store.created) == 1
    assert store.created[0]["body"] == "call insurance"
    assert store.created[0]["next_run_at"].hour == 15
    assert not any("What time should Nova" in message for message in _chat_messages(ws))


@pytest.mark.parametrize(
    ("phrase", "expected_body", "expected_hour", "expected_minute"),
    [
        ("remind me to call mom at 3pm", "call mom", 15, 0),
        ("remind me to stretch at 9:30 am", "stretch", 9, 30),
    ],
)
def test_body_first_plain_at_time_does_not_keep_at_in_body(
    monkeypatch,
    phrase,
    expected_body,
    expected_hour,
    expected_minute,
):
    store = _RecordingScheduleStore()
    _run_session(monkeypatch, [phrase], store)

    assert len(store.created) == 1
    assert store.created[0]["body"] == expected_body
    assert store.created[0]["next_run_at"].hour == expected_hour
    assert store.created[0]["next_run_at"].minute == expected_minute


def test_weekday_time_in_initial_reminder_request_saves(monkeypatch):
    store = _RecordingScheduleStore()
    _run_session(monkeypatch, ["remind me to call insurance on Friday at 10am"], store)

    assert len(store.created) == 1
    assert store.created[0]["body"] == "call insurance"
    assert store.created[0]["next_run_at"].weekday() == 4
    assert store.created[0]["next_run_at"].hour == 10


def test_weekday_time_in_pending_time_reply_saves(monkeypatch):
    store = _RecordingScheduleStore()
    _run_session(monkeypatch, ["remind me to call insurance", "on Friday at 10am"], store)

    assert len(store.created) == 1
    assert store.created[0]["body"] == "call insurance"
    assert store.created[0]["next_run_at"].weekday() == 4


def test_unrelated_question_during_pending_time_is_not_consumed_and_prompt_expires(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me to call insurance", "what is TCP?", "3 PM"],
        store,
        general_chat_response="TCP is a connection-oriented transport protocol.",
    )

    assert store.created == []
    messages = _chat_messages(ws)
    assert any("TCP" in message for message in messages)
    assert any("reminder was not saved" in message.lower() for message in messages)
    assert not any("I still need a reminder time" in message for message in messages)


def test_abandoned_new_reminder_replaces_stale_saved_evidence(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to test Nova",
            "remind me to call insurance",
            "explain TCP vs UDP",
            "did you save that reminder?",
        ],
        store,
    )

    messages = _chat_messages(ws)
    assert len(store.created) == 1
    assert any("reminder was not saved" in message.lower() for message in messages)
    assert any("did not save the most recent reminder request" in message for message in messages)
    assert sum("Yes. Nova saved reminder" in message for message in messages) == 0


def test_immediate_reminder_day_correction_requires_confirmation_then_reschedules(monkeypatch):
    store = _UtcNormalizingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "yes",
        ],
        store,
    )

    assert len(store.created) == 1
    assert len(store.rescheduled) == 1
    assert store.rescheduled[0]["schedule_id"] == "SCH-TEST-0001"
    corrected_local = store.rescheduled[0]["next_run_at"].astimezone()
    assert corrected_local.weekday() == 4
    assert corrected_local.hour == 14
    assert len(store.grants) == 2

    messages = _chat_messages(ws)
    assert any(
        "Change reminder SCH-TEST-0001" in message
        and "Friday" in message
        and "Reply 'yes'" in message
        for message in messages
    )
    assert any("Reminder updated: SCH-TEST-0001" in message for message in messages)


def test_reminder_day_correction_does_not_mutate_before_confirmation(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "no",
        ],
        store,
    )

    assert store.rescheduled == []
    assert len(store.grants) == 1
    assert any(
        "reminder was not changed" in message.lower()
        for message in _chat_messages(ws)
    )


def test_reminder_day_correction_without_immediate_saved_reminder_fails_closed(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, ["No, I meant Friday"], store)

    assert store.created == []
    assert store.rescheduled == []
    assert any(
        "couldn't tie that correction" in message.lower()
        and "no reminder was changed" in message.lower()
        for message in _chat_messages(ws)
    )


def test_recurring_reminder_day_correction_is_excluded(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me daily at 2 PM to stretch", "No, I meant Friday"],
        store,
    )

    assert len(store.created) == 1
    assert store.created[0]["recurrence"] == "daily"
    assert store.rescheduled == []
    assert any(
        "recurring reminder" in message.lower()
        and "was not changed" in message.lower()
        for message in _chat_messages(ws)
    )


def test_reminder_correction_confirmation_rechecks_exact_original_schedule(monkeypatch):
    store = _ChangedBeforeCorrectionConfirmationStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "yes",
        ],
        store,
    )

    assert store.rescheduled == []
    assert len(store.grants) == 1
    assert any(
        "original reminder is still unchanged" in message.lower()
        and "no reminder was changed" in message.lower()
        for message in _chat_messages(ws)
    )


def test_reminder_correction_reports_replacement_delivery_grant_failure(monkeypatch, tmp_path):
    path = tmp_path / "schedules.json"
    store = NotificationScheduleStore(path)
    original = None
    grant = store.grant_delivery_authority

    def fail_replacement_grant(schedule_id, **kwargs):
        nonlocal original
        if original is not None:
            raise OSError("simulated replacement delivery grant failure")
        result = grant(schedule_id, **kwargs)
        original = store.get_schedule(schedule_id)
        return result

    monkeypatch.setattr(store, "grant_delivery_authority", fail_replacement_grant)
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "Actually, move it to Friday at 9 AM.",
            "yes",
        ],
        store,
    )

    assert original is not None
    reopened = NotificationScheduleStore(path)
    persisted = reopened.get_schedule(original["id"])
    assert persisted is not None
    assert persisted["next_run_at"] != original["next_run_at"]
    assert persisted["body"] == original["body"]
    assert not reopened.delivery_authority_decision(
        original["id"], channel="windows_toast"
    )["allowed"]
    messages = _chat_messages(ws)
    assert any(
        "the reminder time was saved" in message.lower()
        and "do not rely on receiving a notification" in message.lower()
        for message in messages
    )
    assert not any("Reminder updated:" in message for message in messages)


def test_failed_reminder_correction_invalidates_cached_saved_evidence(monkeypatch):
    store = _ReplacementGrantFailingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "yes",
            "did you save the reminder?",
        ],
        store,
    )

    messages = _chat_messages(ws)
    assert any("the reminder time was saved" in message.lower() for message in messages)
    assert any(
        "do not have verified reminder-save evidence" in message.lower()
        for message in messages
    )
    assert not any("Yes. Nova saved reminder" in message for message in messages)


def test_successful_correction_advances_turn_before_stale_binding_check(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "yes",
            "explain TCP",
            "No, I meant Monday",
        ],
        store,
        general_chat_response="TCP is a transport protocol.",
    )

    assert len(store.rescheduled) == 1
    assert any(
        "couldn't tie that correction" in message.lower()
        and "no reminder was changed" in message.lower()
        for message in _chat_messages(ws)
    )


def test_show_schedules_breaks_immediate_reminder_correction_binding(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "show schedules",
            "No, I meant Friday",
            "yes",
        ],
        store,
    )

    assert store.rescheduled == []
    assert any(
        "couldn't tie that correction" in message.lower()
        and "no reminder was changed" in message.lower()
        for message in _chat_messages(ws)
    )


def test_silent_widget_refresh_does_not_consume_immediate_correction_slot(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            {
                "type": "chat",
                "text": "show schedules",
                "silent_widget_refresh": True,
                "invocation_source": "ui",
            },
            "No, I meant Friday",
            "no",
        ],
        store,
    )

    assert store.rescheduled == []
    assert any(
        "Change reminder SCH-TEST-0001" in message and "Friday" in message
        for message in _chat_messages(ws)
    )


def test_silent_widget_refresh_does_not_cancel_pending_correction_confirmation(monkeypatch):
    store = _RecordingScheduleStore()
    _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            {
                "type": "chat",
                "text": "show schedules",
                "silent_widget_refresh": True,
                "invocation_source": "ui",
            },
            "yes",
        ],
        store,
    )

    assert len(store.rescheduled) == 1
    assert store.rescheduled[0]["next_run_at"].astimezone().weekday() == 4


def test_real_user_command_cancels_pending_correction_confirmation(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "show schedules",
            "yes",
        ],
        store,
    )

    assert store.rescheduled == []
    messages = _chat_messages(ws)
    assert any("Cancelled the pending reminder correction" in message for message in messages)
    assert any("No action is waiting for confirmation" in message for message in messages)


def test_successful_correction_can_be_immediately_corrected_again(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "No, I meant Friday",
            "yes",
            "No, I meant Monday",
            "no",
        ],
        store,
    )

    assert len(store.rescheduled) == 1
    assert any(
        "Change reminder SCH-TEST-0001" in message and "Monday" in message
        for message in _chat_messages(ws)
    )


def test_reminder_correction_is_not_bound_after_an_unrelated_turn(monkeypatch):
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        [
            "remind me tomorrow at 2 PM to call the dentist",
            "explain TCP",
            "No, I meant Friday",
        ],
        store,
        general_chat_response="TCP is a transport protocol.",
    )

    assert store.rescheduled == []
    assert any(
        "couldn't tie that correction" in message.lower()
        and "no reminder was changed" in message.lower()
        for message in _chat_messages(ws)
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "what do I still need to follow up on?",
        "what's still open?",
        "show my reminders",
        "what reminders do I have?",
    ],
)
def test_natural_reminder_list_phrases_route_to_authoritative_store(monkeypatch, phrase):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, [phrase], store)

    assert any("Scheduled Updates" in message for message in _chat_messages(ws))
    assert any(message.get("type") == "notification_schedule" for message in ws.sent_messages)


@pytest.mark.parametrize("has_due_reminder", [False, True])
def test_overdue_followup_requires_current_reminder_context(monkeypatch, tmp_path, has_due_reminder):
    path = tmp_path / "schedules.json"
    store = NotificationScheduleStore(path)
    now = datetime.now(timezone.utc)
    for index in range(5):
        store.create_schedule(
            kind="daily_brief",
            title=f"Other scheduled update {index}",
            body=f"Other scheduled update {index}",
            recurrence="daily",
            next_run_at=now - timedelta(hours=1),
        )
    store.create_schedule(
        kind="reminder",
        title="Upcoming reminder",
        body="Upcoming reminder",
        recurrence="once",
        next_run_at=now + timedelta(days=1),
    )
    if has_due_reminder:
        store.create_schedule(
            kind="reminder",
            title="Overdue library return",
            body="Overdue library return",
            recurrence="once",
            next_run_at=now - timedelta(minutes=5),
        )
    before = path.read_bytes()
    ws = _run_session(monkeypatch, [
        "Do I have anything overdue?",
        "Show my reminders",
        "Do I have anything overdue?",
    ], store)

    replies = _chat_messages(ws)[-3:]
    assert "Do you mean overdue reminders" in replies[0]
    assert "Scheduled Updates" in replies[1]
    if has_due_reminder:
        assert "1 reminder due right now." in replies[2]
        assert "Overdue library return" in replies[2]
    else:
        assert "No reminders are due right now." in replies[2]
    assert "Other scheduled update" not in replies[2]
    assert "Upcoming reminder" not in replies[2]
    assert path.read_bytes() == before


@pytest.mark.parametrize("request_text", [
    "Actually, move it to Friday at 9 AM.",
    "Change that to Friday at 9.",
    "No, make it Friday at 9 AM.",
    "I meant Friday.",
])
def test_natural_reminder_correction_preserves_identity_and_requires_one_confirmation(
    monkeypatch, request_text
):
    zone = timezone(timedelta(hours=-5), "EST")
    monkeypatch.setattr(brain_server, "_local_now", lambda: datetime(2026, 11, 25, 12, tzinfo=zone))
    monkeypatch.setattr(brain_server, "_schedule_local_zone", lambda: zone)
    store = _UtcNormalizingScheduleStore()
    original_hour = 9 if request_text == "I meant Friday." else 8
    ws = _run_session(
        monkeypatch,
        [f"remind me tomorrow at {original_hour} AM to review Cedar", request_text, "yes", "yes"],
        store,
        general_chat_response="Fallback",
    )

    assert len(store.created) == 1
    assert store.created[0]["body"] == "review Cedar"
    assert store.rescheduled == [{
        "schedule_id": "SCH-TEST-0001",
        "next_run_at": datetime(2026, 11, 27, 14, tzinfo=timezone.utc),
    }]
    assert len(store.grants) == 2
    messages = _chat_messages(ws)
    proposal = next(m for m in messages if m.startswith("Change reminder SCH-TEST-0001"))
    assert "Thursday" in proposal and "Friday" in proposal and proposal.count("EST (UTC-0500)") == 2
    assert sum(m.startswith("Reminder updated: SCH-TEST-0001") for m in messages) == 1
    assert "No action is waiting for confirmation." in messages

@pytest.mark.parametrize(("prompts", "expected"), [
    (
        ["Actually, move it to Friday at 9 AM.", "yes"],
        "couldn't tie that correction",
    ),
    (
        ["remind me tomorrow at 8 AM to review Cedar", "Actually, move it to Friday at 29:99.", "yes"],
        "couldn't safely resolve that corrected day or time",
    ),
    (
        ["remind me tomorrow at 8 AM to review Cedar", "Actually, move it to Friday at 9 AM.", "no", "yes"],
        "the reminder was not changed",
    ),
    (
        ["remind me tomorrow at 8 AM to review Cedar", "show schedules", "Change that to Friday at 9.", "yes"],
        "couldn't tie that correction",
    ),
])
def test_natural_reminder_corrections_fail_closed(monkeypatch, prompts, expected):
    store = _RecordingScheduleStore()
    ws = _run_session(monkeypatch, prompts, store, general_chat_response="Fallback")
    assert not store.rescheduled
    assert len(store.grants) == len(store.created)
    assert any(expected in message.lower() for message in _chat_messages(ws))


def test_natural_reminder_confirmation_has_a_wall_clock_deadline(monkeypatch):
    from src.websocket import session_handler

    def monotonic():
        return next(clock)

    clock = iter((0, 0, session_handler._REMINDER_CORRECTION_CONFIRMATION_SECONDS))
    monkeypatch.setattr(session_handler, "time", type("Clock", (), {"monotonic": staticmethod(monotonic)}))
    store = _RecordingScheduleStore()
    ws = _run_session(
        monkeypatch,
        ["remind me tomorrow at 8 AM to review Cedar", "Actually, move it to Friday at 9 AM.", "yes"],
        store,
    )
    assert not store.rescheduled
    assert len(store.grants) == 1
    assert any("correction expired" in message.lower() for message in _chat_messages(ws))


def test_natural_reminder_correction_cannot_update_a_missing_saved_record(monkeypatch):
    class MissingAfterSave(_RecordingScheduleStore):
        reads = 0

        def get_schedule(self, schedule_id: str) -> dict | None:
            self.reads += 1
            return super().get_schedule(schedule_id) if self.reads == 1 else None

    store = MissingAfterSave()
    ws = _run_session(
        monkeypatch,
        ["remind me tomorrow at 8 AM to review Cedar", "Actually, move it to Friday at 9 AM.", "yes"],
        store,
    )
    assert not store.rescheduled
    assert len(store.grants) == 1
    assert any("couldn't verify the saved reminder" in message.lower() for message in _chat_messages(ws))


@pytest.mark.parametrize("failure", [None, "persistence", "read-back", "delivery"])
def test_recap_reports_local_reminder_evidence(monkeypatch, tmp_path, failure):
    class Store(NotificationScheduleStore):
        def create_schedule(self, **kwargs):
            if failure == "persistence":
                raise OSError("synthetic write failure")
            return super().create_schedule(**kwargs)

        def get_schedule(self, schedule_id):
            if failure == "read-back":
                return None
            return super().get_schedule(schedule_id)

        def grant_delivery_authority(self, schedule_id, **kwargs):
            if failure == "delivery":
                raise OSError("synthetic delivery authority failure")
            return super().grant_delivery_authority(schedule_id, **kwargs)

    path = tmp_path / "schedules.json"
    store = Store(path)
    ws = _run_session(monkeypatch, [
        "remind me tomorrow at 8 AM to review Cedar", "Summarize our discussion",
    ], store)
    receipt_frames = [f["receipt"] for f in ws.sent_messages if f.get("receipt")]
    recap = _chat_messages(ws)[-1]
    saved = NotificationScheduleStore(path).list_reminders("active")
    assert len(saved) == (0 if failure == "persistence" else 1)
    if failure is None:
        assert [r["kind"] for r in receipt_frames] == ["reminder"]
        assert "Local reminder creation verified" in recap
        assert receipt_frames[0]["id"] in recap
        assert "Delivery was not verified" in recap
    else:
        assert not receipt_frames
        assert "Local reminder creation verified" not in recap
        expected = {
            "persistence": "No reminder was created",
            "read-back": "couldn't verify the reminder store",
            "delivery": "delivery permission could not be recorded",
        }[failure]
        assert expected in recap


def test_recaps_observe_reminder_deadline_without_extending_it(monkeypatch):
    from src.websocket import session_handler

    now = 0
    prompts = [
        "remind me tomorrow at 8 AM to review Cedar",
        "Actually, move it to Friday at 9 AM.",
        "Summarize our discussion.",
        "Recap what we discussed.",
        "Summarize our discussion.",
        "yes",
    ]
    original_receive = _ScriptedWebSocket.receive_text
    received = 0

    async def receive(ws):
        nonlocal now, received
        message = await original_receive(ws)
        received += 1
        if received == 5:
            now = session_handler._REMINDER_CORRECTION_CONFIRMATION_SECONDS
        return message

    monkeypatch.setattr(_ScriptedWebSocket, "receive_text", receive)
    monkeypatch.setattr(session_handler, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now)}))
    store = _RecordingScheduleStore()
    messages = _chat_messages(_run_session(monkeypatch, prompts, store))
    assert "A reminder correction awaits confirmation" in messages[-4]
    assert messages[-4] == messages[-3]
    assert "A reminder correction awaits confirmation" not in messages[-2]
    assert "correction expired" in messages[-1].lower()
    assert not store.rescheduled and len(store.grants) == 1
