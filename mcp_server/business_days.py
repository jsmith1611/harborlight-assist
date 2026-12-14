"""Business-day arithmetic on Harborlight's holiday calendar (mock_data/holidays.json).

A business day is Monday to Friday and not a company holiday (observed date).

Notice is counted the way the fact sheet defines it: business days strictly *after* the
request date and strictly *before* the first day away. Requesting on Wed 6 Jan for a trip
starting Wed 13 Jan gives 4 business days of notice (Thu 7, Fri 8, Mon 11, Tue 12).

Durations are calendar days, counting the first and last day ("six weeks" = 42 days).

Only years in the holiday file (2026 and 2027) can be counted; other dates raise ValueError,
so a far-future request is rejected rather than silently counted without holidays.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path


class BusinessCalendar:
    def __init__(self, holidays_file: Path):
        data = json.loads(holidays_file.read_text(encoding="utf-8"))
        self.years = {int(y) for y in data["years"]}
        self.holidays = {
            date.fromisoformat(h["date"]): h["name"] for hs in data["years"].values() for h in hs
        }

    def _check(self, d: date) -> None:
        if d.year not in self.years:
            raise ValueError(
                f"{d} is outside the holiday calendar ({min(self.years)}–{max(self.years)})"
            )

    def is_business_day(self, d: date) -> bool:
        self._check(d)
        return d.weekday() < 5 and d not in self.holidays

    def business_days(self, first: date, last: date) -> list[date]:
        """Business days from `first` to `last`, both included."""
        return [
            first + timedelta(n)
            for n in range((last - first).days + 1)
            if self.is_business_day(first + timedelta(n))
        ]

    def holidays_between(self, first: date, last: date) -> list[str]:
        """Company holidays on weekdays from `first` to `last`, e.g. ["2027-01-18 Martin
        Luther King Jr. Day"], to explain why a count is lower than expected."""
        return [
            f"{d} {name}"
            for d, name in sorted(self.holidays.items())
            if first <= d <= last and d.weekday() < 5
        ]

    def notice(self, requested_on: date, starts_on: date) -> int:
        """Business days strictly between the request date and the first day away."""
        if starts_on <= requested_on:
            return 0
        return len(self.business_days(requested_on + timedelta(1), starts_on - timedelta(1)))

    def latest_day_with_notice(self, starts_on: date, notice_days: int) -> date:
        """The last business day on which a request still gives `notice_days` of notice.

        Walk back from the start date over `notice_days` business days; the request must be
        made before the earliest of them, on a working day (a deadline on a Sunday helps
        nobody). Demo A: 15 days before Mon 1 Feb → Thu 7 Jan; 5 days → Fri 22 Jan."""
        d, counted = starts_on, 0
        while counted < notice_days:
            d -= timedelta(1)
            counted += self.is_business_day(d)
        d -= timedelta(1)
        while not self.is_business_day(d):
            d -= timedelta(1)
        return d

    def earliest_start_with_notice(self, requested_on: date, notice_days: int) -> date:
        """The first business day that can start a trip or absence requested on
        `requested_on` with `notice_days` of notice."""
        d, counted = requested_on, 0
        while counted < notice_days:
            d += timedelta(1)
            counted += self.is_business_day(d)
        d += timedelta(1)
        while not self.is_business_day(d):
            d += timedelta(1)
        return d
