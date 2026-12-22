import sys
import unittest
from collections.abc import Callable, Iterator

from gi.repository import GLib

from gnss.atlas import CREDIT, archive_path
from gnss.diagnose import summary
from gnss.gtk import Gtk
from gnss.receiver import Phase, Receiver, clock
from gnss_trace import Application


def labels(widget: Gtk.Widget) -> Iterator[str]:
    if isinstance(widget, Gtk.Label):
        yield widget.get_text()
    elif isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from labels(child)


class LiveReceiver(unittest.TestCase):
    def test_mark_disconnect_and_resume(self) -> None:
        link = Receiver()
        app = Application(link)
        self.assertTrue(app.register(None))
        app.activate()
        window = app.get_active_window()
        if window is None:
            self.fail("Missing receiver window")
        self.addCleanup(window.destroy)

        def ready(predicate: Callable[[], bool]) -> None:
            deadline = clock() + 30
            while not predicate():
                if link.phase == Phase.ERROR or clock() >= deadline:
                    self.fail(summary(link))
                GLib.MainContext.default().iteration(True)

        def press(accel: str) -> None:
            key, modifiers = Gtk.accelerator_parse(accel)
            self.assertTrue(
                Gtk.accel_groups_activate(
                    window,
                    key,
                    modifiers,
                )
            )

        sample = link.session
        ready(
            lambda: (
                len(sample.track) >= 40 and bool(sample.geometry and sample.satellites)
            )
        )
        self.assertTrue(any("Hz" in label for label in labels(window)))
        self.assertTrue(
            any("°" in label and "UTC" in label for label in labels(window))
        )
        self.assertTrue(any("in view" in label for label in labels(window)))
        if archive_path().is_file():
            ready(lambda: CREDIT in labels(window))
            press("<Primary>minus")
            ready(lambda: CREDIT in labels(window))
            press("<Primary>plus")
            ready(lambda: CREDIT in labels(window))
        sys.stdout.write(summary(link) + "\n")
        press("<Primary>d")
        self.assertIsNotNone(sample.marked)
        self.assertIn("0.0 m", labels(window))
        count = len(sample.track)
        press("<Primary><Shift>b")
        self.assertEqual(link.phase, Phase.IDLE)
        self.assertIsNone(sample.fix)
        self.assertFalse(
            any("°" in label and "UTC" in label for label in labels(window))
        )
        press("<Primary><Shift>b")
        ready(lambda: len(sample.track) >= count + 20 and sample.geometry is not None)
        self.assertNotEqual(sample.track[-1].segment, sample.track[0].segment)
        sys.stdout.write(summary(link) + "\n")
        window.destroy()
        self.assertEqual(link.phase, Phase.IDLE)


if __name__ == "__main__":
    unittest.main()
