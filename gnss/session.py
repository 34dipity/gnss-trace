from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from math import cos, radians
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as XML

from gnss.nmea import Active, Fix, Geometry, Lost, Message, Part, Satellite, Stream

FIX_TIMEOUT = 2.0
SKY_TIMEOUT = 3.0
HISTORY = 36000
EARTH_RADIUS = 6371008.8


@dataclass(frozen=True, slots=True)
class Point:
    fix: Fix
    segment: int
    altitude: float | None = None
    read_utc: datetime | None = None


@dataclass(frozen=True, slots=True)
class Mark:
    fix: Fix
    signal: float | None


def offset(origin: Fix, current: Fix) -> tuple[float, float]:
    lat = radians((origin.latitude + current.latitude) / 2)
    lon = radians((current.longitude - origin.longitude + 180) % 360 - 180)
    return (
        lon * cos(lat) * EARTH_RADIUS,
        radians(current.latitude - origin.latitude) * EARTH_RADIUS,
    )


class Session:
    fix: Fix | None = None
    dimension: int | None = None
    marked: Mark | None = None
    received: float | None = None
    _segment: int = 0
    _geometry: Geometry | None = None
    _fix_at: float = 0
    _geometry_at: float = 0
    _active_at: float = 0
    _active_epoch: datetime | None = None
    _matched: tuple[datetime, Geometry] | None = None
    used: frozenset[int] = frozenset()

    def __init__(self, capacity: int = HISTORY) -> None:
        self.stream: Stream = Stream()
        self.track: deque[Point] = deque(maxlen=capacity)
        self._epochs: deque[datetime] = deque(maxlen=21)
        self._pages: dict[tuple[str, str], tuple[float, Part]] = {}
        self._sky: dict[tuple[str, str], tuple[float, tuple[Satellite, ...]]] = {}

    @property
    def satellites(self) -> tuple[Satellite, ...]:
        best: dict[tuple[str, int], Satellite] = {}
        for _, group in self._sky.values():
            for sat in group:
                key = sat.system, sat.number
                if key not in best or (sat.signal or 0) > (best[key].signal or 0):
                    best[key] = sat
        return tuple(best.values())

    @property
    def partial_sky(self) -> bool:
        visible = self.satellites
        geo = self.readout
        return (geo is not None and geo.used > len(visible)) or not self.used.issubset(
            sat.number for sat in visible
        )

    @property
    def strength(self) -> float | None:
        values = sorted(s.signal for s in self.satellites if s.signal)
        return sum(values[-4:]) / 4 if len(values) >= 4 else None

    @property
    def geometry(self) -> Geometry | None:
        if self.fix and self._geometry and self._geometry.utc == self.fix.utc.time():
            return self._geometry
        return None

    @property
    def readout(self) -> Geometry | None:
        if self.fix and self._matched:
            utc, geometry = self._matched
            if (self.fix.utc - utc).total_seconds() < 0.5:
                return geometry
        return None

    @property
    def rate(self) -> float | None:
        if len(self._epochs) < 2:
            return None
        elapsed = (self._epochs[-1] - self._epochs[0]).total_seconds()
        return (len(self._epochs) - 1) / elapsed

    def mark(self) -> None:
        if self.fix:
            self.marked = Mark(self.fix, None if self.partial_sky else self.strength)

    def feed(
        self, chunk: bytes, now: float, *, read_utc: datetime | None = None
    ) -> None:
        self.observe(self.stream.feed(chunk), now, read_utc=read_utc)

    def observe(
        self,
        messages: Sequence[Message],
        now: float,
        *,
        read_utc: datetime | None = None,
    ) -> None:
        self.expire(now)
        for message in messages:
            self.received = now
            match message:
                case Fix():
                    self._locate(message, now, read_utc)
                case Geometry():
                    self._geometry = message
                    self._geometry_at = now
                    if self.fix and self.geometry:
                        self._matched = self.fix.utc, message
                        self.track[-1] = replace(
                            self.track[-1], altitude=message.altitude
                        )
                case Lost():
                    self._lose_fix()
                case Active():
                    if message.dimension == 1:
                        self._lose_fix()
                    else:
                        epoch = self.fix.utc if self.fix else None
                        if epoch != self._active_epoch or now - self._active_at >= 0.5:
                            self.used = frozenset()
                        self._active_epoch = epoch
                        self._active_at = now
                        self.dimension = message.dimension
                        self.used = self.used.union(message.numbers)
                case Part():
                    self._assemble(message, now)

    def _locate(self, fix: Fix, now: float, read_utc: datetime | None) -> None:
        if self.track:
            elapsed = (fix.utc - self.track[-1].fix.utc).total_seconds()
            if elapsed <= 0:
                return
            if elapsed >= FIX_TIMEOUT:
                self._lose_fix()
        self._fix_at = now
        self.fix = fix
        self._epochs.append(fix.utc)
        geo = self.geometry
        if geo:
            self._matched = fix.utc, geo
        self.track.append(
            Point(fix, self._segment, geo.altitude if geo else None, read_utc)
        )

    def _assemble(self, part: Part, now: float) -> None:
        key = part.system, part.signal_id
        previous = self._pages.pop(key, None)
        if part.page > 1:
            if not previous:
                return
            _, prior = previous
            if prior.page + 1 != part.page or prior.count != part.count:
                return
            part = replace(part, satellites=prior.satellites + part.satellites)
        if part.page < part.pages:
            self._pages[key] = (now, part)
        elif len({s.number for s in part.satellites}) == part.count:
            self._sky[key] = (now, part.satellites)

    def _lose_fix(self) -> None:
        if self.fix is not None:
            self._segment += 1
        self.fix = None
        self._geometry = None
        self._matched = None
        self.dimension = None
        self._active_epoch = None
        self.used = frozenset()
        self._epochs.clear()

    def expire(self, now: float) -> None:
        if self.fix and now - self._fix_at >= FIX_TIMEOUT:
            self._lose_fix()
        if now - self._geometry_at >= FIX_TIMEOUT:
            self._geometry = None
        if now - self._active_at >= SKY_TIMEOUT:
            self.dimension = None
            self.used = frozenset()
        for key, (stamp, _) in tuple(self._pages.items()):
            if now - stamp >= SKY_TIMEOUT:
                del self._pages[key]
        for key, (stamp, _) in tuple(self._sky.items()):
            if now - stamp >= SKY_TIMEOUT:
                del self._sky[key]

    def disconnect(self) -> None:
        self._lose_fix()
        self._sky.clear()
        self._pages.clear()
        self.received = None
        self.stream = Stream()


def save_track(path: Path, points: Sequence[Point]) -> None:
    if not points:
        raise ValueError("No positions to export")
    root = XML.Element(
        "gpx",
        version="1.1",
        creator="GNSS Trace",
        xmlns="http://www.topografix.com/GPX/1/1",
    )
    track = XML.SubElement(root, "trk")
    segment = XML.SubElement(track, "trkseg")
    previous = points[0].segment
    for point in points:
        if point.segment != previous:
            segment = XML.SubElement(track, "trkseg")
            previous = point.segment
        fix = point.fix
        lon = f"{fix.longitude:.8f}"
        if lon == "180.00000000":
            lon = "-180.00000000"
        item = XML.SubElement(segment, "trkpt", lat=f"{fix.latitude:.8f}", lon=lon)
        if point.altitude is not None:
            XML.SubElement(item, "ele").text = format(Decimal(str(point.altitude)), "f")
        unit = "microseconds" if fix.utc.microsecond % 1000 else "milliseconds"
        iso = fix.utc.isoformat(timespec=unit)
        XML.SubElement(item, "time").text = iso.replace("+00:00", "Z")
    with NamedTemporaryFile(dir=path.parent) as output:
        XML.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
        output.flush()
        path.hardlink_to(output.name)
