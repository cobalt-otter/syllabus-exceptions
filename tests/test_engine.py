"""Synthetic examples of recurrence identity, campus dates and occupancy."""

from datetime import date
from zoneinfo import ZoneInfo

import pytest
from icalendar import Calendar

from syllabus_exceptions.engine import plan
from syllabus_exceptions.models import InputError, Rule

CAMPUS = ZoneInfo("Asia/Shanghai")
MON = date(2026, 5, 11)
SAT = date(2026, 5, 16)
MOVE = Rule(MON, SAT, "holiday")
CANCEL = Rule(MON, None, "holiday")
START = "DTSTART;TZID=Asia/Shanghai:20260504T080000"
WEEKLY = "RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=3"


def event(uid="one", start=START, repeat=WEEKLY, extra="", duration="PT1H"):
    return "\n".join(
        filter(
            None,
            (
                "BEGIN:VEVENT",
                f"UID:{uid}",
                start,
                f"DURATION:{duration}",
                repeat,
                extra,
                "END:VEVENT",
            ),
        )
    )


def calendar(*components):
    return (
        "BEGIN:VCALENDAR\nVERSION:2.0\n" + "\n".join(components) + "\nEND:VCALENDAR\n"
    ).encode()


def test_identity_privacy_and_sequence():
    result = plan(
        calendar(event(extra="SUMMARY:数学\nDESCRIPTION:private\nSEQUENCE:9")), [MOVE], CAMPUS
    )
    assert [c.action for c in result.changes] == ["move"]
    data = result.exceptions
    assert b"private" not in data and b"RRULE" not in data
    assert b"RECURRENCE-ID;TZID=Asia/Shanghai:20260511T080000" in data
    parsed = Calendar.from_ical(data)
    assert len(parsed.walk("VTIMEZONE")) == 1
    (moved,) = parsed.walk("VEVENT")
    assert moved["UID"] == "one" and moved["SUMMARY"] == "数学"
    assert moved["SEQUENCE"] == 10
    assert moved.decoded("DTSTART").date() == SAT
    assert moved.decoded("DTEND").hour == 9


def test_campus_date_crosses_utc_midnight():
    start = "DTSTART:20260503T230000Z"
    repeat = "RRULE:FREQ=WEEKLY;UNTIL=20260510T230000Z"
    data = calendar(event(start=start, repeat=repeat))
    moved = plan(data, [MOVE], CAMPUS)
    assert b"RECURRENCE-ID:20260510T230000Z" in moved.exceptions
    assert b"DTSTART:20260515T230000Z" in moved.exceptions
    cancelled = plan(data, [CANCEL], CAMPUS)
    assert b"STATUS:CANCELLED" in cancelled.exceptions
    assert b"DTSTART:20260510T230000Z" in cancelled.exceptions


@pytest.mark.parametrize(
    "extra",
    [
        "EXDATE;TZID=Asia/Shanghai:20260504T080000,20260511T080000",
        "EXDATE:20260511T000000Z\nEXDATE:20260518T000000Z",
    ],
)
def test_excluded_starts_are_never_recreated(extra):
    result = plan(calendar(event(extra=extra)), [MOVE], CAMPUS)
    assert [c.action for c in result.changes] == ["skip"]
    assert result.exceptions is None


def test_interval_and_count():
    data = calendar(event(repeat="RRULE:FREQ=DAILY;INTERVAL=7;COUNT=2"))
    rules = [CANCEL, Rule(date(2026, 5, 18), None, "")]
    assert [c.action for c in plan(data, rules, CAMPUS).changes] == ["cancel", "skip"]


@pytest.mark.parametrize(
    "at,action",
    [
        ("20260516T010000Z", "move"),
        ("20260516T005959Z", "review"),
        ("20260515T233000Z", "review"),
        ("20260515T230000Z", "move"),
    ],
)
def test_half_open_busy_intervals(at, action):
    data = calendar(event(), event("other", "DTSTART:" + at, ""))
    result = plan(data, [MOVE], CAMPUS)
    assert result.changes[0].action == action
    assert bool(result.exceptions) == (action == "move")


def test_overlapping_proposals_and_shorter_unrelated_move():
    data = calendar(
        event(duration="PT2H"), event("two"), event("three", START.replace("080000", "100000"))
    )
    result = plan(data, [MOVE], CAMPUS)
    assert [c.action for c in result.changes] == ["review", "review", "move"]
    assert b"UID:three" in result.exceptions and b"UID:one" not in result.exceptions


def test_override_blocks_original_and_occupies_actual_start():
    actual = event(
        "one",
        "DTSTART:20260516T000000Z",
        "",
        "RECURRENCE-ID;TZID=Asia/Shanghai:20260511T080000",
    )
    data = calendar(event(), actual, event("two"))
    result = plan(data, [MOVE], CAMPUS)
    assert [c.action for c in result.changes] == ["review", "review"]
    assert result.exceptions is None


@pytest.mark.parametrize(
    "item",
    [
        event("two", "DTSTART;VALUE=DATE:20260504"),
        event("two", "DTSTART:20260504T080000"),
        event("two", "DTSTART;TZID=College/Local:20260504T080000"),
        event("two", extra="RDATE:20260516T000000Z"),
        event("two", extra="ATTENDEE:mailto:synthetic@example.org"),
        event("two", repeat="RRULE:FREQ=SECONDLY"),
        event("two", repeat="RRULE:FREQ=DAILY;INTERVAL=0"),
        event("two", repeat="RRULE:FREQ=DAILY;BYSECOND=0,1"),
        event("two", start=START.replace("2026", "2001")),
    ],
)
def test_unknown_occupancy_blocks_move_but_allows_separate_cancel(item):
    data = calendar(event(), item)
    assert plan(data, [MOVE], CAMPUS).exceptions is None
    cancelled = plan(data, [CANCEL], CAMPUS)
    assert b"UID:one" in cancelled.exceptions and b"UID:two" not in cancelled.exceptions


