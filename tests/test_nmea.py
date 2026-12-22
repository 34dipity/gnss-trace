import unittest
from datetime import UTC, datetime

from gnss.nmea import Active, Fix, Geometry, Lost, Message, Part, Stream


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
    def one(self, wire: bytes) -> Message:
        values = Stream().feed(wire)
        self.assertEqual(len(values), 1)
        return values[0]

    def test_zero_degree_coordinates_and_decimal_limits(self) -> None:
        body = "GPRMC,000000.0,A,0000.0,N,00000.0,W,0,359.9,010126,,,D,V"
        self.assertEqual(
            self.one(sentence(body)),
            Fix(datetime(2026, 1, 1, tzinfo=UTC), 0, 0, 0, 359.9),
        )
        self.reject(GGA.replace("545.4,M", "545.4,F"))

    def test_maximum_active_list_and_optional_signal_id(self) -> None:
        body = "GNGSA,A,3,01,02,03,04,05,06,07,08,09,10,11,12,1,1,1,1"
        self.assertEqual(self.one(sentence(body)), Active(3, tuple(range(1, 13))))
        for tail in ("", ",1", ",A"):
            part = self.one(sentence(GL + tail))
            if not isinstance(part, Part):
                self.fail("Missing signal group")
            self.assertEqual(part.signal_id, tail.lstrip(","))
            self.assertEqual(len(part.satellites), 2)
        self.reject(GL.replace("124,30", "124,100"), GL.replace(",1,1,", ",2,1,"))

    def test_bounded_line_recovers_the_next_valid_message(self) -> None:
        stream = Stream()
        frame = sentence("GNVTG," + "0" * 149)
        self.assertEqual(len(frame.removesuffix(b"\n")), 160)
        self.assertEqual(stream.feed(frame), [])
        self.assertEqual(stream.rejected, 0)
        too_long = sentence("GNVTG," + "0" * 150)
        self.assertEqual(stream.feed(too_long + sentence(VOID)), [Lost()])
        self.assertEqual(stream.rejected, 1)

    def reject(self, *bodies: str) -> None:
        for body in bodies:
            with self.subTest(body=body):
                stream = Stream()
                self.assertEqual(stream.feed(sentence(body)), [])
                self.assertEqual(stream.rejected, 1)

    def test_strict_coordinate_syntax_at_both_poles_and_the_dateline(self) -> None:
        for lat, lon, ns, ew in [(90, 180, "N", "E"), (-90, -180, "S", "W")]:
            body = RMC.replace("4807.03800,N", f"9000.00000,{ns}").replace(
                "01131.00000,E", f"18000.00000,{ew}"
            )
            fix = self.one(sentence(body))
            if not isinstance(fix, Fix):
                self.fail("Expected a valid endpoint")
            self.assertEqual((fix.latitude, fix.longitude), (lat, lon))
        self.reject(
            *(
                RMC.replace("4807.03800", val)
                for val in (
                    "48-0",
                    "48-0.0",
                    "480.1",
                    "4860.0",
                    "9000.00001",
                    "9100",
                    "4800.",
                    "4+00",
                    "000.00",
                    "00001.23",
                )
            ),
            RMC.replace("01131.00000", "18000.1"),
            RMC.replace("01131.00000", "01160"),
            RMC.replace("01131.00000", "18100"),
            GGA.replace("4807.03800", "48-0"),
            GGA.replace("01131.00000", "011-0"),
        )

    def test_rmc_modes_and_control_characters(self) -> None:
        for mode in ("A", "D", "F", "R"):
            self.assertIsInstance(self.one(sentence(RMC[:-1] + mode)), Fix)
        for mode in ("M", "N", "S", "E"):
            self.assertEqual(Stream().feed(sentence(RMC[:-1] + mode)), [Lost()])
        self.reject(
            RMC[:-1] + "Z",
            RMC + ",V,0",
            RMC.replace(",,,A", ",\0,,A"),
            RMC.replace(",,,A", ",\x7f,,A"),
            RMC.replace(",,,A", ",\t,,A"),
            GSA + ",7,8",
            GSA.replace("1.8", "abc"),
            GSA.replace("1.0", "-1"),
            GSA.replace("1.5", "NaN"),
            GSA + ",x",
            GL + ",not-a-signal",
        )

    def test_every_single_payload_bit_change_breaks_the_frame(self) -> None:
        for body in (RMC, GGA, GSA, GSV, TAIL):
            wire = sentence(body)
            for index in range(1, len(body) + 1):
                for bit in range(8):
                    change = bytearray(wire)
                    change[index] ^= 1 << bit
                    self.assertEqual(Stream().feed(bytes(change)), [])

    def test_valid_page_shapes_cover_zero_through_36_satellites(self) -> None:
        for count in range(37):
            pages = max(1, -(-count // 4))
            ids: list[int] = []
            for page in range(1, pages + 1):
                rows = "".join(
                    f",{n:02},00,000,00"
                    for n in range((page - 1) * 4 + 1, min(page * 4, count) + 1)
                )
                body = f"GPGSV,{pages},{page},{count:02}{rows}"
                part = self.one(sentence(body))
                if not isinstance(part, Part):
                    self.fail("Missing satellite report")
                ids.extend(s.number for s in part.satellites)
            self.assertEqual(ids, list(range(1, count + 1)))

    def test_known_checksum_and_coordinates(self) -> None:
        wire = (
            b"$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\r\n"
        )
        value = self.one(wire)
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
        value = self.one(sentence(body))
        self.assertIsInstance(value, Fix)
        if isinstance(value, Fix):
            self.assertAlmostEqual(value.latitude, -48.1173)
            self.assertLess(value.longitude, 0)
            self.assertEqual(value.utc.microsecond, 100000)
            self.assertIsNone(value.course)

    def test_missing_values_are_not_zero(self) -> None:
        values = Stream().feed(sentence(GSV) + sentence(GSA) + sentence(GGA))
        self.assertEqual(len(values), 3)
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

    def test_explicit_leap_second_is_skipped_without_relabeling_the_fix(self) -> None:
        stream = Stream()
        leap = RMC.replace("123519.10", "235960.50").replace("230394", "311216")
        after = RMC.replace("123519.10", "000000.00").replace("230394", "010117")
        self.assertEqual(stream.feed(sentence(leap)), [])
        self.assertEqual(stream.rejected, 1)
        messages = stream.feed(sentence(after))
        self.assertEqual(len(messages), 1)
        fix = messages[0]
        if not isinstance(fix, Fix):
            self.fail("Expected the first fix after midnight")
        self.assertEqual(fix.utc, datetime(2017, 1, 1, tzinfo=UTC))

    def test_binary_noise_cannot_hide_the_next_complete_message(self) -> None:
        data = bytes(range(256)) * 4
        stream = Stream()
        for size in range(512):
            stream.feed(data[size : size * 2])
            self.assertEqual(stream.feed(sentence(VOID)), [Lost()])
