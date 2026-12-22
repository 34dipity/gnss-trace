import stat
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import hypot
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from test_nmea import GGA, GL, GSA, GSV, RMC, TAIL, VOID, sentence

from gnss.nmea import Active, Fix
from gnss.session import Session, offset, save_track


def packet(*messages: str) -> bytes:
    return b"".join(map(sentence, messages))


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session: Session = Session()

    def test_weak_sky_and_duplicate_satellites(self) -> None:
        self.session.feed(
            packet("GPGSV,1,1,03,01,00,000,10,02,00,000,20,03,00,000,30"), 0
        )
        self.assertIsNone(self.session.strength)
        self.session.feed(packet(GSV, TAIL.replace("05,67", "04,67")), 1)
        self.assertEqual(len(self.session.satellites), 3)

    def test_repeated_pages_and_changing_counts_invalidate_a_cycle(self) -> None:
        self.session.feed(packet(GSV.replace(",05,", ",06,"), TAIL), 0)
        self.assertEqual(self.session.satellites, ())
        first = GSV.replace("2,1,05", "3,1,09")
        second = "GPGSV,3,2,09,05,01,000,21,06,02,001,24,07,03,002,34,08,04,003,31"
        last = "GPGSV,3,3,09,09,01,000,45"
        self.session.feed(packet(first, second, second, last), 1)
        self.assertEqual(self.session.satellites, ())
        self.session.feed(packet(first, second, last), 2)
        self.assertEqual(len(self.session.satellites), 9)

    def test_epoch_boundaries_are_independent_of_packet_arrival(self) -> None:
        self.session.feed(packet(RMC, GGA, RMC.replace("19.10", "19.60")), 0)
        self.assertIsNone(self.session.readout)
        before = self.session.track[-1]
        self.session.feed(packet(RMC.replace("19.10", "21.60")), 0)
        self.assertNotEqual(self.session.track[-1].segment, before.segment)
        self.assertIsNone(self.session.rate)

    def test_signal_ids_do_not_mix_pages_or_count_a_satellite_twice(self) -> None:
        self.session.feed(packet(GSV + ",1", TAIL + ",5"), 0)
        self.assertEqual(self.session.satellites, ())
        self.session.feed(packet(TAIL + ",1"), 0.1)
        self.assertEqual(len(self.session.satellites), 5)
        self.session.feed(packet("GPGSV,1,1,02,01,40,083,35,06,20,231,46,5"), 1)
        self.assertEqual(len(self.session.satellites), 6)
        self.assertEqual(self.session.strength, (49 + 46 + 42 + 41) / 4)
        self.session.expire(3.1)
        self.assertEqual([s.number for s in self.session.satellites], [1, 6])
        self.assertIsNone(self.session.strength)

    def test_supported_update_rates_in_batches_across_midnight(self) -> None:
        start = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)
        for rate in (1, 10, 18):
            session = Session()
            bodies = []
            for i in range(4 * rate + 1):
                t = start + timedelta(seconds=i / rate)
                body = RMC.replace("123519.10", f"{t:%H%M%S.%f}")
                bodies.append(body.replace("230394", f"{t:%d%m%y}"))
            packet_bytes = packet(*bodies)
            for i in range(0, len(packet_bytes), 217):
                session.feed(packet_bytes[i : i + 217], i / 10000)
            self.assertEqual(len(session.track), len(bodies))
            self.assertEqual(session.stream.rejected, 0)
            self.assertEqual(session.track[-1].fix.utc, start + timedelta(seconds=4))
            self.assertAlmostEqual(session.rate or 0, rate, places=4)
            self.assertEqual(session.track[-1].segment, 0)

    def test_sparse_geometry_does_not_leak_into_other_epochs(self) -> None:
        self.session.feed(packet(RMC, GGA, GSA), 0)
        self.assertIsNotNone(self.session.fix)
        self.assertIsNotNone(self.session.geometry)
        self.assertEqual(self.session.dimension, 3)
        self.assertEqual(self.session.track[-1].altitude, 545.4)
        self.session.feed(packet(RMC.replace("19.10", "19.20")), 0.1)
        self.assertIsNone(self.session.track[-1].altitude)
        self.assertIsNone(self.session.geometry)
        self.session.feed(packet(GGA.replace("19.10", "19.20")), 0.1)
        self.assertIsNotNone(self.session.geometry)
        self.session.expire(2.099)
        self.assertIsNotNone(self.session.fix)
        self.session.expire(2.1)
        self.assertIsNone(self.session.fix)
        self.assertIsNone(self.session.geometry)
        self.assertIsNone(self.session.dimension)

    def test_invalid_and_duplicate_points(self) -> None:
        self.session.feed(packet(GGA, RMC, RMC), 1)
        self.assertEqual(len(self.session.track), 1)
        self.assertEqual(self.session.track[0].altitude, 545.4)
        self.session.feed(packet(VOID), 1.1)
        self.assertIsNone(self.session.fix)
        self.session.feed(packet(RMC.replace("19.10", "19.30")), 1.2)
        self.assertEqual(len(self.session.track), 2)
        self.assertNotEqual(
            self.session.track[0].segment, self.session.track[1].segment
        )

    def test_last_matched_geometry_only_bridges_a_short_packet_gap(self) -> None:
        self.session.feed(packet(RMC, GGA), 0)
        geo = self.session.geometry
        self.session.feed(packet(RMC.replace("19.10", "19.20")), 0.1)
        self.assertIsNone(self.session.geometry)
        self.assertEqual(self.session.readout, geo)
        self.assertIsNone(self.session.track[-1].altitude)
        self.session.feed(packet(RMC.replace("19.10", "19.70")), 0.6)
        self.assertIsNone(self.session.readout)
        self.session.feed(packet(GGA.replace("19.10", "19.70")), 0.6)
        self.assertEqual(self.session.readout, self.session.geometry)
        self.session.feed(packet(VOID), 0.7)
        self.assertIsNone(self.session.readout)

    def test_active_lists_merge_per_epoch_and_identify_partial_sky(self) -> None:
        self.session.feed(packet(RMC, GGA, GSV, TAIL), 0)
        self.session.observe([Active(3, (1, 4))], 0)
        self.session.observe([Active(3, (67, 82))], 0.05)
        self.assertEqual(self.session.used, {1, 4, 67, 82})
        self.assertTrue(self.session.partial_sky)
        self.session.feed(packet(GL), 0.06)
        self.assertFalse(self.session.partial_sky)
        self.session.feed(packet(RMC.replace("19.10", "20.10")), 1)
        self.session.observe([Active(3, (1, 3, 4))], 1)
        self.assertEqual(self.session.used, {1, 3, 4})
        self.session.observe([Active(3, (65,))], 1)
        self.assertTrue(self.session.partial_sky)
        self.session.disconnect()
        self.assertFalse(self.session.partial_sky)

    def test_receiver_rate_uses_position_epochs_even_if_delivered_in_batches(
        self,
    ) -> None:
        self.session.feed(
            packet(*(RMC.replace("19.10", f"19.{n}0") for n in range(10))),
            0,
        )
        self.assertAlmostEqual(self.session.rate or 0, 10)
        self.session.feed(packet(RMC.replace("19.10", "23.10")), 3)
        self.assertIsNone(self.session.rate)
        self.assertNotEqual(
            self.session.track[-1].segment, self.session.track[0].segment
        )

    def test_publish_complete_constellations_only(self) -> None:
        self.session.feed(packet(TAIL, GSV, GL), 1)
        self.assertEqual(len(self.session.satellites), 2)
        self.session.feed(packet(TAIL, GSA), 1.1)
        self.assertEqual(len(self.session.satellites), 7)
        self.assertIn(5, self.session.used)
        self.assertEqual(self.session.strength, (49 + 42 + 41 + 40) / 4)
        self.session.feed(packet(GSV, GSV), 2)
        self.assertEqual(len(self.session.satellites), 7)
        self.session.expire(4.2)
        self.assertEqual(self.session.satellites, ())
        self.assertIsNone(self.session.strength)
        self.assertFalse(self.session.used)
        self.session.feed(packet(TAIL), 6)
        self.assertEqual(self.session.satellites, ())

    def test_mark_tracks_signal_and_offset_without_changing_history(self) -> None:
        self.session.mark()
        self.assertIsNone(self.session.marked)
        self.session.feed(packet(RMC, GSV, TAIL), 0)
        self.session.mark()
        mark = self.session.marked
        if mark is None:
            self.fail("Expected a reference")
        self.assertEqual(mark.signal, 42.75)
        updated = RMC.replace("19.10", "19.20").replace("4807.038", "4807.039")
        self.session.feed(packet(updated), 0.1)
        self.assertEqual(self.session.marked, mark)
        self.assertEqual(len(self.session.track), 2)
        self.assertAlmostEqual(
            offset(mark.fix, self.session.track[-1].fix)[1], 1.853, 2
        )
        self.session.disconnect()
        self.assertIsNone(self.session.fix)
        self.assertEqual(len(self.session.track), 2)
        self.assertEqual(self.session.satellites, ())

    def test_dateline_short_arc_and_polar_coordinates(self) -> None:
        west = Fix(datetime(2026, 1, 1, tzinfo=UTC), 0, 179.999, 0, None)
        east = replace(west, longitude=-179.999)
        x, y = offset(west, east)
        self.assertAlmostEqual(x, 222.39, 1)
        self.assertAlmostEqual(y, 0)
        pole = replace(west, latitude=90)
        self.assertLess(hypot(*offset(pole, replace(pole, longitude=0))), 0.001)

    def test_bounded_history_and_discontinuities(self) -> None:
        session = Session(capacity=3)
        session.feed(packet(RMC), 0)
        for i in range(2, 6):
            session.feed(packet(RMC.replace("19.10", f"19.{i}0")), i / 10)
        self.assertEqual(len(session.track), 3)
        self.assertEqual(session.track[0].fix.utc.microsecond, 300000)
        session.disconnect()
        session.feed(packet(RMC.replace("19.10", "19.60")), 1)
        self.assertNotEqual(session.track[-1].segment, session.track[-2].segment)
        self.assertEqual(
            session.track[-1].fix.utc - session.track[-2].fix.utc,
            timedelta(milliseconds=100),
        )

    def test_gpx_rounding_keeps_longitudes_in_range_and_decimal_altitudes(self) -> None:
        edge = Fix(
            datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=UTC),
            -90,
            179.999999999,
            None,
            None,
        )
        self.session.observe([edge], 0)
        point = replace(self.session.track[0], altitude=0.00001)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "edge.gpx"
            save_track(path, (point,))
            data = path.read_text()
            self.assertIn('lon="-180.00000000"', data)
            self.assertIn("<ele>0.00001</ele>", data)
            self.assertIn("00:00:00.123456Z", data)

    def test_private_gpx_has_utc_and_does_not_draw_across_gaps(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test track.gpx"
            with self.assertRaises(ValueError):
                save_track(path, ())
            self.assertFalse(path.exists())
            received = datetime(2025, 5, 6, 6, 1, 3, tzinfo=UTC)
            self.session.feed(
                packet(RMC, GGA, VOID, RMC.replace("19.10", "19.30")),
                0,
                read_utc=received,
            )
            self.assertEqual(self.session.track[0].read_utc, received)
            save_track(path, tuple(self.session.track))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            # The exporter wrote the entire fixture in a private directory.
            root = ElementTree.parse(path).getroot()  # noqa: S314
            ns = "{http://www.topografix.com/GPX/1/1}"
            self.assertEqual(root.tag, ns + "gpx")
            segments = root.findall(f"{ns}trk/{ns}trkseg")
            self.assertEqual(len(segments), 2)
            first = segments[0][0]
            self.assertAlmostEqual(float(first.attrib["lat"]), 48.1173)
            self.assertEqual(first.findtext(ns + "ele"), "545.4")
            self.assertEqual(first.findtext(ns + "time"), "1994-03-23T12:35:19.100Z")
            before = path.read_bytes()
            self.assertNotIn(b"2025-05-06", before)
            with self.assertRaises(FileExistsError):
                save_track(path, tuple(self.session.track)[1:])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(folder).iterdir()), [path])
