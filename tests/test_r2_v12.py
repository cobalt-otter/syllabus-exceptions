"""Tests for review reason codes, --csv bundles and non-OSError rollback."""

import csv
import io
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from syllabus_exceptions import engine
from syllabus_exceptions.cli import main, write_bundle
from syllabus_exceptions.models import Change, Rule
from syllabus_exceptions.report import CSV_HEADER, render_changes_csv

ROOT = Path(__file__).resolve().parents[1]
ICS = ROOT / "examples/term.ics"
RULES = ROOT / "examples/dates.csv"
CLASH = ROOT / "examples/collision.csv"
CAMPUS = ZoneInfo("Asia/Shanghai")
MONDAY = date(2026, 5, 11)
SATURDAY = date(2026, 5, 16)
MOVE = Rule(MONDAY, SATURDAY, "holiday")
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


def parse_csv_bytes(raw):
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text, newline="")))


def test_reason_code_existing_override():
    override = event(
        "one",
        "DTSTART;TZID=Asia/Shanghai:20260511T100000",
        "",
        "RECURRENCE-ID;TZID=Asia/Shanghai:20260511T080000",
    )
    result = engine.plan(calendar(override, event()), [MOVE], CAMPUS)
    assert [c.action for c in result.changes] == ["review"]
    assert result.changes[0].reason_code == "existing_override"


def test_reason_code_existing_cancellation():
    cancelled = event(
        "one",
        "DTSTART;TZID=Asia/Shanghai:20260511T080000",
        "",
        "RECURRENCE-ID;TZID=Asia/Shanghai:20260511T080000\nSTATUS:CANCELLED",
    )
    result = engine.plan(calendar(cancelled, event()), [MOVE], CAMPUS)
    assert [c.action for c in result.changes] == ["review"]
    assert result.changes[0].reason_code == "existing_cancellation"


def test_reason_code_dst_or_time_review():
    zone = ZoneInfo("America/New_York")
    source, target = date(2026, 3, 1), date(2026, 3, 8)
    start = "DTSTART;TZID=America/New_York:20260301T023000"
    data = calendar(event(start=start, repeat="RRULE:FREQ=WEEKLY;COUNT=1"))
    result = engine.plan(data, [Rule(source, target, "")], zone)
    (change,) = result.changes
    assert change.action == "review"
    assert change.reason_code == "dst_or_time_review"


def test_reason_code_unsupported_series_and_skip_empty():
    all_day = event("two", "DTSTART;VALUE=DATE:20260504")
    rule = Rule(date(2026, 5, 4), None, "holiday")
    result = engine.plan(calendar(all_day), [rule], CAMPUS)
    reviews = [c for c in result.changes if c.action == "review"]
    skips = [c for c in result.changes if c.action == "skip"]
    assert len(reviews) == 1 and reviews[0].reason_code == "unsupported_series"
    assert len(skips) == 1 and skips[0].reason_code == ""


def test_reason_code_invalid_event_for_non_review_exception(monkeypatch):
    def broken_expand(*args, **kwargs):
        raise ValueError("synthetic non-Review failure")

    monkeypatch.setattr(engine, "expand", broken_expand)
    result = engine.plan(calendar(event()), [MOVE], CAMPUS)
    reviews = [c for c in result.changes if c.action == "review"]
    assert len(reviews) == 1
    assert reviews[0].reason_code == "invalid_event"
    assert reviews[0].note == "Invalid event or timezone."


def test_reason_code_conflict_busy():
    busy = event("busy", "DTSTART:20260516T003000Z", "", "SUMMARY:Other class")
    result = engine.plan(calendar(event(), busy), [MOVE], CAMPUS)
    (change,) = result.changes
    assert change.action == "review"
    assert change.reason_code == "conflict_busy"
    assert "Overlaps existing event" in change.note
    assert result.exceptions is None


def test_reason_code_conflict_proposal():
    data = calendar(event("a"), event("b"))
    result = engine.plan(data, [MOVE], CAMPUS)
    assert [c.action for c in result.changes] == ["review", "review"]
    assert [c.reason_code for c in result.changes] == [
        "conflict_proposal",
        "conflict_proposal",
    ]


