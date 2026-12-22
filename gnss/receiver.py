import errno
import os
import re
import select
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum

from gi.repository import Gio, GLib

from gnss.session import FIX_TIMEOUT, Session


def clock() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def wall_clock() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Device:
    name: str
    address: str


type Discovery = Callable[[list[Device] | None], None]


def paired_devices(objects: object) -> list[Device]:
    devices: list[Device] = []
    if not isinstance(objects, dict):
        return devices
    for interfaces in objects.values():
        if not isinstance(interfaces, dict):
            continue
        device = interfaces.get("org.bluez.Device1")
        if not isinstance(device, dict) or device.get("Paired") is not True:
            continue
        name, address = device.get("Name"), device.get("Address")
        if (
            isinstance(name, str)
            and re.fullmatch("DG-PR[O0]1S[0-9]{0,4}", name)
            and isinstance(address, str)
            and re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", address)
        ):
            devices.append(Device(name, address))
    return devices


def discover(cancel: Gio.Cancellable, ready: Discovery) -> None:
    def found(bus: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
        try:
            reply = bus.call_finish(result)
        except GLib.Error:
            ready(None)
        else:
            ready(paired_devices(reply.get_child_value(0).unpack()))

    def query(_source: None, result: Gio.AsyncResult) -> None:
        try:
            bus = Gio.bus_get_finish(result)
        except GLib.Error:
            ready(None)
        else:
            bus.call(
                "org.bluez",
                "/",
                "org.freedesktop.DBus.ObjectManager",
                "GetManagedObjects",
                None,
                GLib.VariantType.new("(a{oa{sa{sv}}})"),
                Gio.DBusCallFlags.NONE,
                3000,
                cancel,
                found,
            )

    Gio.bus_get(Gio.BusType.SYSTEM, cancel, query)


def dial(address: str, channel: int) -> socket.socket:
    link = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    try:
        link.setblocking(False)
        error = link.connect_ex((address, channel))
        if error not in {0, errno.EINPROGRESS, errno.EAGAIN}:
            raise OSError(error, os.strerror(error))
    except OSError:
        link.close()
        raise
    return link


class Phase(Enum):
    IDLE = "Disconnected"
    FINDING = "Looking for a paired receiver"
    CONNECTING = "Connecting"
    RETRYING = "Waiting for the Bluetooth channel"
    WAITING = "Waiting for data"
    SEARCHING = "Waiting for a fix"
    LIVE = "Live"
    STALE = "Signal interrupted"
    ERROR = "Connection failed"


class Receiver:
    phase: Phase = Phase.IDLE
    detail: str = ""
    device: Device | None = None
    _cancel: Gio.Cancellable | None = None
    _link: socket.socket | None = None
    _watch: int | None = None
    _started: float = 0
    _connected: float = 0
    _attempt: int = 0
    _retry_at: float = 0
    _now: float = 0

    def __init__(
        self,
        lookup: Callable[[Gio.Cancellable, Discovery], None] = discover,
        connect: Callable[[str, int], socket.socket] = dial,
        *,
        read_clock: Callable[[], datetime] = wall_clock,
    ) -> None:
        self.session: Session = Session()
        self._lookup = lookup
        self._connect = connect
        self._read_clock = read_clock

    def start(self, now: float) -> None:
        if self.phase not in {Phase.IDLE, Phase.ERROR}:
            return
        self._started = self._now = now
        self._attempt = 0
        self.phase, self.detail = Phase.FINDING, ""
        cancel = Gio.Cancellable()
        self._cancel = cancel

        def accept(devices: list[Device] | None) -> None:
            if self._cancel is not cancel:
                return
            self._cancel = None
            if devices is None:
                self._fail("Check that the Bluetooth service is running.")
            elif not devices:
                self._fail("Pair the DG-PRO1S in Bluetooth settings, then connect.")
            elif len(devices) > 1:
                self._fail("More than one DG-PRO1S is paired.")
            elif self.device and devices[0].address != self.device.address:
                self._fail("Restart the app to switch receivers.")
            else:
                self.device = devices[0]
                self._open(self.device)

        self._lookup(cancel, accept)

    def _open(self, device: Device) -> None:
        self.phase = Phase.CONNECTING
        try:
            link = self._connect(device.address, 1)
            self._link = link
            self._watch_input(link)
        except OSError as error:
            self._failed_io(error)

    def _watch_input(self, link: socket.socket) -> None:
        def readable(_source: GLib.IOChannel, _event: GLib.IOCondition) -> bool:
            if self._link is link:
                self.tick(clock())
            return self._link is link

        io = GLib.IOCondition
        channel = GLib.IOChannel.unix_new(link.fileno())
        channel.set_close_on_unref(False)
        self._watch = GLib.io_add_watch(
            channel, GLib.PRIORITY_DEFAULT, io.IN | io.HUP | io.ERR | io.NVAL, readable
        )

    def _close_link(self) -> None:
        if self._watch is not None:
            GLib.source_remove(self._watch)
            self._watch = None
        if self._link:
            link, self._link = self._link, None
            link.close()

    def stop(self) -> None:
        self.phase, self.detail = Phase.IDLE, ""
        if self._cancel:
            pending, self._cancel = self._cancel, None
            pending.cancel()
        self.session.disconnect()
        self._close_link()

    def _fail(self, message: str) -> None:
        self.stop()
        self.phase = Phase.ERROR
        self.detail = message

    def _failed_io(self, error: OSError) -> None:
        if (
            self.phase in {Phase.CONNECTING, Phase.WAITING}
            and self.session.received is None
            and error.errno in {errno.EBUSY, errno.ECONNRESET}
            and self._attempt < 3
        ):
            self.session.disconnect()
            self._close_link()
            self._retry_at = self._now + 0.5 * 2**self._attempt
            self._attempt += 1
            self.phase = Phase.RETRYING
            return
        reason = os.strerror(error.errno) if error.errno else type(error).__name__
        self._fail(f"{reason}. Check power and close other GPS apps.")

    def tick(self, now: float) -> None:
        self._now = now
        if (
            self.phase in {Phase.FINDING, Phase.CONNECTING, Phase.RETRYING}
            and now - self._started >= 15
        ):
            self._fail("Connection timed out. Check power and Bluetooth.")
        if self.phase == Phase.RETRYING and now >= self._retry_at and self.device:
            self._open(self.device)
        link = self._link
        if link is None:
            return
        try:
            if self.phase == Phase.CONNECTING:
                if not select.select([], [link], [], 0)[1]:
                    return
                error = link.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if error:
                    raise OSError(error, os.strerror(error))
                self.phase, self._connected = Phase.WAITING, now
            for _ in range(16):
                try:
                    data = link.recv(4096)
                except BlockingIOError:
                    break
                if not data:
                    if self.phase == Phase.WAITING and self.session.received is None:
                        raise ConnectionResetError(errno.ECONNRESET, "No data")
                    self._fail("Receiver disconnected. Check power and reconnect.")
                    return
                self.session.feed(data, now, read_utc=self._read_clock())
        except OSError as error:
            self._failed_io(error)
            return

        self.session.expire(now)
        stamp = self.session.received
        if now - (self._connected if stamp is None else stamp) >= 10:
            self._fail("No valid NMEA data for 10 seconds. Reconnect the receiver.")
        elif stamp is None:
            self.phase = Phase.WAITING
        elif now - stamp >= FIX_TIMEOUT:
            self.phase = Phase.STALE
        else:
            self.phase = Phase.LIVE if self.session.fix else Phase.SEARCHING
