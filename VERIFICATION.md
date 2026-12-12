# Verification record · 验证记录

Local run on 2026-12-12, macOS 27.2.1 arm64. All calendar data was synthetic.
Both CPython 3.10.22 and 3.15.2 passed **65 tests** with pytest 9.2.0.
Ruff 0.17.7 passed lint and format checks. The calendar stack used
icalendar 7.3.3, python-dateutil 2.9.0.post0 and tzdata 2026.6.

## Replay the command line

Run from the checkout after installing the project into an activated virtual
environment. Use a fresh directory for each output. The first three commands
were also exercised via the installed executable from outside the checkout
in a clean Python 3.15 environment with only runtime dependencies.

```sh
syllabus-exceptions examples/term.ics examples/dates.csv --zone Asia/Shanghai --out preview
syllabus-exceptions examples/term.ics examples/dates.csv --zone Asia/Shanghai --out checked --emit
syllabus-exceptions examples/term.ics examples/collision.csv --zone Asia/Shanghai --out collision --emit
```

| Run | Exit | Observed result |
| --- | --- | --- |
| Preview | 0 | 1 move, 2 cancellations, 0 reviews, 1 skip. HTML and JSON only. |
| Checked | 0 | Same counts. Three detached VEVENTs with three distinct UID and RECURRENCE-ID pairs. |
| Collision | 1 | Review only. The Sep 19 seminar at 10:00 overlaps the proposed 09:00–10:30 class. No ICS. |
| Append a second Sep 14 source to a copy of dates.csv | 2 | Duplicate source on CSV line 5. No output directory created. |
| Reuse checked as the output folder | 2 | Existing directory refused. Previous files left in place. |

The source SHA-256 values were identical before and after all five runs.
These hashes refer to a checkout with CRLF in the ICS and LF in the CSV files.

```text
82dec18211e76c3fb1c11846cdadf26a3f01b269661c7bb2b01a3abe75d7b837  term.ics
9ab6949387896f51da4fa455717f5135c604a81c65a137724742bc05f5ac3076  dates.csv
e47fc8dba6926a9313221e3c77a5751090363b92b2534a4c4a4c8ca9ca33ef7e  collision.csv
```

The Sep 14 studio class moved two days earlier. These are the identifying
fields from that emitted event. DTSTAMP varies with each run.

```ics
DTSTART;TZID=Asia/Shanghai:20260912T090000
DTEND;TZID=Asia/Shanghai:20260912T103000
UID:studio@example.invalid
RECURRENCE-ID;TZID=Asia/Shanghai:20260914T090000
SEQUENCE:4
```

## Independent recurrence replay

```sh
python -m pip install ".[test]"
python -m pytest -q
ruff check .
ruff format --check .
```

[The CLI tests](tests/test_cli.py) include an in-memory replay using
recurring-ical-events 3.10.3. It expands a copy of the source with the three
new VEVENTs attached. The original Sep 14 start disappeared, the Sep 12 start
appeared, both Sep 21 classes carried CANCELLED, the Sep 28 exclusion held,
and both Oct 5 classes remained. The library returns cancelled entries with
a status flag. Applications must decide how to display them.

[Engine tests](tests/test_engine.py) cover excluded dates, existing overrides,
busy intervals, two makeup proposals competing for a slot, UTC dates crossing
midnight, daylight-saving gaps and folds, malformed rules and unknown occupancy.
The CLI checks include escaped text, private fields, input aliases, invalid dates,
duplicate timezone parameters and trailing characters in timestamps.

The [CI matrix](.github/workflows/test.yml) targets Linux, macOS and Windows with
Python 3.10 and 3.14. See the Actions run for each commit for hosted results.
This local record covers macOS only. No live accounts or calendar client imports
were tested. The synthetic HTML preview was visually checked in Edge on macOS.