def test_reason_code_manual_review_when_occupancy_unresolved():
    floating = event("two", "DTSTART:20260504T080000")
    result = engine.plan(calendar(event(), floating), [MOVE], CAMPUS)
    by_uid = {c.uid: c.reason_code for c in result.changes if c.action == "review"}
    assert by_uid["one"] == "manual_review"
    assert by_uid["two"] == "unsupported_series"


def test_reason_code_empty_for_move_cancel_and_skip():
    rules = [
        Rule(date(2026, 9, 14), date(2026, 9, 12), "makeup"),
        Rule(date(2026, 9, 21), None, "closure"),
        Rule(date(2026, 9, 28), None, "excluded"),
    ]
    result = engine.plan(ICS.read_bytes(), rules, CAMPUS)
    counts = {action: 0 for action in ("move", "cancel", "skip")}
    for change in result.changes:
        counts[change.action] += 1
        assert change.reason_code == ""
    assert counts == {"move": 1, "cancel": 2, "skip": 1}


def test_reason_code_invariant_and_positional_compatibility():
    item = Change("cancel", "title", "uid", None, None, None, None, "note", None)
    assert item.reason_code == ""
    rules = [Rule(date(2026, 9, 14), date(2026, 9, 12), "makeup")]
    results = [
        engine.plan(ICS.read_bytes(), rules, CAMPUS),
        engine.plan(calendar(event(), event("busy", "DTSTART:20260516T003000Z", "")),
                    [MOVE], CAMPUS),
    ]
    for result in results:
        for change in result.changes:
            assert bool(change.reason_code) == (change.action == "review")


def test_changes_json_has_reason_code_and_all_original_keys(tmp_path):
    plain_out = tmp_path / "plain"
    assert main([str(ICS), str(RULES), "--zone", "Asia/Shanghai", "--out",
                 str(plain_out)]) == 0
    import json

    plain = json.loads((plain_out / "changes.json").read_text(encoding="utf-8"))
    expected_keys = {
        "action", "title", "uid", "start", "end",
        "new_start", "new_end", "note", "rule", "reason_code",
    }
    assert plain["changes"]
    for row in plain["changes"]:
        assert set(row) == expected_keys
        assert row["reason_code"] == ""

    clash_out = tmp_path / "clash"
    assert main([str(ICS), str(CLASH), "--zone", "Asia/Shanghai", "--out",
                 str(clash_out)]) == 1
    clash = json.loads((clash_out / "changes.json").read_text(encoding="utf-8"))
    reviews = [row for row in clash["changes"] if row["action"] == "review"]
    assert reviews and all(row["reason_code"] == "conflict_busy" for row in reviews)


def test_csv_not_written_by_default(tmp_path):
    out = tmp_path / "default"
    code = main([str(ICS), str(RULES), "--zone", "Asia/Shanghai", "--out",
                 str(out), "--emit"])
    assert code == 0
    assert {p.name for p in out.iterdir()} == {
        "index.html", "changes.json", "exceptions.ics",
    }


def test_cli_csv_writes_bom_header_and_rows(tmp_path):
    out = tmp_path / "csv-bundle"
    code = main([str(ICS), str(RULES), "--zone", "Asia/Shanghai", "--out",
                 str(out), "--csv", "--markdown"])
    assert code == 0
    raw = (out / "changes.csv").read_bytes()
    rows = parse_csv_bytes(raw)
    assert rows[0] == [
        "uid", "source_date", "action", "start", "end",
        "new_start", "new_end", "reason", "note",
    ]
    assert CSV_HEADER == rows[0]
    assert len(rows) - 1 == len(engine.plan(
        ICS.read_bytes(), [
            Rule(date(2026, 9, 14), date(2026, 9, 12), ""),
            Rule(date(2026, 9, 21), None, ""),
            Rule(date(2026, 9, 28), None, ""),
        ], CAMPUS,
    ).changes)
    assert (out / "summary.md").is_file()
    assert (out / "changes.csv").read_bytes() == raw


