import re
from dataclasses import dataclass
from datetime import UTC, datetime, time
from functools import reduce
from operator import xor


@dataclass(frozen=True, slots=True)
class Fix:
    utc: datetime
    latitude: float
    longitude: float
    speed: float | None
    course: float | None


@dataclass(frozen=True, slots=True)
class Geometry:
    utc: time
    used: int
    hdop: float | None
    altitude: float | None


@dataclass(frozen=True, slots=True)
class Lost:
    pass


@dataclass(frozen=True, slots=True)
class Active:
    dimension: int
    numbers: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Satellite:
    system: str
    number: int
    elevation: int | None
    azimuth: int | None
    signal: int | None


@dataclass(frozen=True, slots=True)
class Part:
    system: str
    pages: int
    page: int
    count: int
    satellites: tuple[Satellite, ...]


type Message = Fix | Geometry | Lost | Active | Part


def _integer(field: str, minimum: int, maximum: int) -> int:
    if not field.isdecimal() or not minimum <= int(field) <= maximum:
        raise ValueError
    return int(field)


def _decimal(field: str, low: float, high: float) -> float:
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", field):
        raise ValueError
    value = float(field)
    if not low <= value <= high:
        raise ValueError
    return value


def _coordinate(field: str, hemisphere: str, *, latitude: bool) -> float:
    width, limit, directions = (2, 90, ("N", "S")) if latitude else (3, 180, ("E", "W"))
    if hemisphere not in directions or len(field.split(".")[0]) != width + 2:
        raise ValueError
    minutes = _decimal(field[width:], 0, 60)
    degrees = _integer(field[:width], 0, limit)
    if minutes >= 60 or (degrees == limit and minutes != 0):
        raise ValueError
    value = degrees + minutes / 60
    return -value if hemisphere == directions[1] else value


def _clock(field: str) -> time:
    if not re.fullmatch(r"\d{6}(?:\.\d{1,6})?", field):
        raise ValueError
    return time.fromisoformat(field)


def _fix(parts: list[str]) -> Fix | Lost:
    if parts[2] == "V":
        return Lost()
    if parts[2] != "A" or not re.fullmatch(r"\d{6}", parts[9]):
        raise ValueError
    if len(parts) > 12 and parts[12] in {"N", "S", "M", "E"}:
        return Lost()
    day = datetime.strptime(parts[9], "%d%m%y").date()
    utc = datetime.combine(day, _clock(parts[1]), UTC)
    speed = _decimal(parts[7], 0, 2000) * 1.852 if parts[7] else None
    course = _decimal(parts[8], 0, 360) if parts[8] else None
    return Fix(
        utc,
        _coordinate(parts[3], parts[4], latitude=True),
        _coordinate(parts[5], parts[6], latitude=False),
        speed,
        course,
    )


def _geometry(parts: list[str]) -> Geometry | Lost:
    quality = _integer(parts[6], 0, 8)
    if quality not in {1, 2, 3, 4, 5}:
        return Lost()
    _coordinate(parts[2], parts[3], latitude=True)
    _coordinate(parts[4], parts[5], latitude=False)
    if parts[9] and parts[10] != "M":
        raise ValueError
    return Geometry(
        _clock(parts[1]),
        _integer(parts[7], 0, 99),
        _decimal(parts[8], 0, 999) if parts[8] else None,
        _decimal(parts[9], -12000, 50000) if parts[9] else None,
    )


def _sky(system: str, fields: list[str]) -> Part:
    pages = _integer(fields[1], 1, 9)
    page = _integer(fields[2], 1, pages)
    count = _integer(fields[3], 0, 36)
    if pages != max(1, (count + 3) // 4):
        raise ValueError
    size = min(4, count - (page - 1) * 4)
    end = 4 + size * 4
    if len(fields) not in {end, end + 1}:
        raise ValueError
    satellites = []
    for index in range(4, end, 4):
        number, elevation, azimuth, signal = fields[index : index + 4]
        satellites.append(
            Satellite(
                system,
                _integer(number, 1, 999),
                _integer(elevation, 0, 90) if elevation else None,
                _integer(azimuth, 0, 359) if azimuth else None,
                _integer(signal, 0, 99) if signal else None,
            )
        )
    return Part(system, pages, page, count, tuple(satellites))


def _parse(line: bytes) -> Message | None:
    if not re.fullmatch(rb"\$[A-Z]{5}(?:,[^*\r\n]*)?\*[0-9a-fA-F]{2}", line):
        raise ValueError
    body = line[1:-3]
    if reduce(xor, body) != int(line[-2:], 16):
        raise ValueError
    fields = body.decode("ascii").split(",")
    system, kind = fields[0][:2], fields[0][2:]
    if system not in {"GN", "GP", "GL", "GA", "GB", "BD", "GQ"}:
        return None
    match kind:
        case "RMC":
            return _fix(fields)
        case "GGA":
            return _geometry(fields)
        case "GSA":
            if len(fields) < 18 or fields[1] not in {"A", "M"}:
                raise ValueError
            return Active(
                _integer(fields[2], 1, 3),
                tuple(_integer(n, 1, 999) for n in fields[3:15] if n),
            )
        case "GSV":
            return _sky(system, fields)
        case _:
            return None


class Stream:
    rejected: int = 0
    _pending: bytes = b""

    def feed(self, chunk: bytes) -> list[Message]:
        messages: list[Message] = []
        lines = (self._pending + chunk).split(b"\n")
        self._pending = b""
        for index, line in enumerate(lines):
            start = line.rfind(b"$")
            if start < 0:
                continue
            self.rejected += line.count(b"$") - 1
            line = line[start:]
            if len(line) > 160:
                self.rejected += 1
            elif index == len(lines) - 1:
                self._pending = line
            else:
                try:
                    message = _parse(line.removesuffix(b"\r"))
                except (ValueError, IndexError):
                    self.rejected += 1
                else:
                    if message is not None:
                        messages.append(message)
        return messages
