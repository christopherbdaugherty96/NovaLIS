"""Calendar interval calculations on UTC instants, independent of routing."""

from collections.abc import Iterable
from datetime import datetime, timezone

Interval = tuple[datetime, datetime]


def instant(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Calendar calculations require an aware instant.")
    return value.astimezone(timezone.utc)


def overlap(left: Interval, right: Interval) -> Interval | None:
    start = max(instant(left[0]), instant(right[0]))
    end = min(instant(left[1]), instant(right[1]))
    return (start, end) if start < end else None


def merge_busy(intervals: Iterable[Interval], window: Interval) -> list[Interval]:
    clipped = sorted(item for interval in intervals if (item := overlap(interval, window)))
    merged: list[Interval] = []
    for start, end in clipped:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def free_intervals(intervals: Iterable[Interval], window: Interval) -> list[Interval]:
    cursor, end = map(instant, window)
    free: list[Interval] = []
    for start, stop in merge_busy(intervals, window):
        if cursor < start:
            free.append((cursor, start))
        cursor = stop
    if cursor < end:
        free.append((cursor, end))
    return free


def elapsed_seconds(start: datetime, end: datetime) -> float:
    return (instant(end) - instant(start)).total_seconds()
