import sys
import unittest
from collections.abc import Callable, Iterator
from statistics import median

from gi.repository import GLib

from gnss.atlas import CREDIT, archive_path
from gnss.diagnose import summary
from gnss.gtk import Gtk
from gnss.receiver import Phase, Receiver, clock
from gnss.timing import read_deltas
from gnss_trace import Application


def labels(widget: Gtk.Widget) -> Iterator[str]:
    if isinstance(widget, Gtk.Label):
        yield widget.get_text()
    elif isinstance(widget, Gtk.Stack):
        visible = widget.get_visible_child()
        if visible:
            yield from labels(visible)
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
        press("<Primary>2")
        self.assertIn("Japan Standard Time", labels(window))
        self.assertNotIn("Satellite sky", labels(window))
        count = len(sample.track)
        ready(lambda: len(sample.track) >= count + 50)
        self.assertTrue(any("UTC+09:00" in line for line in labels(window)))
        self.assertTrue(
            any(
                line.endswith((" ms", " s", " µs"))
                for line in labels(window)
                if line.startswith(("+", "\N{MINUS SIGN}", "0."))
            )
        )
        values = [value for _, value in read_deltas(sample.track)]
        self.assertGreaterEqual(len(values), 50)
        self.assertTrue(all(p.read_utc for p in sample.track))
        sys.stdout.write(
            f"Read minus fix in ms over {len(values)} fixes  "
            f"min={min(values) / 1000:.1f}  median={median(values) / 1000:.1f}  "
            f"max={max(values) / 1000:.1f}\n"
        )
        press("<Primary>1")
        self.assertIn("Satellite sky", labels(window))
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
        press("<Primary>2")
        self.assertFalse(any("UTC+09:00" in line for line in labels(window)))
        press("<Primary><Shift>b")
        ready(lambda: len(sample.track) >= count + 20 and sample.geometry is not None)
        self.assertNotEqual(sample.track[-1].segment, sample.track[0].segment)
        self.assertTrue(any("UTC+09:00" in line for line in labels(window)))
        self.assertEqual(len(read_deltas(sample.track)), len(sample.track) - count)
        sys.stdout.write(summary(link) + "\n")
        window.destroy()
        self.assertEqual(link.phase, Phase.IDLE)


if __name__ == "__main__":
    unittest.main()
