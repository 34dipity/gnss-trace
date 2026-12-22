from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from gnss.session import Point
from gnss.viewport import recent

JST = timezone(timedelta(hours=9), "JST")
NTP_EPOCH = datetime(1900, 1, 1, tzinfo=UTC)
GPS_EPOCH = datetime(1980, 1, 6, tzinfo=UTC)
TAI_MINUS_GPS = 19
WEEK_US = 604_800_000_000
MICROSECOND = timedelta(microseconds=1)


def gps_offset(tai_minus_utc: int) -> int:
    return tai_minus_utc - TAI_MINUS_GPS


def gps_elapsed(utc_us: int, offset: int) -> int:
    return utc_us + offset * 1_000_000


def gps_week(total_us: int) -> int:
    return total_us // WEEK_US


def into_week(total_us: int) -> int:
    return total_us % WEEK_US


@dataclass(frozen=True, slots=True)
class GPS:
    time: datetime
    offset: int
    week: int
    week_us: int


@dataclass(frozen=True, slots=True)
class LeapSeconds:
    expires: datetime
    changes: tuple[tuple[datetime, int], ...]

    @classmethod
    def parse(cls, text: str) -> "LeapSeconds":
        expires = None
        changes: list[tuple[datetime, int]] = []
        for line in text.splitlines():
            if line.startswith("#@"):
                if expires is not None:
                    raise ValueError
                expires = NTP_EPOCH + timedelta(seconds=int(line[2:]))
            elif data := line.partition("#")[0].strip():
                second, tai = map(int, data.split())
                when = NTP_EPOCH + timedelta(seconds=second)
                if second % 86400 or when.day != 1:
                    raise ValueError
                if changes:
                    last, value = changes[-1]
                    if when <= last or abs(tai - value) != 1:
                        raise ValueError
                changes.append((when, tai))
        if not changes or not expires or expires <= changes[-1][0]:
            raise ValueError
        table = cls(expires, tuple(changes))
        if table.offset(GPS_EPOCH) != 0:
            raise ValueError
        return table

    def offset(self, utc: datetime) -> int | None:
        if GPS_EPOCH <= utc < self.expires:
            for when, tai in reversed(self.changes):
                if when <= utc:
                    return gps_offset(tai)
        return None

    def gps(self, utc: datetime) -> GPS | None:
        offset = self.offset(utc)
        if offset is None:
            return None
        total = gps_elapsed((utc - GPS_EPOCH) // MICROSECOND, offset)
        time = (GPS_EPOCH + timedelta(microseconds=total)).replace(tzinfo=None)
        return GPS(time, offset, gps_week(total), into_week(total))


def load_leaps(
    path: Path = Path("/usr/share/zoneinfo/leap-seconds.list"),
) -> LeapSeconds | None:
    try:
        return LeapSeconds.parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, OverflowError):
        return None


type Deltas = tuple[tuple[float, int], ...]


def read_deltas(track: Sequence[Point]) -> Deltas:
    if not track or track[-1].read_utc is None:
        return ()
    end = track[-1]
    return tuple(
        (
            (p.fix.utc - end.fix.utc).total_seconds(),
            (p.read_utc - p.fix.utc) // MICROSECOND,
        )
        for p in recent(track)
        if p.segment == end.segment and p.read_utc is not None
    )
