"""Normalize supported local ICS events and retain uncertainty about coverage."""

import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.skills.calendar_intervals import instant, overlap
from src.tasks.local_time import as_local, resolve_local_wall_time

_DURATION = re.compile(r"P(?:(?P<weeks>\d+)W|(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?)")
_RECURRENCE = {"RRULE", "RDATE", "EXRULE", "EXDATE", "RECURRENCE-ID"}
_KEYS = _RECURRENCE | {"DTSTART", "DTEND", "DURATION", "SUMMARY", "STATUS", "TRANSP"}


def local_boundary(day: date) -> datetime:
    return resolve_local_wall_time(day, time.min)


def _event_zone(zone_name: str | None):
    if zone_name is None:
        return None
    if zone_name == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(zone_name)
    except ZoneInfoNotFoundError:
        if sys.platform != "win32" or zone_name != "America/New_York":
            raise
        # This exact canonical mapping is valid only when the Windows local
        # timezone is Eastern. In that case use the OS rules for the event date.
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation",
            ) as key:
                name, _ = winreg.QueryValueEx(key, "TimeZoneKeyName")
                try:
                    disabled, _ = winreg.QueryValueEx(key, "DynamicDaylightTimeDisabled")
                except FileNotFoundError:
                    disabled = 0
        except OSError:
            name, disabled = None, 1
        if name == "Eastern Standard Time" and not disabled:
            return None
        raise


def _wall(naive: datetime, zone_name: str | None) -> datetime:
    zone = _event_zone(zone_name)
    wall = resolve_local_wall_time(naive.date(), naive.time(), local_zone=zone)
    # The reminder resolver rounds to whole minutes. ICS retains seconds.
    return wall.replace(second=naive.second)


def _property_time(prop: tuple[dict[str, str], str]) -> tuple[datetime, bool, str | None]:
    params, value = prop
    zone_name = params.get("TZID")
    all_day = params.get("VALUE", "").upper() == "DATE" or bool(re.fullmatch(r"\d{8}", value))
    if params.get("VALUE", "").upper() not in {"", "DATE", "DATE-TIME"}:
        raise ValueError("Unsupported calendar date value")
    if all_day:
        if zone_name or params.get("VALUE", "").upper() == "DATE-TIME":
            raise ValueError("Invalid all-day timezone or value type")
        return local_boundary(datetime.strptime(value, "%Y%m%d").date()), True, None
    utc = value.endswith("Z")
    if utc and zone_name:
        raise ValueError("Conflicting calendar timezones")
    clean = value.removesuffix("Z")
    if not re.fullmatch(r"\d{8}T(?:\d{4}|\d{6})", clean):
        raise ValueError("Malformed calendar start/end")
    naive = datetime.strptime(clean, "%Y%m%dT%H%M%S" if len(clean) == 15 else "%Y%m%dT%H%M")
    return (naive.replace(tzinfo=timezone.utc) if utc else _wall(naive, zone_name)), False, "UTC" if utc else zone_name


def _duration_end(start: datetime, text: str, all_day: bool, zone_name: str | None) -> datetime:
    match = _DURATION.fullmatch(text.removeprefix("+"))
    if not match or not any(match.groupdict().values()) or text.endswith("T"):
        raise ValueError("Unsupported calendar duration")
    parts = {key: int(value or 0) for key, value in match.groupdict().items()}
    clock = timedelta(hours=parts["hours"], minutes=parts["minutes"], seconds=parts["seconds"])
    days = parts["days"] + 7 * parts["weeks"]
    if (all_day and clock) or not (days or clock):
        raise ValueError("Invalid calendar duration")
    # Whole days are nominal calendar days. Sub-day fields are elapsed time.
    wall_end = _wall(start.replace(tzinfo=None) + timedelta(days=days), zone_name) if days else start
    return instant(wall_end) + clock


