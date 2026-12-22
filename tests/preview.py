import math
import sys
import time
from dataclasses import replace
from pathlib import Path

from gi.repository import GLib

from gnss.demo import Demo
from gnss.gtk import Gdk, Gtk
from gnss.receiver import Receiver
from gnss.session import Point
from gnss.window import Dashboard, install_style


def render_frames(host: Gtk.OffscreenWindow) -> None:
    loop = GLib.MainLoop()
    ticks = 0

    def frame(_widget: Gtk.Widget, _clock: Gdk.FrameClock) -> bool:
        nonlocal ticks
        ticks += 1
        if ticks < 4:
            return True
        loop.quit()
        return False

    host.add_tick_callback(frame)
    loop.run()


def preview(
    folder: Path, name: str, width: int, height: int, size: int | None = None
) -> None:
    source = Receiver() if name in {"idle", "clocks-idle"} else Demo()
    if isinstance(source, Demo):
        source.start(0)
        if name == "stationary":
            for i, p in enumerate(source.session.track):
                t = i / 10
                sample = replace(
                    p.fix,
                    latitude=35.68136
                    + 0.00004 * math.sin(t / 7)
                    + 0.000006 * math.cos(t),
                    longitude=139.76544
                    + 0.00008 * math.sin(t / 9)
                    + 0.000012 * math.sin(2 * t),
                    speed=0.4,
                )
                source.session.track[i] = Point(sample, 0)
            source.session.fix = source.session.track[-1].fix
        elif name.startswith("clocks"):
            source.tick(23.4)
        elif name != "startup":
            source.session.mark()
            source.tick(6.0)
    panel = Dashboard(source)
    if name == "stationary":
        panel.stationary.set_active(True)
        panel.view.zoom_by(2)
    window = Gtk.OffscreenWindow()
    if size:
        provider = Gtk.CssProvider()
        provider.load_from_data(f"* {{ font-size: {size}px; }}".encode())
        panel.body.get_style_context().add_provider(
            provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )
    panel.root.set_size_request(width, height)
    window.add(panel.root)
    window.show_all()
    if name.startswith("clocks"):
        panel.clock_button.clicked()
    render_frames(window)
    panel.refresh()
    deadline = time.monotonic() + 15
    while not panel.clock_button.get_active() and panel.map.status.startswith(
        "Loading"
    ):
        if time.monotonic() >= deadline:
            raise TimeoutError("Map preview did not finish")
        render_frames(window)
        panel.refresh()
    if (
        isinstance(source, Demo)
        and not panel.clock_button.get_active()
        and panel.map_toggle.get_active()
        and panel.map.surface is None
    ):
        raise RuntimeError(panel.map.status)
    render_frames(window)
    image = window.get_pixbuf()
    if not image:
        raise RuntimeError("No rendered surface")
    image.savev(str(folder / f"{name}.png"), "png", [], [])
    sys.stdout.write(
        f"{name} {image.get_width()}x{image.get_height()} "
        f"body={panel.body.get_allocated_width()}x{panel.body.get_allocated_height()} "
        f"extra width={panel.root.get_hadjustment().get_upper() - width} "
        f"height={panel.root.get_vadjustment().get_upper() - height}\n",
    )
    window.destroy()


if __name__ == "__main__":
    install_style()
    output = Path(sys.argv[1])
    preview(output, "startup", 1050, 810)
    preview(output, "gnss-trace", 1050, 810)
    preview(output, "stationary", 1050, 810)
    preview(output, "narrow", 390, 1900)
    preview(output, "idle", 1000, 740)
    preview(output, "large-type", 768, 2530, 22)
    preview(output, "clocks", 1050, 810)
    preview(output, "clocks-idle", 1050, 810)
    preview(output, "clocks-narrow", 390, 1270)
    preview(output, "clocks-large-type", 768, 1710, 22)
