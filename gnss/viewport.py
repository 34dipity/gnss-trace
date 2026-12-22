import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import islice, takewhile
from statistics import median

from gnss.nmea import Fix
from gnss.session import Point, offset

LAT_LIMIT = math.degrees(math.atan(math.sinh(math.pi)))
MIN_ZOOM = 12
MAX_ZOOM = 21
SOURCE_ZOOM = 14
PRECISION = 26
WORLD = 256 << PRECISION
WINDOW = timedelta(seconds=60)
MIN_SAMPLES = 20
MAX_SAMPLES = 1200
type XY = tuple[float, float]


def recent(track: Sequence[Point]) -> tuple[Point, ...]:
    if not track:
        return ()
    end = track[-1].fix.utc
    points = []
    for p in islice(reversed(track), MAX_SAMPLES):
        if end - p.fix.utc >= WINDOW:
            break
        points.append(p)
    points.reverse()
    return tuple(points)


def rank95(count: int) -> int:
    return (19 * count - 1) // 20


@dataclass(frozen=True, slots=True)
class Scatter:
    latitude: float
    longitude: float
    radius: float
    count: int
    seconds: float


def scatter(points: Sequence[Point]) -> Scatter | None:
    if not points:
        return None
    last = points[-1]
    group = [
        p.fix for p in takewhile(lambda p: p.segment == last.segment, reversed(points))
    ]
    if len(group) < MIN_SAMPLES:
        return None
    origin = last.fix.longitude
    lat = median(p.latitude for p in group)
    shift = median((p.longitude - origin + 180) % 360 - 180 for p in group)
    lon = (origin + shift + 180) % 360 - 180
    center = replace(last.fix, latitude=lat, longitude=lon)
    radii = sorted(math.hypot(*offset(center, p)) for p in group)
    return Scatter(
        lat,
        lon,
        radii[rank95(len(group))],
        len(group),
        (last.fix.utc - group[-1].utc).total_seconds(),
    )


def wrapped_delta(delta: int) -> int:
    return (delta + WORLD // 2) % WORLD - WORLD // 2


def project(latitude: float, longitude: float) -> tuple[int, int]:
    if not -LAT_LIMIT <= latitude <= LAT_LIMIT or not -180 <= longitude <= 180:
        raise ValueError("Outside the map projection")
    x = round((longitude + 180) / 360 * WORLD)
    y = round((1 - math.asinh(math.tan(math.radians(latitude))) / math.pi) * WORLD / 2)
    return x % WORLD, min(WORLD - 1, max(0, y))


def valid_tile(zoom: int, x: int, y: int) -> bool:
    return MIN_ZOOM <= zoom <= SOURCE_ZOOM and 0 <= x < 1 << zoom and 0 <= y < 1 << zoom


@dataclass(frozen=True, slots=True)
class Tile:
    zoom: int
    x: int
    y: int

    def __post_init__(self) -> None:
        if not valid_tile(self.zoom, self.x, self.y):
            raise ValueError("Outside the tile grid")


@dataclass(frozen=True, slots=True)
class Place:
    tile: Tile
    x: float
    y: float
    size: int


class Viewport:
    zoom: int = 18
    center: tuple[int, int] | None = None
    follow: bool = True

    @property
    def unit(self) -> int:
        return 1 << (PRECISION - self.zoom)

    @property
    def meters_per_pixel(self) -> float:
        y = self.center[1] if self.center else WORLD // 2
        latitude_scale = math.cosh(math.pi * (1 - 2 * y / WORLD))
        return math.tau * 6378137 * self.unit / (WORLD * latitude_scale)

    def xy(self, latitude: float, longitude: float) -> XY:
        if self.center is None:
            raise ValueError("The map has no center")
        x, y = project(latitude, longitude)
        return wrapped_delta(x - self.center[0]) / self.unit, (
            y - self.center[1]
        ) / self.unit

    def tiles(self, width: int, height: int) -> tuple[Place, ...]:
        if self.center is None or width <= 0 or height <= 0:
            return ()
        zoom = min(self.zoom, SOURCE_ZOOM)
        size = 256 << (self.zoom - zoom)
        left = self.center[0] / self.unit - width / 2
        top = self.center[1] / self.unit - height / 2
        cols = range(math.floor(left / size), math.ceil((left + width) / size))
        rows = range(
            max(0, math.floor(top / size)),
            min(1 << zoom, math.ceil((top + height) / size)),
        )
        if len(cols) * len(rows) > 64:
            return ()
        return tuple(
            Place(
                Tile(zoom, col % (1 << zoom), row),
                col * size - left,
                row * size - top,
                size,
            )
            for row in rows
            for col in cols
        )

    def zoom_by(self, steps: int) -> None:
        self.zoom = max(MIN_ZOOM, min(MAX_ZOOM, self.zoom + steps))

    def recenter(self, fix: Fix) -> None:
        self.center = project(fix.latitude, fix.longitude)
        self.follow = True

    def pan(self, dx: float, dy: float) -> None:
        if self.center is not None:
            x, y = self.center
            self.follow = False
            self.center = (
                (x - round(dx * self.unit)) % WORLD,
                min(WORLD - 1, max(0, y - round(dy * self.unit))),
            )

    def locate(
        self, fix: Fix, width: int, height: int, *, stationary: bool = False
    ) -> None:
        if self.center is None:
            self.recenter(fix)
        elif self.follow and not stationary:
            x, y = self.xy(fix.latitude, fix.longitude)
            if abs(x) > width * 0.3 or abs(y) > height * 0.3:
                self.recenter(fix)
