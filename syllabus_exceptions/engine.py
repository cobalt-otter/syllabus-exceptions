"""Offline calendar planning. No source components are copied into the output."""

import re
from bisect import bisect_left
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta
from itertools import accumulate
from zoneinfo import ZoneInfo

from icalendar import Calendar, Event, Timezone
from icalendar.parser import Contentlines

from .models import Change, InputError, Plan, Rule
from .series import MAX_DURATION, UTC, Review, check_zone, definite, expand, status

DATE_OR_TIME = re.compile(r"[0-9]{8}(?:T[0-9]{6}Z?)?", re.IGNORECASE)


def check_temporal_line(line, key, params, value):
    # Check raw text. A parser can normalize trailing characters or keep only
    # the last of two conflicting parameters, changing an occurrence's identity.
    header = line[: -len(value) - 1].upper()
    for name in ("TZID", "VALUE", "RANGE"):
        if header.count(f";{name}=") > 1 or isinstance(params.get(name), list):
            raise InputError(f"Duplicate {name} on {key}.")
    values = value.split(",") if key == "EXDATE" else [value]
    for part in values:
        if not DATE_OR_TIME.fullmatch(part):
            raise InputError(f"Invalid {key}. Use YYYYMMDD or YYYYMMDDTHHMMSS with optional Z.")
        if "TZID" in params and (part.upper().endswith("Z") or len(part) == 8):
            raise InputError("A UTC timestamp or calendar date cannot also specify TZID.")
        kind = "DATE" if len(part) == 8 else "DATE-TIME"
        if str(params.get("VALUE", kind)).upper() != kind:
            raise InputError(f"Conflicting VALUE type on {key}.")


def preflight(data):
    # A malformed RRULE part can disappear during parsing. Also constrain
    # VTIMEZONE before the calendar parser builds custom timezone objects.
    zone_fields = {"FREQ", "INTERVAL", "BYMONTH", "BYDAY", "BYMONTHDAY", "UNTIL"}
    stack = []
    for line in Contentlines.from_ical(data):
        if not line:
            continue
        key, params, value = line.raw_parts()
        key = key.upper()
        if key == "BEGIN":
            stack.append(value.upper())
            if len(stack) > 8:
                raise InputError("Excessive iCalendar nesting.")
        elif key == "END":
            if not stack or stack.pop() != value.upper():
                raise InputError("Mismatched iCalendar components.")
        elif key in {"DTSTART", "DTEND", "EXDATE", "RECURRENCE-ID"}:
            check_temporal_line(line, key, params, value)
        elif key in {"UID", "SUMMARY"} and len(value) > 1024:
            raise InputError("UID and SUMMARY must each fit in 1,024 characters.")
        elif key == "RRULE":
            parts = {}
            for field in value.split(";"):
                name, _, token = field.upper().partition("=")
                if not name or not token or name in parts or "=" in token:
                    raise InputError("Malformed or duplicate RRULE part.")
                parts[name] = token
            if "UNTIL" in parts and not DATE_OR_TIME.fullmatch(parts["UNTIL"]):
                raise InputError("Malformed UNTIL value.")
            if "VTIMEZONE" in stack and (
                parts.get("FREQ") != "YEARLY"
                or parts.get("INTERVAL", "1") != "1"
                or not set(parts) <= zone_fields
                or len(value) > 256
            ):
                raise InputError("Unsupported recurrence in timezone definition.")
    if stack:
        raise InputError("Unclosed iCalendar component.")


def read_calendar(data):
    try:
        # Some exporters fold at a byte limit, even inside a UTF-8 character.
        raw = re.sub(rb"\r?\n[ \t]", b"", data).decode("utf-8-sig")
        preflight(raw)
        calendar = Calendar.from_ical(raw)
        if calendar.name != "VCALENDAR" or calendar.errors or calendar.get("VERSION") != "2.0":
            raise InputError("Expected one valid iCalendar 2.0 calendar.")
        events = calendar.walk("VEVENT")
        if not events or len(events) > 5000:
            raise InputError("Expected between 1 and 5,000 events.")
        direct = {id(e) for e in calendar.subcomponents}
        if any(id(e) not in direct for e in events):
            raise InputError("Unexpected nested event.")
        # A list of UIDs would give an override a different grouping key from its master.
        if any(isinstance(e.get("UID"), list) for e in events):
            raise InputError("Duplicate UID in one VEVENT. Keep one UID per event.")
        return calendar, events
    except InputError:
        raise
    except UnicodeDecodeError as exc:
        raise InputError("Use UTF-8 for the ICS file.") from exc
    except Exception as exc:
        raise InputError("Unable to parse iCalendar data.") from exc


