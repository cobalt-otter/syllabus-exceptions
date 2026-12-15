"""Cost and correctness checks for preview planning and busy intervals."""

from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from syllabus_exceptions import engine
from syllabus_exceptions.cli import main
from syllabus_exceptions.models import Rule

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
ZONE = ZoneInfo("Asia/Shanghai")
SAMPLE = (EXAMPLES / "term.ics").read_bytes()
HOLIDAY = Rule(date(2026, 9, 14), None, "")


def test_preview_never_serializes_a_calendar(monkeypatch, tmp_path):
    def unexpected(*args):
        raise AssertionError("preview tried to generate a calendar")

    monkeypatch.setattr(engine, "render", unexpected)
    args = [
        str(EXAMPLES / "term.ics"),
        str(EXAMPLES / "dates.csv"),
        "--zone",
        ZONE.key,
        "--out",
        str(tmp_path / "report"),
    ]
    assert main(args) == 0


def test_cancellation_only_builds_no_busy_index(monkeypatch):
    def unexpected(*args):
        raise AssertionError("no proposed moves to check")

    monkeypatch.setattr(engine, "conflicts", unexpected)
    result = engine.plan(SAMPLE, [HOLIDAY], ZONE)
    assert b"STATUS:CANCELLED" in result.exceptions


def test_only_relevant_busy_slots_are_indexed(monkeypatch):
    seen = []
    find_conflicts = engine.conflicts

    def capture(changes, busy):
        seen.extend(busy)
        return find_conflicts(changes, busy)

    monkeypatch.setattr(engine, "conflicts", capture)
    move = Rule(date(2026, 11, 2), date(2026, 10, 31), "Saturday")
    result = engine.plan(SAMPLE, [move], ZONE)
    assert any(c.action == "move" for c in result.changes)
    assert seen and not any(slot.start.month == 9 for slot in seen)
