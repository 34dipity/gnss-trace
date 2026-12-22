import errno
import socket
import unittest
from datetime import UTC, datetime, timedelta

from gi.repository import Gio, GLib
from test_nmea import GGA, RMC, VOID, sentence

from gnss.receiver import Device, Discovery, Phase, Receiver, clock, paired_devices

DEVICE = Device("DG-PRO1S01", "02:00:00:00:00:01")


class DiscoveryTests(unittest.TestCase):
    def test_only_matching_paired_devices_with_valid_addresses(self) -> None:
        props = {"Paired": True, "Name": DEVICE.name, "Address": DEVICE.address}
        rows = [
            props,
            dict(props, Name="DG-PR01S02", Address="02:00:00:00:00:02"),
            dict(props, Paired=False),
            dict(props, Paired=1),
            dict(props, Name="DG-PRO1RW"),
            dict(props, Name="DG-PRO1S trick"),
            dict(props, Address="invalid"),
            dict(props, Address=123),
            dict(props, Name=False),
            {},
            None,
        ]
        result = paired_devices(
            {str(i): {"org.bluez.Device1": p} for i, p in enumerate(rows)}
        )
        self.assertEqual(result, [DEVICE, Device("DG-PR01S02", "02:00:00:00:00:02")])
        self.assertEqual(paired_devices(None), [])
        self.assertEqual(paired_devices({"bad": None}), [])


class ReceiverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.requests: list[tuple[Gio.Cancellable, Discovery]] = []
        self.dials: list[tuple[str, int]] = []
        self.peers: list[socket.socket] = []
        self.link: Receiver = Receiver(self.discover, self.dial)
        self.addCleanup(self.link.stop)

    def discover(self, cancel: Gio.Cancellable, ready: Discovery) -> None:
        self.requests.append((cancel, ready))

    def dial(self, address: str, channel: int) -> socket.socket:
        self.dials.append((address, channel))
        self.assertEqual((address, channel), (DEVICE.address, 1))
        reader, writer = socket.socketpair()
        reader.setblocking(False)
        writer.settimeout(1)
        self.peers.append(writer)
        self.addCleanup(writer.close)
        self.addCleanup(reader.close)
        return reader

    def start(self) -> None:
        self.link.start(0)
        self.requests[-1][1]([DEVICE])
        self.link.tick(0.1)

    def test_readable_stream_timestamps_the_read_that_finishes_a_sentence(self) -> None:
        sent = datetime(1994, 3, 23, 12, 35, 19, 100000, tzinfo=UTC)
        times = [sent, sent + timedelta(milliseconds=140)]
        link = Receiver(self.discover, self.dial, read_clock=lambda: times.pop(0))
        self.addCleanup(link.stop)
        link.start(clock())
        self.requests[-1][1]([DEVICE])
        wire = sentence(RMC)
        self.peers[-1].sendall(wire[:-1])
        context = GLib.MainContext.default()
        for _ in range(20):
            if len(times) == 1:
                break
            context.iteration(False)
        self.assertEqual(len(times), 1)
        self.assertIsNone(link.session.fix)
        second = sentence(RMC.replace("19.10", "19.20"))
        self.peers[-1].sendall(wire[-1:] + sentence(GGA) + second)
        for _ in range(20):
            if len(link.session.track) == 2:
                break
            context.iteration(False)
        self.assertEqual(len(link.session.track), 2)
        for point in link.session.track:
            self.assertEqual(point.read_utc, sent + timedelta(milliseconds=140))
        self.assertEqual(link.session.track[0].altitude, 545.4)
        self.assertFalse(times)
        link.stop()
        self.assertEqual(self.peers[-1].recv(1), b"")
        for _ in range(5):
            context.iteration(False)
        self.assertEqual(link.phase, Phase.IDLE)

    def test_connect_receive_stale_and_disconnect(self) -> None:
        self.start()
        self.assertEqual(self.link.phase, Phase.WAITING)
        writer = self.peers[0]
        writer.sendall(sentence(VOID))
        self.link.tick(0.5)
        self.assertEqual(self.link.phase, Phase.SEARCHING)
        writer.sendall(sentence(RMC) + sentence(GGA))
        self.link.tick(1)
        self.assertEqual(self.link.phase, Phase.LIVE)
        self.assertIsNotNone(self.link.session.fix)
        self.link.tick(3)
        self.assertEqual(self.link.phase, Phase.STALE)
        self.assertIsNone(self.link.session.fix)
        writer.sendall(sentence(RMC.replace("19.10", "22.10")))
        self.link.tick(4)
        self.assertEqual(self.link.phase, Phase.LIVE)
        writer.close()
        self.link.tick(5)
        self.assertEqual(self.link.phase, Phase.ERROR)
        self.assertIsNone(self.link.session.fix)
        self.assertEqual(len(self.link.session.track), 2)
        self.start()
        self.assertEqual(self.link.phase, Phase.WAITING)
        self.link.stop()
        self.link.stop()
        self.assertEqual(self.link.phase, Phase.IDLE)
        self.assertEqual(self.peers[-1].recv(1), b"")

    def test_late_discovery_after_cancel_cannot_reconnect(self) -> None:
        self.link.start(0)
        cancel, complete = self.requests[0]
        self.link.stop()
        self.assertTrue(cancel.is_cancelled())
        self.link.start(1)
        complete([DEVICE])
        self.assertEqual(self.link.phase, Phase.FINDING)
        self.assertEqual(self.dials, [])
        self.link.tick(15.99)
        self.assertEqual(self.link.phase, Phase.FINDING)
        self.link.tick(16)
        self.assertEqual(self.link.phase, Phase.ERROR)
        self.requests[1][1]([DEVICE])
        self.assertEqual(self.dials, [])

    def test_diagnostic_reports_counts_without_identifiers_or_positions(self) -> None:
        from gnss.diagnose import summary

        self.start()
        self.peers[0].sendall(sentence(RMC) + sentence(GGA))
        self.link.tick(1)
        report = summary(self.link)
        self.assertIn("fixes=1", report)
        self.assertIn("used=7", report)
        self.assertNotIn(DEVICE.address, report)
        self.assertNotIn("48.117", report)
        self.assertNotIn("11.516", report)

    def test_missing_ambiguous_or_unavailable_service(self) -> None:
        for result in ([], [DEVICE, DEVICE], None):
            self.link.start(0)
            self.requests[-1][1](result)
            self.assertEqual(self.link.phase, Phase.ERROR)
            self.assertTrue(self.link.detail)
        self.assertEqual(self.dials, [])

    def test_busy_channel_retries_without_blocking_and_can_be_canceled(self) -> None:
        attempts: list[str] = []

        def busy(address: str, channel: int) -> socket.socket:
            attempts.append(address)
            if len(attempts) < 3:
                raise OSError(errno.EBUSY, "busy")
            return self.dial(address, channel)

        link = Receiver(self.discover, busy)
        self.addCleanup(link.stop)
        link.start(0)
        self.requests[-1][1]([DEVICE])
        self.assertEqual(link.phase, Phase.RETRYING)
        link.tick(0.1)
        self.assertEqual(attempts, [DEVICE.address])
        link.stop()
        link.tick(1)
        self.assertEqual(len(attempts), 1)
        link.start(2)
        self.requests[-1][1]([DEVICE])
        link.tick(3)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(link.phase, Phase.WAITING)

    def test_a_reset_before_data_retries_but_an_established_loss_stops(self) -> None:
        def reset(address: str, channel: int) -> socket.socket:
            if not self.dials:
                self.dials.append((address, channel))
                raise ConnectionResetError(errno.ECONNRESET, "reset")
            return self.dial(address, channel)

        link = Receiver(self.discover, reset)
        self.addCleanup(link.stop)
        link.start(0)
        self.requests[-1][1]([DEVICE])
        self.assertEqual(link.phase, Phase.RETRYING)
        link.tick(0.49)
        self.assertEqual(len(self.dials), 1)
        link.tick(0.5)
        self.assertEqual(link.phase, Phase.WAITING)
        self.peers[0].sendall(sentence(RMC)[:16])
        self.peers[0].close()
        link.tick(0.6)
        self.assertEqual(link.phase, Phase.RETRYING)
        link.tick(1.6)
        self.peers[1].sendall(sentence(RMC)[16:])
        link.tick(1.7)
        self.assertEqual(link.phase, Phase.WAITING)
        self.peers[1].sendall(sentence(RMC))
        link.tick(1.8)
        self.assertEqual(link.phase, Phase.LIVE)
        self.peers[1].close()
        link.tick(1.9)
        self.assertEqual(link.phase, Phase.ERROR)
        link.tick(20)
        self.assertEqual(len(self.dials), 3)

    def test_persistent_busy_error_has_a_retry_bound(self) -> None:
        def busy(address: str, channel: int) -> socket.socket:
            self.dials.append((address, channel))
            raise OSError(errno.EBUSY, "busy")

        link = Receiver(self.discover, busy)
        link.start(0)
        self.requests[-1][1]([DEVICE])
        for step in range(50):
            link.tick(step / 10)
        self.assertEqual(link.phase, Phase.ERROR)
        self.assertEqual(len(self.dials), 4)
        self.assertTrue(link.detail)

    def test_refused_connection_and_empty_stream_are_recoverable(self) -> None:
        def refuse(address: str, channel: int) -> socket.socket:
            self.assertEqual((address, channel), (DEVICE.address, 1))
            raise ConnectionRefusedError

        link = Receiver(self.discover, refuse)
        link.start(0)
        self.requests[-1][1]([DEVICE])
        self.assertEqual(link.phase, Phase.ERROR)
        self.assertNotIn(DEVICE.address, link.detail)
        self.start()
        self.peers[0].sendall(b"not NMEA\n")
        self.link.tick(20)
        self.assertEqual(self.link.phase, Phase.ERROR)
        self.assertEqual(self.peers[0].recv(1), b"")