def embedded_zones(calendar):
    result = {}
    for component in calendar.walk("VTIMEZONE"):
        name = str(component.get("TZID", ""))
        if name in result:
            result[name] = None
            continue
        try:
            result[name] = component.to_tz(lookup_tzid=False)
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
            result[name] = None
    return result


def propose(slot, rule, embedded):
    event = slot.event
    title = str(event.get("SUMMARY", "(untitled)"))
    base = Change(
        "review", title, str(event["UID"]), slot.start, slot.end, None, None, "", rule
    )
    if slot.override:
        original = slot.original.astimezone(slot.start.tzinfo)
        state = "cancellation" if slot.cancelled else "exception"
        code = "existing_cancellation" if slot.cancelled else "existing_override"
        return replace(
            base,
            note=f"Existing {state} for {original:%Y-%m-%d %H:%M:%S}. Check manually.",
            reason_code=code,
        )
    if rule.makeup is None:
        return replace(base, action="cancel")
    try:
        start = definite(datetime.combine(rule.makeup, slot.start.timetz()))
        duration = slot.end.astimezone(UTC) - slot.start.astimezone(UTC)
        end = definite((start.astimezone(UTC) + duration).astimezone(slot.start.tzinfo))
        for value in (start, end):
            check_zone(value.astimezone(slot.original.tzinfo), embedded)
        return replace(base, action="move", new_start=start, new_end=end)
    except Review as exc:
        return replace(base, note=str(exc), reason_code="dst_or_time_review")


def conflicts(changes, busy):
    # At each start the latest prior end suffices to detect an overlap.
    # For proposals, flag both ends of the conflict, including nested intervals.
    ordered = sorted(
        (c.new_start.astimezone(UTC), c.new_end.astimezone(UTC), i)
        for i, c in enumerate(changes)
        if c.action == "move"
    )
    busy.sort(key=lambda slot: slot.start.astimezone(UTC))
    blocked = {}
    last_end = datetime.min.replace(tzinfo=UTC)
    last_index = None
    starts = [slot.start.astimezone(UTC) for slot in busy]
    ends = list(accumulate(((slot.end.astimezone(UTC), i) for i, slot in enumerate(busy)), max))
    for start, end, index in ordered:
        pos = bisect_left(starts, end)
        if pos and ends[pos - 1][0] > start:
            slot = busy[ends[pos - 1][1]]
            title = str(slot.event.get("SUMMARY", "(untitled)"))
            note = (
                f"Overlaps existing event “{title}” "
                f"({slot.start:%Y-%m-%d %H:%M:%S} – {slot.end:%Y-%m-%d %H:%M:%S})."
            )
            blocked[index] = ("conflict_busy", note)
        if last_index is not None and start < last_end:
            for current, other in ((index, last_index), (last_index, index)):
                proposal = changes[other]
                note = (
                    f"Overlaps proposed makeup for “{proposal.title}” "
                    f"from {proposal.rule.source}."
                )
                blocked[current] = ("conflict_proposal", note)
        if end > last_end:
            last_end, last_index = end, index
    return blocked


def render(changes, originals):
    calendar = Calendar()
    calendar.add("prodid", "-//syllabus-exceptions//EN")
    calendar.add("version", "2.0")
    stamp = datetime.now(UTC).replace(microsecond=0)
    zones = defaultdict(list)
    events = []
    for index, change in enumerate(changes):
        if change.action not in ("move", "cancel"):
            continue
        slot = originals[index]
        event = Event()
        event.add("uid", change.uid)
        event.add("dtstamp", stamp)
        event.add("sequence", int(slot.event.get("SEQUENCE", 0)) + 1)
        if "SUMMARY" in slot.event:
            event.add("summary", change.title)
        if change.action == "cancel":
            event.add("status", "CANCELLED")
        elif status(slot.event) == "TENTATIVE":
            event.add("status", "TENTATIVE")
        for field, value in (
            ("recurrence-id", slot.original),
            ("dtstart", change.new_start or change.start),
            ("dtend", change.new_end or change.end),
        ):
            local = value.astimezone(slot.original.tzinfo)
            name = slot.event["DTSTART"].params.get("TZID")
            if name:
                zones[str(name)].append(local.year)
                event.add(field, local.replace(tzinfo=None), parameters={"TZID": str(name)})
            else:
                event.add(field, local)
        events.append(event)
    if not events:
        return None
    for name, years in zones.items():
        calendar.add_component(
            Timezone.from_tzinfo(
                ZoneInfo(name), name, date(min(years) - 1, 1, 1), date(max(years) + 1, 12, 31)
            )
        )
    for event in events:
        calendar.add_component(event)
    return calendar.to_ical()