def read_calendar_intervals(
    lines: list[str], first_day: date, last_day: date,
) -> tuple[list[dict], list[str]]:
    window = (local_boundary(first_day), local_boundary(last_day + timedelta(days=1)))
    events: list[dict] = []
    issues: set[str] = set()
    boundaries = {line.upper() for line in lines}
    if not {"BEGIN:VCALENDAR", "END:VCALENDAR"} <= boundaries:
        issues.add("malformed calendar source")
    current: dict[str, tuple[dict[str, str], str]] | None = None
    nested: list[str] = []
    zones: set[str] = set()
    in_zone = False
    for line in lines:
        if line.upper() == "BEGIN:VTIMEZONE":
            in_zone = True
        elif line.upper() == "END:VTIMEZONE":
            in_zone = False
        elif in_zone and line.upper().startswith("TZID:"):
            zones.add(line.partition(":")[2])
    for line in lines:
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            if current is not None:
                issues.add("malformed event boundaries")
            current = {}
            nested.clear()
        elif upper == "END:VEVENT":
            if current is None or nested:
                issues.add("malformed event boundaries")
            if current is not None:
                _append_event(current, events, issues, window, zones)
            current = None
        elif current is not None:
            if upper.startswith("BEGIN:"):
                nested.append(upper[6:])
                continue
            if upper.startswith("END:"):
                if not nested or nested.pop() != upper[4:]:
                    issues.add("malformed event boundaries")
                continue
            if nested or ":" not in line:
                continue
            header, _, value = line.partition(":")
            name, *attributes = header.split(";")
            name = name.upper()
            if name not in _KEYS:
                continue
            if name in current:
                issues.add("duplicate or malformed event properties")
                continue
            params = {}
            for attribute in attributes:
                key, sep, item = attribute.partition("=")
                if not sep or not item:
                    issues.add("duplicate or malformed event properties")
                else:
                    params[key.upper()] = item.strip('"')
            current[name] = params, value.strip()
    if current is not None:
        issues.add("malformed event boundaries")
    events.sort(key=lambda row: row["start"])
    return events, sorted(issues)


def _append_event(properties, events, issues, window, custom_zones) -> None:
    if properties.get("STATUS", ({}, ""))[1].upper() == "CANCELLED":
        return
    if _RECURRENCE.intersection(properties):
        issues.add("unresolved recurring events")
    try:
        for key in ("DTSTART", "DTEND"):
            if key in properties and properties[key][0].get("TZID") in custom_zones:
                raise ZoneInfoNotFoundError("Embedded timezone definition")
        start, all_day, zone_name = _property_time(properties["DTSTART"])
    except ZoneInfoNotFoundError:
        issues.add("unsupported timezone definition")
        return
    except (KeyError, ValueError, OverflowError, OSError):
        issues.add("missing or malformed event start")
        return

    end = None
    try:
        if "DTEND" in properties and "DURATION" in properties:
            raise ValueError("Both DTEND and DURATION supplied")
        if "DTEND" in properties:
            end, end_all_day, _ = _property_time(properties["DTEND"])
            if all_day != end_all_day:
                raise ValueError("Mismatched date and date-time")
        elif "DURATION" in properties:
            end = _duration_end(start, properties["DURATION"][1], all_day, zone_name)
        elif all_day:
            end = local_boundary(start.date() + timedelta(days=1))
        if end is not None and instant(end) <= instant(start):
            raise ValueError("Non-positive interval")
    except ZoneInfoNotFoundError:
        issues.add("unsupported timezone definition")
        end = None
    except (ValueError, OverflowError, OSError):
        issues.add("malformed event end or duration")
        end = None

    if end is None:
        if instant(start) < instant(window[1]):
            issues.add("event duration unavailable")
        if not instant(window[0]) <= instant(start) < instant(window[1]):
            return
    elif not overlap((start, end), window):
        return
    local_start = as_local(start)
    events.append({
        "title": properties.get("SUMMARY", ({}, "Untitled event"))[1] or "Untitled event",
        "time": "All day" if all_day else local_start.strftime("%I:%M %p").lstrip("0"),
        "date": local_start.date().isoformat(),
        "day_label": local_start.strftime("%A"),
        "start": instant(start).isoformat(),
        "end": instant(end).isoformat() if end else None,
        "all_day": all_day,
        "timezone": zone_name or "local",
        "busy": properties.get("TRANSP", ({}, ""))[1].upper() != "TRANSPARENT",
    })
