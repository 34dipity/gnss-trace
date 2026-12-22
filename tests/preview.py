import sys
from pathlib import Path

from gi.repository import GLib

from gnss.demo import Demo
from gnss.gtk import Gdk, Gtk
from gnss.receiver import Receiver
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
    source = Receiver() if name == "idle" else Demo()
    if isinstance(source, Demo):
        source.start(0)
        if name != "startup":
            source.session.mark()
            source.tick(6.0)
    panel = Dashboard(source)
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
    render_frames(window)
    image = window.get_pixbuf()
    if not image:
        raise RuntimeError("No rendered surface")
    image.savev(str(folder / f"{name}.png"), "png", [], [])
    sys.stdout.write(
        f"{name} {image.get_width()}x{image.get_height()} "
        f"body={panel.body.get_allocated_width()}x{panel.body.get_allocated_height()} "
        f"extra width={panel.root.get_hadjustment().get_upper() - width}\n",
    )
    window.destroy()


if __name__ == "__main__":
    install_style()
    output = Path(sys.argv[1])
    preview(output, "startup", 1050, 810)
    preview(output, "gnss-trace", 1050, 810)
    preview(output, "narrow", 390, 1700)
    preview(output, "idle", 1000, 740)
    preview(output, "large-type", 768, 2380, 22)
