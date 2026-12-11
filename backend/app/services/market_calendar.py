"""The NYSE regular-session calendar for paper trading (no pandas, no network).

Hours, holidays and early closes come from the settings (PAPER_MARKET_*, PAPER_HOLIDAYS,
PAPER_EARLY_CLOSES), so a new year's dates are a config change, not a release. Weekends are
always closed. All public functions take and return timezone-aware UTC datetimes.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.config import Settings, settings

# How far ahead to look for the next session. Longer than any real closure (the longest NYSE
# closures were a few days), short enough to stop a misconfigured calendar from looping.
MAX_LOOKAHEAD_DAYS = 30


@dataclass(frozen=True)
class Calendar:
    """A market calendar built from the settings."""

    tz: ZoneInfo
    opens: time
    closes: time
    early_close: time
    holidays: frozenset[date]
    early_closes: frozenset[date]

    @classmethod
    def from_settings(cls, cfg: Settings = settings) -> "Calendar":
        return cls(
            tz=ZoneInfo(cfg.PAPER_MARKET_TIMEZONE),
            opens=time.fromisoformat(cfg.PAPER_MARKET_OPEN),
            closes=time.fromisoformat(cfg.PAPER_MARKET_CLOSE),
            early_close=time.fromisoformat(cfg.PAPER_EARLY_CLOSE),
            holidays=frozenset(date.fromisoformat(d) for d in cfg.PAPER_HOLIDAYS),
            early_closes=frozenset(date.fromisoformat(d) for d in cfg.PAPER_EARLY_CLOSES),
        )

    # ------------------------------------------------------------------ days

    def is_trading_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self.holidays

    def session(self, day: date) -> tuple[datetime, datetime] | None:
        """(open, close) of that local day in UTC, or None when the market is closed all day."""
        if not self.is_trading_day(day):
            return None
        close = self.early_close if day in self.early_closes else self.closes
        return (
            datetime.combine(day, self.opens, self.tz).astimezone(UTC),
            datetime.combine(day, close, self.tz).astimezone(UTC),
        )

    def local_date(self, at: datetime) -> date:
        return at.astimezone(self.tz).date()

    # ------------------------------------------------------------------ moments

    def is_open(self, at: datetime) -> bool:
        session = self.session(self.local_date(at))
        return session is not None and session[0] <= at < session[1]

    def next_open(self, at: datetime) -> datetime:
        """The first session open strictly after `at`."""
        day = self.local_date(at)
        for _ in range(MAX_LOOKAHEAD_DAYS + 1):
            session = self.session(day)
            if session is not None and session[0] > at:
                return session[0]
            day += timedelta(days=1)
        raise RuntimeError("no market session in the next 30 days: check PAPER_HOLIDAYS")

    def fill_after(self, submitted_at: datetime, delay: timedelta) -> datetime:
        """When an order submitted at `submitted_at` may fill.

        Open market and the delay ends before the close: submitted_at + delay. Otherwise (closed,
        or too close to the close): the next session's open + delay, so nobody fills at the
        previous close's stale price.
        """
        session = self.session(self.local_date(submitted_at))
        if session is not None and session[0] <= submitted_at and submitted_at + delay < session[1]:
            return submitted_at + delay
        return self.next_open(submitted_at) + delay

    def add_trading_days(self, at: datetime, days: int) -> datetime:
        """The close of the `days`-th trading session after the one containing (or following) `at`."""
        day = self.local_date(at)
        counted = 0
        for _ in range(days * 3 + MAX_LOOKAHEAD_DAYS):
            day += timedelta(days=1)
            session = self.session(day)
            if session is not None:
                counted += 1
                if counted == days:
                    return session[1]
        raise RuntimeError("calendar has too few trading days: check PAPER_HOLIDAYS")

    def status(self, at: datetime) -> dict[str, object]:
        """For the API: open now, and the next open (or this session's close)."""
        session = self.session(self.local_date(at))
        if session is not None and session[0] <= at < session[1]:
            return {"is_open": True, "closes_at": session[1].isoformat(), "next_open": None}
        return {"is_open": False, "closes_at": None, "next_open": self.next_open(at).isoformat()}


def calendar() -> Calendar:
    return Calendar.from_settings(settings)
