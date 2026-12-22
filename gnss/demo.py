import math
from datetime import UTC, datetime, timedelta

from gnss.nmea import Active, Fix, Geometry, Message, Part, Satellite
from gnss.receiver import Phase
from gnss.session import Session

START = datetime(2025, 6, 1, 10, tzinfo=UTC)
SKY = (
    (1, 58, 28, 42),
    (3, 28, 65, 37),
    (6, 13, 132, 21),
    (8, 36, 162, 32),
    (10, 73, 217, 46),
    (14, 26, 231, 33),
    (19, 47, 308, 39),
    (22, 6, 346, 0),
    (66, 18, 8, 33),
    (67, 55, 111, 41),
    (68, 8, 96, 22),
    (70, 17, 196, 29),
    (73, 23, 284, 40),
    (78, 4, 317, 0),
    (81, 58, 251, 37),
    (85, 12, 46, 26),
)


def _sample(index: int, *, include_sky: bool = False) -> list[Message]:
    t = index / 10
    utc = START + timedelta(seconds=t)
    angle = t * math.tau / 74
    east = 36 * math.sin(angle) + 7 * math.sin(3 * angle + 1)
    north = 18 * math.sin(2 * angle) + 4 * math.sin(5 * angle)
    dx = 36 * math.cos(angle) + 21 * math.cos(3 * angle + 1)
    dy = 36 * math.cos(2 * angle) + 20 * math.cos(5 * angle)
    speed = math.hypot(dx, dy) * math.tau / 74 * 3.6
    fix = Fix(
        utc,
        35.68136 + north / 111195,
        139.76544 + east / 90323,
        speed,
        math.degrees(math.atan2(dx, dy)) % 360,
    )
    used = tuple(n for n, _, _, level in SKY if level >= 30)
    messages: list[Message] = [
        fix,
        Geometry(utc.time(), len(used), 0.91, 12 + math.cos(angle)),
    ]
    if include_sky or index % 10 == 0:
        messages.append(Active(3, used))
        for system, rows in (("GP", SKY[:8]), ("GL", SKY[8:])):
            for page in range(2):
                group = tuple(
                    Satellite(
                        system,
                        n,
                        elev,
                        (az + int(t / 8)) % 360,
                        level + round(4 * math.sin(n + t / 3)) if level else None,
                    )
                    for n, elev, az, level in rows[page * 4 : page * 4 + 4]
                )
                messages.append(Part(system, 2, page + 1, 8, group))
    return messages


class Demo:
    phase: Phase = Phase.IDLE
    detail: str = ""
    _start: float = 0
    _index: int = -1

    def __init__(self) -> None:
        self.session: Session = Session()

    def start(self, now: float) -> None:
        self.phase = Phase.LIVE
        self._start = now - max(60, (self._index + 1) / 10)
        self.tick(now)

    def tick(self, now: float) -> None:
        if self.phase == Phase.IDLE:
            return
        end = round((now - self._start) * 10)
        for index in range(max(self._index + 1, end - 600), end + 1):
            sample = _sample(index, include_sky=self.session.received is None)
            lag = 118 + 16 * math.sin(index / 24) + index * 17 % 19
            if index % 173 == 0:
                lag += 56
            read = START + timedelta(seconds=index / 10, milliseconds=lag)
            self.session.observe(sample, index / 10 - 60, read_utc=read)
            self._index = index

    def pause(self) -> None:
        self.phase = Phase.IDLE

    def stop(self) -> None:
        self.pause()
        self.session.disconnect()
