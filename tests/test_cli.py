"""Drive the real CLI on synthetic files. Never read a user's calendar."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from icalendar import Calendar

from syllabus_exceptions.cli import write_bundle

ROOT = Path(__file__).resolve().parents[1]
ICS = ROOT / "examples/term.ics"
RULES = ROOT / "examples/dates.csv"
CLASH = ROOT / "examples/collision.csv"


def run(out, calendar=ICS, csv=RULES, zone="Asia/Shanghai", emit=True):
    command = [
        sys.executable,
        "-m",
        "syllabus_exceptions",
        str(calendar),
        str(csv),
        "--zone",
        zone,
        "--out",
        str(out),
    ]
    if emit:
        command.append("--emit")
    completed = subprocess.run(
        command,
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        timeout=15,
    )
    assert "Traceback" not in completed.stderr, completed.stderr
    return completed


def read(out):
    return json.loads((out / "changes.json").read_text(encoding="utf-8"))


def test_preview_has_no_calendar_and_no_external_resources(tmp_path):
    out = tmp_path / "local report 课表"
    before = ICS.read_bytes(), RULES.read_bytes()
    result = run(out, emit=False)
    assert result.returncode == 0, result.stderr
    assert "move: 1  cancel: 2  review: 0  skip: 1" in result.stdout
    assert before == (ICS.read_bytes(), RULES.read_bytes())
    assert {p.name for p in out.iterdir()} == {"index.html", "changes.json"}
    assert read(out)["exported"] is False
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "课表例外单" in html and "UTC+08:00" in html
    assert "default-src 'none'" in html
    assert all(token not in html for token in ("<script", " src=", " href=", "url("))


@pytest.mark.parametrize("fold", [b"\r\n ", b"\r\n\t"])
def test_fold_inside_utf8_character_preserves_course_name(tmp_path, fold):
    source = tmp_path / "folded.ics"
    char = "彩".encode()
    data = ICS.read_bytes().replace(char, char[:1] + fold + char[1:])
    source.write_bytes(data)
    out = tmp_path / "result"
    result = run(out, source)
    assert result.returncode == 0, result.stderr
    assert source.read_bytes() == data
    assert any(c["title"] == "Color studio · 色彩课" for c in read(out)["changes"])
    events = Calendar.from_ical((out / "exceptions.ics").read_bytes()).walk("VEVENT")
    assert sum(e["SUMMARY"] == "Color studio · 色彩课" for e in events) == 2


@pytest.mark.parametrize("dates,code", [(RULES, 0), (CLASH, 1)])
def test_ascii_stdout_keeps_exit_status_and_actual_output_path(
    tmp_path, monkeypatch, dates, code
):
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    out = tmp_path / "课表"
    result = run(out, csv=dates)
    assert result.returncode == code
    assert result.stderr == ""
    assert r"\u8bfe\u8868" in result.stdout and "index.html" in result.stdout
    assert (out / "index.html").is_file()
    assert (out / "exceptions.ics").is_file() == (code == 0)
    assert read(out)["exported"] == (code == 0)


def test_emitted_ics_round_trips_as_detached_events(tmp_path):
    out = tmp_path / "output"
    assert run(out).returncode == 0
    body = (out / "exceptions.ics").read_bytes()
    assert b"\n" not in body.replace(b"\r\n", b"")
    assert all(len(line) <= 75 for line in body.splitlines())
    events = Calendar.from_ical(body).walk("VEVENT")
    assert len(events) == 3
    assert all("RECURRENCE-ID" in e and "RRULE" not in e for e in events)
    assert len({(e["UID"], e.decoded("RECURRENCE-ID")) for e in events}) == 3
    assert sum(e.get("STATUS") == "CANCELLED" for e in events) == 2
    assert b"RECURRENCE-ID:20260920T233000Z" in body
    assert b"RECURRENCE-ID;TZID=Asia/Shanghai:20260914T090000" in body
    assert b"DTSTART;TZID=Asia/Shanghai:20260912T090000" in body
    assert b"20260928" not in body
    assert read(out)["exported"] is True


def test_busy_appointment_prevents_export(tmp_path):
    out = tmp_path / "collision"
    assert run(out, csv=CLASH).returncode == 1
    assert not (out / "exceptions.ics").exists()
    (change,) = read(out)["changes"]
    assert change["action"] == "review" and "Visiting seminar" in change["note"]
    assert "2026-09-19 10:00" in change["note"]


def test_safe_subset_even_if_other_proposal_conflicts(tmp_path):
    csv = tmp_path / "mixed.csv"
    csv.write_bytes(CLASH.read_bytes() + b"2026-09-21,,Other date\n")
    out = tmp_path / "mixed"
    assert run(out, csv=csv).returncode == 1
    data = (out / "exceptions.ics").read_bytes()
    assert b"20260914" not in data and data.count(b"STATUS:CANCELLED") == 2


def test_privacy_and_escaping(tmp_path):
    path = tmp_path / "private.ics"
    path.write_text(
        ICS.read_text(encoding="utf-8")
        .replace(
            "LOCATION:Studio 3",
            "DESCRIPTION:private memo\nURL:https://example.invalid/secret\n"
            "BEGIN:VALARM\nTRIGGER:-PT10M\nACTION:DISPLAY\nDESCRIPTION:private alarm\nEND:VALARM",
        )
        .replace("Color studio", "<script>alert(1)</script>"),
        encoding="utf-8",
    )
    csv = tmp_path / "rules.csv"
    csv.write_text(
        '\ufeffsource,makeup,reason\n2026-09-14,,"A, <b>closure</b>"\n', encoding="utf-8"
    )
    out = tmp_path / "safe"
    before = path.read_bytes(), csv.read_bytes()
    result = run(out, path, csv)
    assert result.returncode == 0
    assert before == (path.read_bytes(), csv.read_bytes())
    for file in out.iterdir():
        data = file.read_bytes()
        assert all(
            x not in data for x in (b"private memo", b"/secret", b"private alarm", b"VALARM")
        )
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "<script" not in html and "&lt;script&gt;" in html
    assert "A, &lt;b&gt;" in html and "closure" not in (out / "exceptions.ics").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    "row",
    [
        "",
        "2026-02-29,,date",
        "20260914,,format",
        "2026-09-14,",
        "2026-09-14,,,extra",
        "2026-09-14,,a\n2026-09-14,,b",
        "2026-09-14,2026-09-14,same",
        "2026-09-14,2026-09-19,chain\n2026-09-19,,closed",
        '2026-09-14,,"unclosed',
    ],
)
def test_invalid_csv_creates_nothing(row, tmp_path):
    csv = tmp_path / "bad.csv"
    csv.write_text("source,makeup,reason\n" + row, encoding="utf-8")
    assert run(tmp_path / "out", csv=csv).returncode == 2
    assert not (tmp_path / "out").exists()


def test_output_must_be_new_and_cannot_replace_either_input(tmp_path):
    path = tmp_path / "a.ics"
    path.write_bytes(ICS.read_bytes())
    rules = tmp_path / "a.csv"
    rules.write_bytes(RULES.read_bytes())
    out = tmp_path / "my report"
    out.mkdir()
    old = out / "exceptions.ics"
    old.write_bytes(b"untouched")
    for dest in (path, rules, out, tmp_path / "missing/child"):
        assert run(dest, path, rules).returncode == 2
    assert old.read_bytes() == b"untouched"
    assert path.read_bytes() == ICS.read_bytes() and rules.read_bytes() == RULES.read_bytes()


@pytest.mark.parametrize("failed", ["index.html", "changes.json", "exceptions.ics"])
def test_failed_output_can_be_retried_without_stale_reports(tmp_path, monkeypatch, failed):
    out = tmp_path / "report"
    files = {"index.html": b"report", "changes.json": b"{}", "exceptions.ics": b"events"}
    original = Path.open

    @contextmanager
    def fail_at_flush(path, mode):
        with original(path, mode) as stream:
            yield stream
            if path.name == failed:
                raise OSError("cannot flush output")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail_at_flush)
        with pytest.raises(OSError, match="cannot flush output"):
            write_bundle(out, files)
    assert not out.exists()
    write_bundle(out, files)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == files


@pytest.mark.parametrize("replace_report", [False, True])
def test_rollback_preserves_another_writers_files(tmp_path, monkeypatch, replace_report):
    out = tmp_path / "report"
    other = out / "changes.json"
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"updated")
    original = Path.open

    def concurrent_open(path, mode):
        if path == other:
            if replace_report:
                replacement.replace(out / "index.html")
            with original(path, "xb") as stream:
                stream.write(b"keep")
        return original(path, mode)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", concurrent_open)
        with pytest.raises(FileExistsError):
            write_bundle(out, {"index.html": b"report", "changes.json": b"{}"})
    expected = {"changes.json": b"keep"}
    if replace_report:
        expected["index.html"] = b"updated"
    assert {p.name: p.read_bytes() for p in out.iterdir()} == expected


@pytest.mark.parametrize("zone", ["Unknown/City", "../UTC", "/etc/localtime"])
def test_no_machine_timezone_fallback(tmp_path, zone):
    assert run(tmp_path / "bad", zone=zone).returncode == 2
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize(
    "case",
    [
        b"\xff",
        b"",
        b"invalid calendar",
        None,
        ICS.read_bytes().replace(b"T103000", b"T103000X"),
        ICS.read_bytes().replace(b"TZID=Asia/Shanghai:", b"TZID=UTC;TZID=Asia/Shanghai:"),
    ],
)
def test_malformed_inputs_are_rejected(tmp_path, case):
    data = case if case is not None else b"x" * (4 * 1024 * 1024 + 1)
    path = tmp_path / "invalid.ics"
    path.write_bytes(data)
    out = tmp_path / "out"
    assert run(out, path).returncode == 2
    assert not out.exists()


def test_replay_with_a_second_recurrence_engine(tmp_path):
    """Overlay VEVENTs on an in-memory copy. A generic importer can behave differently."""
    from datetime import date
    from zoneinfo import ZoneInfo

    import recurring_ical_events

    out = tmp_path / "replay"
    assert run(out).returncode == 0
    original = Calendar.from_ical(ICS.read_bytes())
    for event in Calendar.from_ical((out / "exceptions.ics").read_bytes()).walk("VEVENT"):
        original.add_component(event)
    events = recurring_ical_events.of(original).between(date(2026, 9, 1), date(2026, 10, 9))
    actual = sorted(
        (
            str(e["UID"]).split("@")[0],
            e.decoded("DTSTART").astimezone(ZoneInfo("Asia/Shanghai")).strftime("%m-%d %H:%M"),
            str(e.get("STATUS", "")),
        )
        for e in events
    )
    assert actual == [
        ("seminar", "09-19 10:00", ""),
        ("sound", "09-07 07:30", ""),
        ("sound", "09-21 07:30", "CANCELLED"),
        ("sound", "10-05 07:30", ""),
        ("studio", "09-07 09:00", ""),
        ("studio", "09-12 09:00", ""),
        ("studio", "09-21 09:00", "CANCELLED"),
        ("studio", "10-05 09:00", ""),
    ]
