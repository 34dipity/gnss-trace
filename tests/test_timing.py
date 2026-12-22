import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from gnss.demo import Demo
from gnss.nmea import Fix
from gnss.session import Point
from gnss.timing import (
    JST,
    LeapSeconds,
    gps_elapsed,
    gps_offset,
    load_leaps,
    read_deltas,
)

# The entries cover January 1980 through January 2017.
LIST = """# Test data in NTP seconds
#@ 4023129600
2524521600 19 # 1 Jan 1980
2571782400 20
2603318400 21
2634854400 22
2698012800 23
2776982400 24
2840140800 25
2871676800 26
2918937600 27
2950473600 28
2982009600 29
3029443200 30
3076704000 31
3124137600 32
3345062400 33
3439756800 34
3550089600 35
3644697600 36
3692217600 37
"""
EPOCH = datetime(1980, 1, 6, tzinfo=UTC)
EXPIRY = datetime(2027, 6, 28, tzinfo=UTC)
LEAP = datetime(2017, 1, 1, tzinfo=UTC)
TICK = timedelta(microseconds=1)


class ClockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.leaps: LeapSeconds = LeapSeconds.parse(LIST)

    def test_atomic_time_to_gps_with_both_leap_directions(self) -> None:
        self.assertEqual(gps_elapsed(0, gps_offset(19)), 0)
        self.assertEqual(gps_elapsed(123456, gps_offset(37)), 18123456)
        self.assertEqual(gps_elapsed(987654321, gps_offset(18)), 986654321)

    def test_full_week_at_epoch_and_rollovers(self) -> None:
        self.assertIsNone(self.leaps.gps(EPOCH - TICK))
        for date, week, offset in (
            (EPOCH, 0, 0),
            (datetime(1999, 8, 21, 23, 59, 47, tzinfo=UTC), 1024, 13),
            (datetime(2019, 4, 6, 23, 59, 42, tzinfo=UTC), 2048, 18),
        ):
            reading = self.leaps.gps(date)
            if reading is None:
                self.fail("Expected a conversion")
            self.assertEqual((reading.week, reading.week_us), (week, 0))
            self.assertEqual(reading.offset, offset)
            self.assertEqual(reading.time.time().isoformat(), "00:00:00")
            self.assertIsNone(reading.time.tzinfo)
            if week:
                prior = self.leaps.gps(date - TICK)
                if prior is None:
                    self.fail("Expected the preceding week")
                self.assertEqual((prior.week, prior.week_us), (week - 1, 604799999999))

    def test_japan_date_and_gps_leap_boundary(self) -> None:
        utc = datetime(2025, 12, 31, 15, 0, 0, 120000, tzinfo=UTC)
        self.assertEqual(
            utc.astimezone(JST).isoformat(), "2026-01-01T00:00:00.120000+09:00"
        )
        before, after = self.leaps.gps(LEAP - TICK), self.leaps.gps(LEAP)
        if not before or not after:
            self.fail("Expected both sides of the leap")
        self.assertEqual(before.time.isoformat(), "2017-01-01T00:00:16.999999")
        self.assertEqual(after.time.isoformat(), "2017-01-01T00:00:18")
        self.assertEqual(after.week_us - before.week_us, 1000001)
        self.assertEqual(after.week_us, 18000000)
        self.assertEqual(after.week, 1930)

    def test_missing_invalid_and_expired_data(self) -> None:
        self.assertIsNotNone(self.leaps.gps(EXPIRY - TICK))
        self.assertIsNone(self.leaps.gps(EXPIRY))
        self.assertIsNone(self.leaps.gps(EXPIRY + TICK))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "leap-seconds.list"
            self.assertIsNone(load_leaps(path))
            for raw in (
                "",
                "#@ 4023129600",
                LIST.replace("#@", "#"),
                LIST + "#@ 4023129600\n",
                LIST.replace("4023129600", "3692217600"),
                "#@ 4023129600\n2524521600 18",
                "#@ 4023129600\n2524521600 20",
                "#@ 4023129600\n2524521600 19\n2571782400 21",
                "#@ 4023129600\n2524521600 19\n2571782400 19",
                LIST.replace("2524521600 19", "2524521600 20"),
                LIST.replace("2524521600 19", "2524521600 18"),
                LIST.replace("2524521600", "2571782400"),
                LIST.replace("2524521600", "2525558400"),
                LIST.replace("3692217600", "3692217601"),
                LIST.replace("3692217600", "3644697600"),
                LIST.replace("3692217600", "3600000000"),
                LIST.replace("3692217600", "999999999999999"),
                LIST.replace("37", "39"),
                LIST + "corrupt",
            ):
                with self.subTest(text=raw):
                    path.write_text(raw, encoding="utf-8")
                    self.assertIsNone(load_leaps(path))
            path.write_text(LIST, encoding="utf-8")
            self.assertEqual(load_leaps(path), self.leaps)

    def test_negative_leap_keeps_the_sign(self) -> None:
        table = LeapSeconds.parse(LIST + "3944678400 36\n")
        later = table.gps(datetime(2025, 6, 1, tzinfo=UTC))
        if later is None:
            self.fail("Expected a conversion")
        self.assertEqual(later.offset, 17)
        hypothetical = LeapSeconds.parse("#@ 4023129600\n2524521600 19\n2571782400 18")
        reading = hypothetical.gps(LEAP)
        if reading is None:
            self.fail("Expected an offset below the epoch value")
        self.assertEqual(reading.offset, -1)

    def test_demo_compares_simulated_reads_to_simulated_fixes(self) -> None:
        demo = Demo()
        demo.start(90)
        samples = read_deltas(demo.session.track)
        self.assertEqual(len(samples), 600)
        self.assertEqual(samples[0][0], -59.9)
        self.assertEqual(samples[-1][0], 0)
        values = {delta for _, delta in samples}
        self.assertGreater(len(values), 40)
        self.assertTrue(0 < min(values) < max(values) < 300000)

    def test_computer_clock_can_step_back_while_fixes_advance(self) -> None:
        points = [point(0, read=0.15), point(1, read=-2), point(2, read=-1.96)]
        self.assertEqual(
            read_deltas(points),
            ((-2, 150000), (-1, -3000000), (0, -3960000)),
        )

    def test_signed_deltas_skip_missing_reads_and_earlier_segments(self) -> None:
        self.assertEqual(read_deltas([]), ())
        points = [
            point(0, segment=0),
            point(1, read=0.999999),
            point(2, read=2.125),
            point(3, read=3),
        ]
        self.assertEqual(read_deltas(points), ((-2, -1), (-1, 125000), (0, 0)))
        self.assertEqual(read_deltas([*points, replace(point(4), read_utc=None)]), ())


def point(seconds: float, *, segment: int = 1, read: float = 0) -> Point:
    utc = LEAP + timedelta(seconds=seconds)
    return Point(
        Fix(utc, 0, 0, None, None), segment, read_utc=LEAP + timedelta(seconds=read)
    )
