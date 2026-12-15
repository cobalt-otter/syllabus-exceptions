"""Exercise calendar identity and timezone handling with synthetic events."""

from datetime import date
from zoneinfo import ZoneInfo

import pytest
from icalendar import Calendar

from syllabus_exceptions.engine import plan
from syllabus_exceptions.models import InputError, Rule

CAMPUS = ZoneInfo("America/New_York")
MONDAY = date(2026, 5, 11)
CANCEL = Rule(MONDAY, None, "")
MASTER = """BEGIN:VEVENT
UID:session@example.test
DTSTART;TZID=America/New_York:20260504T090000
DURATION:PT1H
RRULE:FREQ=WEEKLY;COUNT=3
END:VEVENT"""


def calendar(*components):
    return (
        "BEGIN:VCALENDAR\nVERSION:2.0\n" + "\n".join(components) + "\nEND:VCALENDAR\n"
    ).encode()


def test_duplicate_uid_cannot_hide_an_override_from_its_series():
    override = """BEGIN:VEVENT
UID:session@example.test
UID:session@example.test
RECURRENCE-ID;TZID=America/New_York:20260511T090000
DTSTART;TZID=America/New_York:20260511T100000
DURATION:PT1H
END:VEVENT"""
    with pytest.raises(InputError, match="UID"):
        plan(calendar(MASTER, override), [CANCEL], CAMPUS)


def test_mixed_case_tentative_status_is_preserved_on_move():
    master = MASTER.replace("END:VEVENT", "STATUS:Tentative\nEND:VEVENT")
    result = plan(calendar(master), [Rule(MONDAY, date(2026, 5, 16), "")], CAMPUS)
    assert [row.action for row in result.changes] == ["move"]
    (event,) = Calendar.from_ical(result.exceptions).walk("VEVENT")
    assert event["STATUS"] == "TENTATIVE"


def test_lowercase_cancelled_override_frees_the_makeup_time():
    override = """BEGIN:VEVENT
UID:session@example.test
RECURRENCE-ID;TZID=America/New_York:20260518T090000
STATUS:cancelled
END:VEVENT"""
    result = plan(calendar(MASTER, override), [Rule(MONDAY, date(2026, 5, 18), "")], CAMPUS)
    assert [row.action for row in result.changes] == ["move"]
    (event,) = Calendar.from_ical(result.exceptions).walk("VEVENT")
    assert event.decoded("DTSTART").date() == date(2026, 5, 18)
    assert event.decoded("RECURRENCE-ID").date() == MONDAY


ZONE = """BEGIN:VTIMEZONE
TZID:America/New_York
BEGIN:STANDARD
DTSTART:20071104T020000
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
RRULE:FREQ=YEARLY;INTERVAL=1;BYMONTH=11;BYDAY=1SU
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:20070311T020000
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
RRULE:FREQ=YEARLY;INTERVAL=1;BYMONTH=3;BYDAY=2SU
END:DAYLIGHT
END:VTIMEZONE"""


def test_explicit_annual_interval_in_embedded_timezone_checks_offsets():
    move = Rule(MONDAY, date(2026, 12, 12), "")
    result = plan(calendar(ZONE, MASTER), [move], CAMPUS)
    (change,) = result.changes
    assert change.action == "move"
    assert change.start.isoformat() == "2026-05-11T09:00:00-04:00"
    assert change.new_start.isoformat() == "2026-12-12T09:00:00-05:00"

    mismatch = ZONE.replace("TZOFFSETTO:-0500", "TZOFFSETTO:-0600")
    result = plan(calendar(mismatch, MASTER), [move], CAMPUS)
    assert result.exceptions is None
    assert any(row.action == "review" for row in result.changes)


def test_nonannual_timezone_interval_stays_unsupported():
    irregular = ZONE.replace("INTERVAL=1", "INTERVAL=2")
    with pytest.raises(InputError, match="timezone"):
        plan(calendar(irregular, MASTER), [CANCEL], CAMPUS)
