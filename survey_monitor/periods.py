"""Date windows have inclusive starts and exclusive ends throughout."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Window:
    start: date
    stop: date

    def __post_init__(self):
        if self.stop <= self.start:
            raise ValueError("A reporting period must contain at least one day.")

    @property
    def end(self) -> date:
        return self.stop - timedelta(days=1)

    @property
    def label(self) -> str:
        return f"{self.start:%d.%m.%Y} – {self.end:%d.%m.%Y}"

    def contains(self, day: date) -> bool:
        return self.start <= day < self.stop


@dataclass(frozen=True)
class Periods:
    current: Window
    previous: Window
    year: Window
    kind: str
    year_alignment: str

    def items(self):
        return (("current", self.current), ("previous", self.previous), ("year", self.year))

    def report_items(self, pipeline: str):
        """Add season windows ending on the same calendar day in each year."""
        end = self.current.end
        season_start = date(end.year, 5 if pipeline == "samon_sommer" else 11, 1)
        if end < season_start:
            season_start = shift_month(season_start, -12)
        return self.items() + (
            ("season", Window(season_start, self.current.stop)),
            ("season_year", Window(shift_month(season_start, -12), shift_month(end, -12) + timedelta(days=1))),
        )


def shift_month(day: date, months: int) -> date:
    ordinal = day.year * 12 + day.month - 1 + months
    year, month_index = divmod(ordinal, 12)
    month = month_index + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def build_periods(
    kind: str, as_of: date, *, rolling: bool = False,
    start: date | None = None, end: date | None = None,
    year_alignment: str = "auto",
    window_days: int = 7, cutoff: date | None = None,
    cutoff_inclusive: bool = False, week_start: int = 0,
) -> Periods:
    if kind not in {"week", "month", "days", "custom"}:
        raise ValueError("Period must be week, month, days, or custom.")
    if window_days < 1:
        raise ValueError("Window size must be at least one day.")
    if not 0 <= week_start <= 6:
        raise ValueError("Week start must be between 0 (Monday) and 6 (Sunday).")
    if year_alignment not in {"auto", "calendar", "weekday"}:
        raise ValueError("Unknown year alignment.")
    if kind == "custom":
        if start is None or end is None:
            raise ValueError("Custom periods require --start and --end (inclusive).")
        if rolling:
            raise ValueError("--rolling cannot be combined with a custom period.")
        if cutoff is not None:
            raise ValueError("Use either custom --start/--end or --cutoff.")
        current = Window(start, end + timedelta(days=1))
    else:
        if start is not None or end is not None:
            raise ValueError("Use --period custom with --start and --end.")
        explicit_stop = cutoff + timedelta(days=int(cutoff_inclusive)) if cutoff else None
        if kind in {"week", "days"}:
            stop = explicit_stop or (as_of if rolling or kind == "days" else as_of - timedelta(days=(as_of.weekday() - week_start) % 7))
            current = Window(stop - timedelta(days=window_days), stop)
        else:
            stop = explicit_stop or (as_of if rolling else as_of.replace(day=1))
            current = Window(shift_month(stop, -1), stop)

    previous_start = (
        shift_month(current.start, -1) if kind == "month"
        else current.start - (current.stop - current.start)
    )
    previous = Window(previous_start, current.start)
    alignment = ("weekday" if kind == "week" else "calendar") if year_alignment == "auto" else year_alignment
    if alignment == "weekday":
        year = Window(current.start - timedelta(weeks=52), current.stop - timedelta(weeks=52))
    elif kind == "custom":
        # Preserve inclusive custom dates, including a single February 29.
        year = Window(shift_month(current.start, -12), shift_month(current.end, -12) + timedelta(days=1))
    else:
        year = Window(shift_month(current.start, -12), shift_month(current.stop, -12))
    return Periods(current, previous, year, kind, alignment)
