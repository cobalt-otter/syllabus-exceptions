"""Time a synthetic calendar preview. Usage: python measure.py [--runs 5] [OLD NEW]."""

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ZONE = "Asia/Shanghai"
MONDAY = date(2026, 9, 7)


def generate(ics, csv, case):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Synthetic semester//EN"]
    for i in range(1900 if case == "archive" else 100):
        day = MONDAY + timedelta(weeks=0 if i < 100 else -52, days=i % 5)
        minute = 480 + (i // 5 % 20) * 30
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:class-{i}@example.invalid",
                "DTSTAMP:20250801T010000Z",
                f"DTSTART;TZID={ZONE}:{day:%Y%m%d}T{minute // 60:02}{minute % 60:02}00",
                "DURATION:PT30M",
                f"RRULE:FREQ=WEEKLY;COUNT={20 if i < 100 else 52}",
                f"SUMMARY:Course {i} · 课程",
                "END:VEVENT",
            ]
        )
    ics.write_bytes(("\r\n".join(lines) + "\r\nEND:VCALENDAR\r\n").encode())
    rows = ["2026-09-14,2026-09-12,Makeup", "2026-09-23,,Holiday", "2027-01-22,,Closure"]
    if case == "cancel":
        rows = [f"{MONDAY + timedelta(weeks=i // 5, days=i % 5)},,Closure" for i in range(100)]
    csv.write_bytes(("source,makeup,reason\n" + "\n".join(rows) + "\n").encode())


def measure(root, ics, csv, out):
    command = [
        sys.executable,
        "-m",
        "syllabus_exceptions",
        ics,
        csv,
        "--zone",
        ZONE,
        "--out",
        out,
    ]
    cpu = rss = None
    start = time.perf_counter()
    with subprocess.Popen(command, cwd=root, stdout=subprocess.DEVNULL) as child:
        if sys.platform in ("darwin", "linux"):
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
            cpu = (usage.ru_utime + usage.ru_stime) * 1000
            rss = usage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
        if child.wait() != 0:
            raise RuntimeError(f"Unexpected exit {child.returncode}")
    return (time.perf_counter() - start) * 1000, cpu, rss


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("roots", type=Path, nargs="*", default=[Path.cwd()])
    args = parser.parse_args()
    if args.runs < 1 or any(
        not (r / "syllabus_exceptions/__main__.py").is_file() for r in args.roots
    ):
        parser.error("Use a positive number of runs and valid checkout paths.")
    for case in ("term", "cancel", "archive"):
        expected = {"cancel": 2000} if case == "cancel" else {"move": 20, "cancel": 40}
        results = {root: [] for root in args.roots}
        fingerprint = None
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            ics, csv = folder / "term.ics", folder / "dates.csv"
            generate(ics, csv, case)
            for i in range(args.runs + 1):
                for j, root in enumerate(args.roots[:: (-1 if i % 2 else 1)]):
                    out = folder / f"out-{i}-{j}"
                    sample = measure(root, ics, csv, out)
                    raw = (out / "changes.json").read_bytes()
                    changes = json.loads(raw)["changes"]
                    digest = hashlib.sha256(raw).hexdigest()
                    if Counter(c["action"] for c in changes) != expected or fingerprint not in (
                        None,
                        digest,
                    ):
                        raise RuntimeError(f"Unexpected or different {case} decisions")
                    if not (out / "index.html").is_file() or (out / "exceptions.ics").exists():
                        raise RuntimeError(f"Unexpected {case} files")
                    fingerprint = digest
                    if i:  # Discard one warmup per checkout
                        results[root].append(sample)
        for root, samples in results.items():
            values = [
                round(statistics.median(v), 2) if v[0] is not None else None
                for v in zip(*samples)
            ]
            print(case, root.name, "wall ms, CPU ms, peak MiB", values, flush=True)


if __name__ == "__main__":
    main()