def busy_dates(rules: list[Rule]) -> set[date]:
    # Overlapping starts differ by less than the longest supported duration.
    # Allow two extra calendar days for the largest possible difference in
    # UTC offsets. The final overlap check is exact and uses UTC instants.
    margin = MAX_DURATION.days + 2
    return {
        rule.makeup + timedelta(days=offset)
        for rule in rules
        if rule.makeup
        for offset in range(-margin, margin + 1)
    }


def plan(data: bytes, rules: list[Rule], zone: ZoneInfo, *, include_ics: bool = True) -> Plan:
    calendar, events = read_calendar(data)
    by_date = {rule.source: rule for rule in rules}
    if not rules or len(by_date) != len(rules) or any(r.makeup in by_date for r in rules):
        raise InputError("Need distinct source days and separate makeup days.")
    if any(not 1900 <= d.year <= 2100 for r in rules for d in (r.source, r.makeup) if d):
        raise InputError("Dates must be in 1900–2100.")
    last = max(max(r.source, r.makeup or r.source) for r in rules)
    through = last + MAX_DURATION + timedelta(days=1)
    watch = busy_dates(rules)
    embedded = embedded_zones(calendar)
    groups = defaultdict(list)
    for event in events:
        groups[str(event.get("UID", ""))].append(event)

    changes, busy, originals, matched = [], [], {}, set()
    unknown = False
    budget = iter(range(100_000))
    for uid, group in groups.items():
        try:
            if not uid.strip() or any(ord(c) < 32 for c in uid):
                raise Review("Missing or invalid UID.")
            if "METHOD" in calendar:
                raise Review("Calendar has a scheduling method.")
            slots = list(expand(group, zone, through, embedded, budget))
        except (Review, ValueError, TypeError, OverflowError, AttributeError, KeyError) as exc:
            unknown = True
            note = str(exc) if isinstance(exc, Review) else "Invalid event or timezone."
            reason_code = "unsupported_series" if isinstance(exc, Review) else "invalid_event"
            changes.append(
                Change(
                    "review",
                    str(group[0].get("SUMMARY", "(untitled)")),
                    uid,
                    None,
                    None,
                    None,
                    None,
                    note,
                    None,
                    reason_code,
                )
            )
            continue
        for slot in slots:
            actual = slot.start.date()
            if not slot.cancelled and actual in watch:
                busy.append(slot)
            if slot.override:
                dates = {actual, slot.original.astimezone(zone).date()}
                affected = sorted(dates.intersection(by_date))
            elif actual in by_date and "RRULE" in slot.event:
                affected = [actual]
            else:
                continue
            for day in affected:
                if len(changes) >= 5_000:
                    raise InputError(
                        "Too many changes. Split the date table into smaller batches."
                    )
                matched.add(day)
                if include_ics:
                    originals[len(changes)] = slot
                changes.append(propose(slot, by_date[day], embedded))
    blocked = conflicts(changes, busy) if any(c.action == "move" for c in changes) else {}
    for i, change in enumerate(changes):
        if change.action == "move" and (i in blocked or unknown):
            if i in blocked:
                reason_code, note = blocked[i]
            else:
                reason_code, note = (
                    "manual_review",
                    "Cannot verify availability due to unresolved calendar entries.",
                )
            changes[i] = replace(
                change,
                action="review",
                note=note,
                reason_code=reason_code,
            )
    for rule in rules:
        if rule.source not in matched:
            changes.append(
                Change(
                    "skip",
                    "",
                    "",
                    None,
                    None,
                    None,
                    None,
                    "No confirmed recurring start on this date.",
                    rule,
                )
            )
    return Plan(changes, render(changes, originals) if include_ics else None)
