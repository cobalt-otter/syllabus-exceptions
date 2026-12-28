"""Shared, immutable records for the planner and the local preview."""

from dataclasses import dataclass
from datetime import date, datetime


class InputError(ValueError):
    """A problem the user can fix without a traceback."""


@dataclass(frozen=True)
class Rule:
    source: date
    makeup: date | None
    reason: str


@dataclass(frozen=True)
class Change:
    action: str
    title: str
    uid: str
    start: datetime | None
    end: datetime | None
    new_start: datetime | None
    new_end: datetime | None
    note: str
    rule: Rule | None
    reason_code: str = ""


@dataclass(frozen=True)
class Plan:
    changes: list[Change]
    exceptions: bytes | None
