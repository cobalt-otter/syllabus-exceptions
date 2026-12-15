"""Expand a deliberately small, bounded subset of RFC 5545."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import islice
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import DAILY, WEEKLY, rrule
from icalendar import Event

UTC = timezone.utc
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
MAX_DURATION = timedelta(days=7)


class Review(ValueError):
    """A series cannot be interpreted without a user decision."""


@dataclass(frozen=True)
class Slot:
    event: Event
    original: datetime
    start: datetime
    end: datetime
    override: bool = False
    cancelled: bool = False


def definite(value: datetime) -> datetime:
    if value.replace(fold=0).utcoffset() != value.replace(fold=1).utcoffset():
        raise Review("Ambiguous or nonexistent local time (clock change).")
    return value


def timestamp(prop, embedded, params=None):
    value = prop.dt
    params = prop.params if params is None else params
    name = params.get("TZID")
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise Review("All-day, floating or unknown timezone.")
    if not name:
        if value.utcoffset() != timedelta(0):
            raise Review("Expected UTC or a named timezone.")
        return value.astimezone(UTC)
    try:
        zone = ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError):
        raise Review("Unknown IANA timezone.") from None
    return check_zone(value.replace(tzinfo=zone), embedded)


def check_zone(value, embedded):
    definite(value)
    name = getattr(value.tzinfo, "key", None)
    if name in embedded:
        local = embedded[name]
        if local is None or value.replace(tzinfo=local).utcoffset() != value.utcoffset():
            raise Review("Unsupported or conflicting embedded timezone.")
    return value


def status(event):
    return str(event.get("STATUS", "CONFIRMED")).upper()


def validate(event):
    if event.errors or any(
        isinstance(event.get(key), list)
        for key in (
            "UID",
            "SUMMARY",
            "DTSTART",
            "DTEND",
            "DURATION",
            "RRULE",
            "RECURRENCE-ID",
            "SEQUENCE",
            "STATUS",
        )
    ):
        raise Review("Malformed or duplicate event properties.")
    if any(k in event for k in ("ORGANIZER", "ATTENDEE", "REQUEST-STATUS")):
        raise Review("Scheduling or invitation data present.")
    if any(k in event for k in ("RDATE", "EXRULE")):
        raise Review("Additional recurrence dates or exclusion rules.")
    if status(event) not in ("CONFIRMED", "TENTATIVE", "CANCELLED"):
        raise Review("Unknown event status.")
    if not 0 <= int(event.get("SEQUENCE", 0)) < 2147483647:
        raise Review("Invalid sequence number.")


def period(event, embedded):
    if "DTSTART" not in event or ("DTEND" in event) == ("DURATION" in event):
        raise Review("Need DTSTART and exactly one of DTEND or DURATION.")
    start = timestamp(event["DTSTART"], embedded)
    if "DTEND" in event:
        end = timestamp(event["DTEND"], embedded)
        duration = end.astimezone(UTC) - start.astimezone(UTC)
    else:
        duration = event.decoded("DURATION")
        if duration >= timedelta(days=1):
            raise Review("Nominal day or week duration.")
    if not timedelta() < duration <= MAX_DURATION:
        raise Review("Invalid duration or event longer than seven days.")
    return start, duration


def starts(first, rule, through):
    if not set(rule) <= {"FREQ", "COUNT", "UNTIL", "INTERVAL", "BYDAY", "WKST"}:
        raise Review("Unsupported RRULE field.")
    if any(len(values) != 1 for key, values in rule.items() if key != "BYDAY"):
        raise Review("Expected single RRULE values.")
    freq = {"DAILY": DAILY, "WEEKLY": WEEKLY}.get(rule.get("FREQ", [None])[0])
    weekdays = rule.get("BYDAY", [])
    wkst = rule.get("WKST", ["MO"])[0]
    if freq is None or wkst not in DAYS or any(day not in DAYS for day in weekdays):
        raise Review("Need DAILY or WEEKLY with plain weekdays.")
    if weekdays and DAYS[first.weekday()] not in weekdays:
        raise Review("DTSTART does not match BYDAY.")
    interval = rule.get("INTERVAL", [1])[0]
    count = rule.get("COUNT", [None])[0]
    until = rule.get("UNTIL", [None])[0]
    if not 1 <= interval <= 366 or (count is not None and not 1 <= count <= 2147483647):
        raise Review("Invalid count or unsupported interval.")
    if until is not None and (
        count is not None
        or not isinstance(until, datetime)
        or until.tzinfo is None
        or until < first
    ):
        raise Review("Need UTC UNTIL on or after DTSTART and no COUNT.")
    # Stop inside dateutil, even if the user supplies an unbounded rule.
    limit = datetime.combine(through, datetime.max.time(), UTC)
    if first > limit:
        return ()
    if limit - first > timedelta(days=3660):
        raise Review("Recurrence scan exceeds ten years.")
    instances = rrule(
        freq,
        dtstart=first,
        interval=interval,
        until=min(limit, until or limit),
        wkst=DAYS.index(wkst),
        byweekday=[DAYS.index(day) for day in weekdays] or None,
    )
    return islice(instances, count)


def expand(events, campus, through: date, embedded, budget):
    masters = [event for event in events if "RECURRENCE-ID" not in event]
    if len(masters) != 1:
        raise Review("Missing master or duplicate UID.")
    master = masters[0]
    for event in events:
        validate(event)
    if status(master) == "CANCELLED":
        raise Review("Master already cancelled.")
    first, duration = period(master, embedded)
    if "RRULE" not in master:
        if len(events) > 1 or "EXDATE" in master:
            raise Review("Exceptions without a recurrence rule.")
        yield make_slot(master, first, first, duration, campus, embedded)
        return

    excluded = set()
    exdates = master.get("EXDATE", [])
    for group in exdates if isinstance(exdates, list) else [exdates]:
        for item in group.dts:
            excluded.add(timestamp(item, embedded, group.params).astimezone(UTC))
    overrides = {}
    for event in events:
        if event is master:
            continue
        rid = event["RECURRENCE-ID"]
        if "RANGE" in rid.params or "RRULE" in event or "EXDATE" in event:
            raise Review("Unsupported exception range or recurring override.")
        original = timestamp(rid, embedded)
        key = original.astimezone(UTC)
        if key in overrides or key in excluded:
            raise Review("Duplicate or excluded override.")
        overrides[key] = event
        cancelled = status(event) == "CANCELLED"
        if cancelled:
            actual = timestamp(event["DTSTART"], embedded) if "DTSTART" in event else original
            length = duration
        else:
            actual, length = period(event, embedded)
        yield make_slot(event, original, actual, length, campus, embedded, True, cancelled)

    for original in starts(first, master["RRULE"], through):
        if next(budget, None) is None:
            raise Review("Calendar exceeds 100,000 instances.")
        check_zone(original, embedded)
        key = original.astimezone(UTC)
        if key in excluded:
            continue
        if overrides.pop(key, None) is None:
            yield make_slot(master, original, original, duration, campus, embedded)
    if any(key.date() <= through for key in overrides):
        raise Review("Override does not match a recurrence.")


def make_slot(
    event, original, actual, duration, campus, embedded, override=False, cancelled=False
):
    start = definite(actual.astimezone(campus))
    finish = actual.astimezone(UTC) + duration
    check_zone(finish.astimezone(actual.tzinfo), embedded)
    end = definite(finish.astimezone(campus))
    return Slot(event, original, start, end, override, cancelled)