def test_review_with_csv_markdown_emit_still_has_no_ics(tmp_path):
    out = tmp_path / "collision-review"
    code = main([str(ICS), str(CLASH), "--zone", "Asia/Shanghai", "--out",
                 str(out), "--csv", "--markdown", "--emit"])
    assert code == 1
    assert not (out / "exceptions.ics").exists()
    assert (out / "changes.csv").is_file()
    assert (out / "summary.md").is_file()
    assert (out / "index.html").is_file()


def test_csv_does_not_change_stdout_or_exit_status(tmp_path, capsys):
    plain_code = main([str(ICS), str(RULES), "--zone", "Asia/Shanghai", "--out",
                       str(tmp_path / "plain"), "--emit"])
    plain_out = capsys.readouterr().out.splitlines()
    csv_code = main([str(ICS), str(RULES), "--zone", "Asia/Shanghai", "--out",
                     str(tmp_path / "csv"), "--emit", "--csv"])
    csv_out = capsys.readouterr().out.splitlines()
    assert csv_code == plain_code == 0
    assert csv_out[0] == plain_out[0]
    assert len(csv_out) == len(plain_out)
    assert (tmp_path / "csv/exceptions.ics").is_file()


def test_render_changes_csv_formula_injection_and_control_cleanup():
    rule = Rule(date(2026, 9, 14), date(2026, 9, 12), "  =HYPERLINK(1)")
    items = [
        Change("move", "t", "=cmd", None, None, None, None,
               "a\x00b\x07c\r\nd\u200be", rule),
        Change("review", "t", "  +uid", None, None, None, None, "\t@note", None),
        Change("review", "t", "-uid", None, None, None, None, "plain text", None),
    ]
    raw = render_changes_csv(items)
    rows = parse_csv_bytes(raw)
    assert len(rows) == 4
    assert rows[1][0].startswith("'")
    assert rows[1][7].startswith("'") and rows[1][7].endswith("=HYPERLINK(1)")
    assert rows[1][8] == "abcde"
    assert rows[2][0].startswith("'") and rows[2][8].startswith("'")
    assert rows[3][0].startswith("'")
    assert rows[3][8] == "plain text"
    for row in rows:
        for cell in row:
            assert all(unicodedata.category(ch) not in {"Cc", "Cf"} for ch in cell)
    assert raw.replace(b"\r\n", b"").find(b"\n") == -1
    assert raw.endswith(b"\r\n")


def test_render_changes_csv_iso_dates_and_fallbacks():
    start = datetime(2026, 9, 14, 9, 0, tzinfo=CAMPUS)
    end = datetime(2026, 9, 14, 10, 30, tzinfo=CAMPUS)
    rule = Rule(date(2026, 9, 14), date(2026, 9, 12), "makeup")
    rows = parse_csv_bytes(render_changes_csv([
        Change("move", "t", "u1", start, end, start, end, "", rule),
        Change("review", "t", "u2", None, None, None, None, "review note", rule),
        Change("review", "t", "u3", None, None, None, None, "no rule", None),
    ]))
    assert rows[1][1] == "2026-09-14"
    assert rows[1][3] == start.isoformat()
    assert rows[1][6] == end.isoformat()
    assert rows[1][7] == "makeup"
    assert rows[2][1] == "2026-09-14"
    assert rows[2][3] == "2026-09-14"
    assert rows[2][5] == "2026-09-12"
    assert rows[3][1] == rows[3][3] and rows[3][5] == ""


def test_write_bundle_rolls_back_on_non_oserror_and_can_retry(tmp_path, monkeypatch):
    out = tmp_path / "report"
    files = {"index.html": b"report", "changes.json": b"{}", "changes.csv": b"csv"}
    original = Path.open

    @contextmanager
    def fail_on_second(path, mode):
        with original(path, mode) as stream:
            yield stream
            if path.name == "changes.json":
                raise TypeError("injected non-OSError failure")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail_on_second)
        with pytest.raises(TypeError, match="injected non-OSError failure"):
            write_bundle(out, files)
    assert not out.exists()
    write_bundle(out, files)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == files
