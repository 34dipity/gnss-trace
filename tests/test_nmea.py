import unittest
from datetime import UTC, datetime

from gnss.nmea import Active, Fix, Geometry, Lost, Part, Stream


def sentence(body: str) -> bytes:
    check = 0
    for byte in body.encode():
        check ^= byte
    return f"${body}*{check:02X}\r\n".encode()


RMC = "GNRMC,123519.10,A,4807.03800,N,01131.00000,E,022.4,084.4,230394,,,A"
GGA = "GNGGA,123519.10,4807.03800,N,01131.00000,E,1,07,0.91,545.4,M,46.9,M,,"
GSA = "GNGSA,A,3,04,05,09,12,24,25,29,31,,,,,1.8,1.0,1.5"
GSV = "GPGSV,2,1,05,01,40,083,41,02,17,308,42,03,13,172,,04,09,301,39"
TAIL = "GPGSV,2,2,05,05,67,111,49"
GL = "GLGSV,1,1,02,67,53,202,40,82,23,124,30"
VOID = "GNRMC,123519.20,V,,,,,,,230394,,,N"


class MessageTests(unittest.TestCase):
    def test_known_checksum_and_coordinates(self) -> None:
        wire = (
            b"$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\r\n"
        )
        (value,) = Stream().feed(wire)
        self.assertIsInstance(value, Fix)
        if isinstance(value, Fix):
            self.assertAlmostEqual(value.latitude, 48.1173)
            self.assertAlmostEqual(value.longitude, 11 + 31 / 60)
            self.assertEqual(value.utc, datetime(1994, 3, 23, 12, 35, 19, tzinfo=UTC))
            if value.speed is None:
                self.fail("Expected a speed in km/h")
            self.assertAlmostEqual(value.speed, 41.4848)
            self.assertEqual(value.course, 84.4)

    def test_stream_is_independent_of_packet_boundaries(self) -> None:
        wire = b"".join(map(sentence, [RMC, GGA, GSA, GSV, TAIL, GL, VOID]))
        expected = Stream().feed(wire)
        self.assertEqual(
            list(map(type, expected)),
            [Fix, Geometry, Active, Part, Part, Part, Lost],
        )
        for index in range(len(wire) + 1):
            stream = Stream()
            self.assertEqual(
                stream.feed(wire[:index]) + stream.feed(wire[index:]),
                expected,
            )

    def test_southern_western_point_and_empty_course(self) -> None:
        body = RMC.replace(",N,", ",S,").replace(",E,", ",W,").replace("084.4", "")
        (value,) = Stream().feed(sentence(body))
        self.assertIsInstance(value, Fix)
        if isinstance(value, Fix):
            self.assertAlmostEqual(value.latitude, -48.1173)
            self.assertLess(value.longitude, 0)
            self.assertEqual(value.utc.microsecond, 100000)
            self.assertIsNone(value.course)

    def test_missing_values_are_not_zero(self) -> None:
        values = Stream().feed(sentence(GSV) + sentence(GSA) + sentence(GGA))
        part, active, geo = values
        self.assertIsInstance(part, Part)
        if isinstance(part, Part):
            self.assertIsNone(part.satellites[2].signal)
            self.assertEqual(part.satellites[0].azimuth, 83)
        self.assertEqual(active, Active(3, (4, 5, 9, 12, 24, 25, 29, 31)))
        self.assertIsInstance(geo, Geometry)
        if isinstance(geo, Geometry):
            self.assertEqual((geo.used, geo.hdop, geo.altitude), (7, 0.91, 545.4))

    def test_invalid_fixes(self) -> None:
        for body in [VOID, "GNGGA,123520.00,,,,,0,00,99.99,,,,,,"]:
            self.assertEqual(Stream().feed(sentence(body)), [Lost()])

    def test_rejects_malformed_fields_even_with_valid_checksum(self) -> None:
        for body in [
            RMC.replace("4807", "4860"),
            RMC.replace("4807", "9001"),
            RMC.replace("01131", "18001"),
            RMC.replace("01131", "01132e2"),
            RMC.replace(",N,", ",W,"),
            RMC.replace("022.4", "nan"),
            RMC.replace("123519", "246060"),
            RMC.replace("230394", "310294"),
            RMC.replace("084.4", "400"),
            RMC.replace("022.4", "-1"),
            GGA.replace("545.4", "inf"),
            GGA.replace("0.91", "-2"),
            GL.replace("53,202", "91,202"),
            GL.replace("202", "360"),
            GL.replace(",1,1,", ",0,1,"),
            GL.replace(",1,1,", ",1,2,"),
            GL.replace("02,67", "03,67"),
            GSA.replace(",3,", ",4,"),
            "GNRMC,123519,A",
            "GNGGA",
            "GPGSV",
            "GNGSA",
        ]:
            with self.subTest(body=body):
                stream = Stream()
                self.assertEqual(stream.feed(sentence(body)), [])
                self.assertEqual(stream.rejected, 1)

    def test_corruption_recovers_without_growing_the_buffer(self) -> None:
        stream = Stream()
        bad = sentence(RMC).replace(b"123519", b"123520")
        self.assertEqual(stream.feed(bad + b"$" + b"a" * 100000), [])
        self.assertEqual(stream.rejected, 2)
        self.assertEqual(stream.feed(b"\xff$noise" + sentence(VOID)), [Lost()])
        self.assertEqual(stream.feed(sentence("GNVTG,1.0,T")), [])
        self.assertEqual(stream.rejected, 3)

    def test_binary_noise_cannot_hide_the_next_complete_message(self) -> None:
        data = bytes(range(256)) * 4
        stream = Stream()
        for size in range(512):
            stream.feed(data[size : size * 2])
            self.assertEqual(stream.feed(sentence(VOID)), [Lost()])
