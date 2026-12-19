import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from src.tasks.notification_schedule_store import NotificationScheduleStore


def test_schedule_ids_remain_unique_across_rapid_creates_and_restart(tmp_path, monkeypatch):
    path = tmp_path / "schedules.json"
    fixed_now = datetime(2026, 10, 21, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr("src.tasks.notification_schedule_store._utc_now", lambda: fixed_now)
    monkeypatch.setattr("src.tasks.notification_schedule_store.uuid4", lambda: UUID(int=0))
    stores = [NotificationScheduleStore(path) for _ in range(4)]

    def create(index: int):
        return stores[index % len(stores)].create_schedule(
            kind="reminder",
            title=f"Reminder {index}",
            body=f"Reminder {index}",
            recurrence="once",
            next_run_at=fixed_now + timedelta(minutes=5),
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        created = list(pool.map(create, range(20)))

    ids = {item["id"] for item in created}
    assert len(ids) == 20
    assert all(item_id.startswith("SCH-20261021-150000-") for item_id in ids)
    assert all(len(item_id.rsplit("-", 1)[-1]) == 32 for item_id in ids)
    restarted = NotificationScheduleStore(path)
    saved = restarted.list_schedules(include_inactive=True, limit=100)
    assert len(saved) == 20
    assert {item["id"] for item in saved} == ids
    assert {item["title"] for item in saved} == {f"Reminder {index}" for index in range(20)}


def test_existing_short_schedule_id_remains_addressable(tmp_path):
    path = tmp_path / "schedules.json"
    store = NotificationScheduleStore(path)
    store.create_schedule(
        kind="reminder",
        title="Existing reminder",
        body="Existing reminder",
        recurrence="once",
        next_run_at=datetime(2026, 10, 21, 15, 0, tzinfo=timezone.utc),
    )
    legacy_id = "SCH-20261021-150000-ABCD"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["schedules"][0]["id"] = legacy_id
    path.write_text(json.dumps(state), encoding="utf-8")

    newer = store.create_schedule(
        kind="reminder",
        title="New reminder",
        body="New reminder",
        recurrence="once",
        next_run_at=datetime(2026, 10, 21, 16, 0, tzinfo=timezone.utc),
    )

    restarted = NotificationScheduleStore(path)
    assert restarted.get_schedule(legacy_id)["title"] == "Existing reminder"
    assert restarted.get_schedule(newer["id"])["title"] == "New reminder"
    assert len(restarted.list_schedules(include_inactive=True)) == 2
    assert restarted.cancel_schedule(legacy_id)["active"] is False
    assert restarted.get_schedule(newer["id"])["active"] is True


def test_delivered_legacy_reminder_is_completed_without_rewriting_history(tmp_path):
    path = tmp_path / "schedules.json"
    row = {
        "id": "legacy",
        "kind": "reminder",
        "title": "Check in",
        "body": "Check in",
        "active": True,
        "recurrence": "once",
        "next_run_at": "2026-08-20T18:00:00+00:00",
        "last_delivered_at": "2026-08-30T16:11:00+00:00",
        "last_delivery_outcome": "needs_confirmation",
        "delivery_authorization_status": "needs_confirmation",
    }
    path.write_text(json.dumps({"schedules": [row]}), encoding="utf-8")
    before = path.read_bytes()
    store = NotificationScheduleStore(path)
    now = datetime(2026, 11, 29, tzinfo=timezone.utc)
    assert store.summarize(now=now)["due_count"] == 0
    assert store.list_due_schedules(now=now) == []
    assert store.list_schedules() == []
    assert store.read_schedules().schedules == ()
    historical = store.read_schedules(include_inactive=True).schedules[0]
    view = store._serialize_schedule(historical, now=now)
    assert view["delivery_authorization_status"] == "completed"
    assert view["last_delivered_at"] == row["last_delivered_at"]
    assert not view["active"] and not view["due"] and not view["delivery_authorized"]
    assert path.read_bytes() == before


def test_read_schedules_reports_corrupt_state_as_unavailable(tmp_path):
    path = tmp_path / "schedules.json"
    store = NotificationScheduleStore(path)
    path.write_text("{not-json", encoding="utf-8")

    result = store.read_schedules(limit=25)

    assert result.available is False
    assert result.schedules == ()
    assert result.error == "StateCorruptError"


def test_read_schedules_reports_malformed_entry_as_unavailable(tmp_path):
    path = tmp_path / "schedules.json"
    store = NotificationScheduleStore(path)
    path.write_text('{"schedules":[{"active":true}]}', encoding="utf-8")

    result = store.read_schedules(limit=25)

    assert result.available is False
    assert result.schedules == ()
    assert result.error == "ValueError"


def test_notification_schedule_store_summarizes_due_and_upcoming_items(tmp_path: Path):
    store = NotificationScheduleStore(tmp_path / "schedules.json")
    now = datetime(2026, 3, 13, 15, 0, tzinfo=timezone.utc)

    store.create_schedule(
        kind="daily_brief",
        title="Daily brief",
        body="Run your scheduled daily brief.",
        recurrence="daily",
        next_run_at=now - timedelta(minutes=5),
        command="morning brief",
    )
    store.create_schedule(
        kind="reminder",
        title="Reminder: review deployment issue",
        body="Review deployment issue",
        recurrence="once",
        next_run_at=now + timedelta(hours=2),
    )

    summary = store.summarize(now=now)

    assert summary["active_count"] == 2
    assert summary["due_count"] == 1
    assert summary["upcoming_count"] == 1
    assert summary["due_items"][0]["command"] == "morning brief"
    assert summary["upcoming_items"][0]["kind"] == "reminder"


def test_notification_schedule_store_cancel_and_dismiss_are_explicit(tmp_path: Path):
    store = NotificationScheduleStore(tmp_path / "schedules.json")
    now = datetime(2026, 3, 13, 15, 0, tzinfo=timezone.utc)

    daily = store.create_schedule(
        kind="daily_brief",
        title="Daily brief",
        body="Run your scheduled daily brief.",
        recurrence="daily",
        next_run_at=now - timedelta(minutes=5),
        command="morning brief",
    )
    dismissed = store.dismiss_schedule(daily["id"], now=now)
    assert dismissed["active"] is True
    assert datetime.fromisoformat(dismissed["next_run_at"]) > now

    reminder = store.create_schedule(
        kind="reminder",
        title="Reminder: follow up",
        body="Follow up with supplier",
        recurrence="once",
        next_run_at=now + timedelta(hours=1),
    )
    cancelled = store.cancel_schedule(reminder["id"])
    assert cancelled["active"] is False

    remaining = store.list_schedules()
    assert len(remaining) == 1
    assert remaining[0]["id"] == daily["id"]


def test_notification_schedule_store_policy_snapshot_and_quiet_hours(tmp_path: Path):
    store = NotificationScheduleStore(tmp_path / "schedules.json")
    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    quiet_now = datetime(2026, 3, 13, 23, 30, tzinfo=local_tz)

    policy = store.update_policy(
        quiet_hours_enabled=True,
        quiet_hours_start="10:00 pm",
        quiet_hours_end="7:00 am",
        max_deliveries_per_hour=1,
    )

    assert policy["quiet_hours_enabled"] is True
    assert policy["quiet_hours_start"] == "22:00"
    assert policy["quiet_hours_end"] == "07:00"
    assert policy["max_deliveries_per_hour"] == 1

    schedule = store.create_schedule(
        kind="reminder",
        title="Reminder: check logs",
        body="Check deployment logs",
        recurrence="once",
        next_run_at=quiet_now.astimezone(timezone.utc) - timedelta(minutes=10),
    )
    result = store.evaluate_delivery_policy(schedule["id"], now=quiet_now)

    assert result["allowed"] is False
    assert result["reason"] == "quiet_hours"


def test_notification_schedule_store_invalid_quiet_hours_end_falls_back_to_end_default(tmp_path: Path):
    store = NotificationScheduleStore(tmp_path / "schedules.json")

    policy = store.update_policy(
        quiet_hours_enabled=True,
        quiet_hours_start="10:00 pm",
        quiet_hours_end="not-a-time",
    )

    assert policy["quiet_hours_start"] == "22:00"
    assert policy["quiet_hours_end"] == "07:00"
    assert policy["quiet_hours_label"] == "10:00 PM to 7:00 AM"


def test_notification_schedule_store_enforces_rate_limit_and_tracks_delivery_audit(tmp_path: Path):
    store = NotificationScheduleStore(tmp_path / "schedules.json")
    now = datetime(2026, 3, 13, 15, 0, tzinfo=timezone.utc)
    store.update_policy(quiet_hours_enabled=False, max_deliveries_per_hour=1)

    first = store.create_schedule(
        kind="daily_brief",
        title="Daily brief",
        body="Run your scheduled daily brief.",
        recurrence="daily",
        next_run_at=now - timedelta(minutes=20),
        command="morning brief",
    )
    second = store.create_schedule(
        kind="reminder",
        title="Reminder: follow up",
        body="Follow up with supplier",
        recurrence="once",
        next_run_at=now - timedelta(minutes=5),
    )

    store.record_delivery_attempt(first["id"], now=now - timedelta(minutes=2))
    store.record_delivery_outcome(
        first["id"],
        outcome="delivered",
        note="Notification surfaced in the scheduled-updates widget.",
        now=now - timedelta(minutes=2),
        surfaced=True,
    )
    second_policy = store.evaluate_delivery_policy(second["id"], now=now)

    assert second_policy["allowed"] is False
    assert second_policy["reason"] == "rate_limit"

    current = store.get_schedule(first["id"])
    assert current is not None
    assert current["last_delivery_attempt_at"]
    assert current["last_delivery_outcome"] == "delivered"
    assert current["last_delivered_at"]


def test_notification_schedule_store_can_reschedule(tmp_path: Path):
    store = NotificationScheduleStore(tmp_path / "schedules.json")
    now = datetime(2026, 3, 13, 15, 0, tzinfo=timezone.utc)

    item = store.create_schedule(
        kind="reminder",
        title="Reminder: review phase 5",
        body="Review phase 5 implementation",
        recurrence="once",
        next_run_at=now + timedelta(hours=1),
    )
    updated = store.reschedule_schedule(item["id"], next_run_at=now + timedelta(hours=3))

    assert updated["id"] == item["id"]
    assert datetime.fromisoformat(updated["next_run_at"]) == now + timedelta(hours=3)
    assert updated["last_surface_at"] == ""
