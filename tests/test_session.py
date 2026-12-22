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

    def test_private_gpx_has_utc_and_does_not_draw_across_gaps(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test track.gpx"
            with self.assertRaises(ValueError):
                save_track(path, ())
            self.assertFalse(path.exists())
            self.session.feed(packet(RMC, GGA, VOID, RMC.replace("19.10", "19.30")), 0)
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
            with self.assertRaises(FileExistsError):
                save_track(path, tuple(self.session.track)[1:])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(folder).iterdir()), [path])
