"""Read two local files and create one new, private review directory."""

import argparse
import csv
import io
import json
import os
import re
import stat
import sys
from collections import Counter
from contextlib import suppress
from dataclasses import asdict
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .engine import plan
from .models import InputError, Rule
from .report import render, render_changes_csv, render_summary


def read_local(path: Path, limit: int) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        before = path.lstat()
    except OSError:
        raise InputError(f"Expected a regular file: {path}") from None
    if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
        raise InputError(f"Expected a regular file: {path}")
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError):
        raise InputError(f"Expected a regular file: {path}") from None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or not os.path.samestat(before, info)):
            raise InputError(f"Expected a regular file: {path}")
        if info.st_size > limit:
            raise InputError(f"Input exceeds {limit} bytes: {path}")
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            data = stream.read(limit + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > limit:
        raise InputError(f"Input exceeds {limit} bytes: {path}")
    if b"\x00" in data:
        raise InputError("Use UTF-8 text without NUL characters.")
    return data


def parse_date(value: str, line: int) -> date:
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            result = date.fromisoformat(value)
            if 1900 <= result.year <= 2100:
                return result
    except ValueError:
        pass
    raise InputError(f"CSV line {line}: use a valid YYYY-MM-DD date in 1900–2100.")


def read_rules(data: bytes) -> list[Rule]:
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(rows, None) != ["source", "makeup", "reason"]:
        raise InputError("CSV header must be source,makeup,reason")
    rules = []
    seen = set()
    for row in rows:
        if not row:
            continue
        if len(row) != 3:
            raise InputError(f"CSV line {rows.line_num}: expected three columns.")
        source, makeup, reason = (value.strip() for value in row)
        start = parse_date(source, rows.line_num)
        target = parse_date(makeup, rows.line_num) if makeup else None
        if start in seen:
            raise InputError(f"CSV line {rows.line_num}: duplicate source date {start}.")
        if len(reason) > 240 or "\r" in reason or "\n" in reason:
            raise InputError(f"CSV line {rows.line_num}: use one line of up to 240 characters.")
        seen.add(start)
        rules.append(Rule(start, target, reason))
    if not 1 <= len(rules) <= 366:
        raise InputError("Include 1 to 366 date rows after the CSV header.")
    for rule in rules:
        if rule.makeup in seen:
            raise InputError(
                f"Makeup date {rule.makeup} is also a source date. Resolve by hand."
            )
    return rules


def write_bundle(out: Path, files: dict[str, bytes]) -> None:
    # A fresh leaf also rejects symlinks, existing files, and either input.
    try:
        out.mkdir(mode=0o700)
    except FileExistsError:
        raise InputError("Output already exists. Choose a new directory with --out.") from None
    created = []
    try:
        for name, content in files.items():
            path = out / name
            with path.open("xb") as stream:
                created.append((path, os.fstat(stream.fileno())))
                stream.write(content)
    except BaseException:
        # Skip replacements and preserve the original error if cleanup fails.
        for path, identity in reversed(created):
            with suppress(OSError):
                if os.path.samestat(identity, path.lstat()):
                    path.unlink()
        with suppress(OSError):
            out.rmdir()
        raise


def main(argv: list[str] | None = None) -> int:
    # A path outside the console's encoding must not turn a saved plan into a failure.
    if argv is None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(
        prog="syllabus-exceptions",
        description="Preview class cancellations and makeup days offline. Inputs stay unchanged.",
        epilog="Exit codes: 0 complete, 1 manual review needed, 2 input or output error.",
        allow_abbrev=False,
    )
    parser.add_argument("calendar", type=Path, help="UTF-8 recurring class calendar (.ics)")
    parser.add_argument("rules", type=Path, help="UTF-8 CSV with source,makeup,reason")
    parser.add_argument("--zone", required=True, help="Campus time zone, e.g. Asia/Shanghai")
    parser.add_argument(
        "--out", required=True, type=Path, help="New directory in an existing folder"
    )
    parser.add_argument(
        "--emit", action="store_true", help="Also write safe changes to exceptions.ics"
    )
    parser.add_argument(
        "--markdown", action="store_true",
        help="Also write an escaped summary.md inside the new --out directory",
    )
    parser.add_argument(
        "--csv",
        action="store_true",
        help="Also write changes.csv inside the new --out directory",
    )
    args = parser.parse_args(argv)
    try:
        try:
            zone = ZoneInfo(args.zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise InputError(
                "Unknown campus time zone. Use an IANA name, e.g. Asia/Shanghai."
            ) from None
        rules = read_rules(read_local(args.rules, 256 * 1024))
        result = plan(
            read_local(args.calendar, 4 * 1024 * 1024), rules, zone, include_ics=args.emit
        )
        counts = Counter(change.action for change in result.changes)
        emit = bool(args.emit and result.exceptions)
        report = render(result.changes, args.zone, emit)
        manifest = {
            "zone": args.zone,
            "exported": emit,
            "changes": [asdict(item) for item in result.changes],
        }
        files = {
            "index.html": report.encode("utf-8"),
            "changes.json": (
                json.dumps(
                    manifest, ensure_ascii=False, indent=2, default=lambda d: d.isoformat()
                )
                + "\n"
            ).encode("utf-8"),
        }
        if emit:
            files["exceptions.ics"] = result.exceptions
        if args.markdown:
            files["summary.md"] = render_summary(result.changes).encode("utf-8")
        if args.csv:
            files["changes.csv"] = render_changes_csv(result.changes)
        write_bundle(args.out, files)
    except UnicodeError:
        parser.error("Use UTF-8 for both the ICS and the CSV file.")
    except (InputError, OSError, csv.Error) as error:
        parser.error(str(error))

    print(
        "  ".join(
            f"{action}: {counts[action]}" for action in ("move", "cancel", "review", "skip")
        )
    )
    print(f"Report: {args.out / 'index.html'}")
    if emit:
        print(f"Safe exceptions: {args.out / 'exceptions.ics'}")
    elif args.emit:
        print("No safe exceptions to export.")
    else:
        print("Preview only. To export, add --emit and choose a new --out directory.")
    return 1 if counts["review"] else 0
