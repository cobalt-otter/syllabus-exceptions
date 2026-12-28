"""Tests for --markdown bundle output and hardened local file reads."""

import os
from datetime import date
from pathlib import Path

import pytest

from syllabus_exceptions.cli import main, read_local
from syllabus_exceptions.models import Change, InputError, Rule
from syllabus_exceptions.report import render_summary

ROOT = Path(__file__).resolve().parents[1]


def test_markdown_written_in_bundle_without_changing_exit_or_stdout(tmp_path, capsys):
    calendar = ROOT / "examples/term.ics"
    rules = ROOT / "examples/dates.csv"
    plain = main([
        str(calendar), str(rules), "--zone", "Asia/Shanghai",
        "--out", str(tmp_path / "plain"), "--emit",
    ])
    plain_lines = capsys.readouterr().out.splitlines()
    marked = main([
        str(calendar), str(rules), "--zone", "Asia/Shanghai",
        "--out", str(tmp_path / "marked"), "--emit", "--markdown",
    ])
    marked_lines = capsys.readouterr().out.splitlines()
    assert marked == plain
    assert marked_lines[0] == plain_lines[0]
    assert (tmp_path / "plain/summary.md").exists() is False
    summary = (tmp_path / "marked/summary.md").read_text(encoding="utf-8")
    assert summary.startswith("# 课表例外摘要")
    assert "| Source |" in summary


def test_markdown_escapes_markup_pipes_and_newlines():
    rule = Rule(date(2026, 5, 1), None, "原因|含竖线\n换行")
    item = Change("cancel", "课<script>alert(1)</script>|名", "uid-1", None, None,
                  None, None, "说明 <b>粗体</b>", rule)
    text = render_summary([item])
    assert "<script>" not in text
    assert "&lt;script&gt;" in text
    assert "原因|含竖线" not in text
    rows = [line for line in text.splitlines() if line.startswith("| ") and not line.startswith("| ---")]
    assert len(rows) == 2


def test_read_local_rejects_symlink_and_fifo(tmp_path):
    real = tmp_path / "real.csv"
    real.write_bytes(b"abc")
    assert read_local(real, 3) == b"abc"
    with pytest.raises(InputError):
        read_local(real, 2)
    link = tmp_path / "link.csv"
    try:
        link.symlink_to(real)
    except OSError:
        link = None
    if link is not None:
        with pytest.raises(InputError):
            read_local(link, 10)
    if hasattr(os, "mkfifo"):
        fifo = tmp_path / "pipe"
        os.mkfifo(fifo)
        with pytest.raises(InputError):
            read_local(fifo, 10)
