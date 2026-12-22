#!/usr/bin/python3
import argparse
import sys
from pathlib import Path

from gi.repository import Gio, GLib

from gnss.demo import Demo
from gnss.gtk import Gtk
from gnss.receiver import Receiver, clock
from gnss.window import Dashboard, install_style


class Application(Gtk.Application):
    def __init__(self, source: Receiver | Demo) -> None:
        suffix = ".Demo" if isinstance(source, Demo) else ""
        super().__init__(application_id=f"local.gnss.Trace{suffix}")
        self.source: Receiver | Demo = source

    def do_activate(self) -> None:
        existing = self.get_active_window()
        if existing:
            existing.present()
            return
        install_style()
        host = Gtk.ApplicationWindow(application=self, title="GNSS Trace")
        host.set_default_size(1050, 810)
        host.set_icon_from_file(str(Path(__file__).resolve().parent / "gnss/trace.svg"))
        self.source.start(clock())
        view = Dashboard(self.source)
        host.add(view.root)
        shortcuts = Gtk.AccelGroup()
        host.add_accel_group(shortcuts)
        for control, accel in (
            (view.position_button, "<Primary>1"),
            (view.clock_button, "<Primary>2"),
            (view.mark_button, "<Primary>d"),
            (view.zoom_in, "<Primary>plus"),
            (view.zoom_in, "<Primary>equal"),
            (view.zoom_out, "<Primary>minus"),
            (view.save_button, "<Primary>s"),
            (view.link_button, "<Primary><Shift>b"),
        ):
            key, modifiers = Gtk.accelerator_parse(accel)
            control.add_accelerator(
                "clicked",
                shortcuts,
                key,
                modifiers,
                Gtk.AccelFlags.VISIBLE,
            )
        close = Gio.SimpleAction.new("close", None)
        close.connect("activate", lambda *_: host.close())
        host.add_action(close)
        self.set_accels_for_action("win.close", ["<Primary>w", "<Primary>q"])

        def update() -> bool:
            self.source.tick(clock())
            view.refresh()
            return True

        timer = GLib.timeout_add(100, update)

        def release(_host: Gtk.Window) -> None:
            GLib.source_remove(timer)
            self.source.stop()

        host.connect("destroy", release)
        host.show_all()
        host.present()


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor a paired Drogger DG-PRO1S.")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="show simulated data without connecting to Bluetooth",
    )
    args = parser.parse_args()
    GLib.set_application_name("GNSS Trace")
    source = Demo() if args.demo else Receiver()
    return Application(source).run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