def test_duplicate_masters():
    assert plan(calendar(event(), event()), [CANCEL], CAMPUS).exceptions is None


@pytest.mark.parametrize(
    "source,target,hour",
    [
        (date(2026, 3, 1), date(2026, 3, 8), "023000"),
        (date(2026, 10, 25), date(2026, 11, 1), "013000"),
    ],
)
def test_makeup_gap_or_fold(source, target, hour):
    start = f"DTSTART;TZID=America/New_York:{source:%Y%m%d}T{hour}"
    data = calendar(event(start=start, repeat="RRULE:FREQ=WEEKLY;COUNT=1"))
    result = plan(data, [Rule(source, target, "")], ZoneInfo("America/New_York"))
    assert result.changes[0].action == "review"
    assert result.exceptions is None


def test_conflicting_embedded_zone():
    embedded = """BEGIN:VTIMEZONE
TZID:Asia/Shanghai
BEGIN:STANDARD
DTSTART:20200101T000000
TZOFFSETFROM:+0700
TZOFFSETTO:+0700
END:STANDARD
END:VTIMEZONE"""
    assert plan(calendar(embedded, event()), [CANCEL], CAMPUS).exceptions is None


@pytest.mark.parametrize("data", [b"", b"abc", calendar(), b"\xff", calendar(event()) * 2])
def test_invalid_calendar(data):
    with pytest.raises(InputError):
        plan(data, [CANCEL], CAMPUS)


@pytest.mark.parametrize(
    "repeat",
    [
        "RRULE:FREQ=WEEKLY;BYDAY=MO;garbage",
        "RRULE:FREQ=WEEKLY;COUNT=3;COUNT=4",
        "RRULE:FREQ=WEEKLY;COUNT=",
    ],
)
def test_reject_ambiguous_rule_before_normalization(repeat):
    with pytest.raises(InputError):
        plan(calendar(event(repeat=repeat)), [CANCEL], CAMPUS)


def test_reject_explosive_timezone_before_parsing():
    definition = """BEGIN:VTIMEZONE
TZID:College/Local
BEGIN:DAYLIGHT
RRULE:FREQ=SECONDLY
END:DAYLIGHT
END:VTIMEZONE"""
    with pytest.raises(InputError):
        plan(calendar(definition, event()), [MOVE], CAMPUS)


def test_cancelled_override_on_actual_date():
    actual = event(
        "one",
        "DTSTART:20260511T000000Z",
        "",
        "RECURRENCE-ID;TZID=Asia/Shanghai:20260504T080000\nSTATUS:CANCELLED",
    )
    data = calendar(event(repeat="RRULE:FREQ=WEEKLY;COUNT=1"), actual)
    result = plan(data, [CANCEL], CAMPUS)
    assert [c.action for c in result.changes] == ["review"]
    assert result.exceptions is None


def test_event_zone_end_fold_on_makeup():
    data = calendar(
        event(
            start="DTSTART;TZID=America/New_York:20261025T003000",
            repeat="RRULE:FREQ=WEEKLY;COUNT=1",
        )
    )
    rule = Rule(date(2026, 10, 25), date(2026, 11, 1), "")
    result = plan(data, [rule], ZoneInfo("UTC"))
    assert result.changes[0].action == "review"
    assert result.exceptions is None


def test_reviews_identify_busy_lecture_in_campus_time():
    busy = event("busy", "DTSTART:20260516T003000Z", "", "SUMMARY:Other class")
    result = plan(calendar(event(), busy), [MOVE], CAMPUS)
    (change,) = result.changes
    assert "Other class" in change.note
    assert "2026-05-16 08:30" in change.note and "09:30" in change.note


def test_reviews_identify_other_proposal():
    result = plan(
        calendar(event(extra="SUMMARY:Class A"), event("other", extra="SUMMARY:Class B")),
        [MOVE],
        CAMPUS,
    )
    first, second = result.changes
    assert "Class B" in first.note and "Class A" in second.note


def test_utc_series_keeps_campus_hour_across_spring_shift():
    data = calendar(event(start="DTSTART:20260302T140000Z", repeat="RRULE:FREQ=WEEKLY;COUNT=1"))
    rule = Rule(date(2026, 3, 2), date(2026, 3, 15), "makeup")
    result = plan(data, [rule], ZoneInfo("America/New_York"))
    (move,) = result.changes
    assert move.start.hour == move.new_start.hour == 9
    assert b"RECURRENCE-ID:20260302T140000Z" in result.exceptions
    assert b"DTSTART:20260315T130000Z" in result.exceptions
    assert b"DTEND:20260315T140000Z" in result.exceptions


def test_two_different_source_days_cannot_claim_the_same_slot():
    data = calendar(event())
    other = Rule(date(2026, 5, 18), SAT, "")
    result = plan(data, [MOVE, other], CAMPUS)
    assert [c.action for c in result.changes] == ["review", "review"]
    assert result.exceptions is None


def test_overridden_date_is_occupied_even_if_its_original_is_outside_the_mapping():
    data = calendar(
        event(),
        event("other", repeat="RRULE:FREQ=WEEKLY;COUNT=1"),
        event("other", "DTSTART:20260516T003000Z", "", "RECURRENCE-ID:20260504T000000Z"),
    )
    result = plan(data, [MOVE], CAMPUS)
    assert result.exceptions is None
    assert "Overlaps existing event" in result.changes[0].note
