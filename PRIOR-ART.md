# What else handles schedule changes?

Checked on 2026-12-12. We searched GitHub in English and Chinese for ICS
holiday rescheduling, recurrence editors, 课表 调休 and 补课 ics. We also checked
calendar documentation. The test case was an already-exported recurring
calendar, a short table of exact closure and makeup dates, and a need to
inspect collisions **before** writing detached changes for the original series.

| Project or interface | What you can already do | Difference for this case |
| --- | --- | --- |
| [kebiao2ics](https://github.com/hc-ui/kebiao2ics/blob/main/README.md) | Enter classes, close days and make a date follow another weekday, then generate a term calendar in a browser. | Its documented starting point is a timetable you enter. Here the input already has UIDs, recurrence rules and excluded dates. |
| [ZJU Calendar Maker](https://github.com/Meteors27/ZJU-Calendar-Maker) | Fetch a university timetable, configure holidays and date exchanges, and generate an ICS file. | That workflow depends on a particular source timetable. This tool takes an exported file and leaves its masters alone. |
| [icalcli](https://github.com/jrvarma/icalcli) | Browse and edit a local ICS calendar or use another backend from a shell. | Its general editing commands leave the day mapping, occupancy check and separate exception list to the operator. |
| [recurring-ical-events](https://github.com/niccokunzmann/python-recurring-ical-events) | Calculate occurrences from iCalendar components in Python. | It supplies a building block. A caller still decides which meetings to move, checks a proposed destination and builds a review report. |
| [Google Calendar API](https://developers.google.com/workspace/calendar/api/guides/recurringevents) | Retrieve a specific instance and update or cancel it on an authorized account. The original start identifies a moved instance. | This is a useful route for live account changes. Our review runs offline and never contacts a calendar service. |

For someone entering a term from scratch, a generator above is likely a better fit.
Among the documented workflows checked, we did not find the whole file-to-review
process together. This is a limited search. It makes no claim of global novelty.

## Standards and implementation choices

* [RFC 5545 §3.8.4.4](https://www.rfc-editor.org/rfc/rfc5545#section-3.8.4.4)
  ties a detached change to the **original** occurrence via RECURRENCE-ID.
  [§3.8.5.1](https://www.rfc-editor.org/rfc/rfc5545#section-3.8.5.1) gives EXDATE
  priority over recurrence inclusions.
* [icalendar](https://icalendar.readthedocs.io/) parses and serializes components.
  [dateutil](https://dateutil.readthedocs.io/en/stable/rrule.html) expands a bounded
  subset of recurrence rules. [zoneinfo](https://docs.python.org/3/library/zoneinfo.html)
  and tzdata provide local time zone data.
* [Google Calendar's import guide](https://support.google.com/calendar/answer/37118?hl=en)
  describes a one-time import. A generic ICS import is no guarantee that an existing
  series will absorb detached components. Test with a disposable copy or follow the
  report to edit each instance manually.
