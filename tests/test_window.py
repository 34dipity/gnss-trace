import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from gi.repository import GLib
from live import labels
from preview import render_frames
from test_timing import LIST

from gnss.demo import Demo
from gnss.gtk import Gdk, Gtk
from gnss.nmea import Active
from gnss.plots import signal_height
from gnss.receiver import Phase
from gnss.timing import LeapSeconds
from gnss.window import Dashboard, install_style
from gnss_trace import Application


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        install_style()

    def setUp(self) -> None:
        self.demo: Demo = Demo()
        self.panel: Dashboard = Dashboard(self.demo)
        self.host: Gtk.OffscreenWindow = Gtk.OffscreenWindow()
        self.host.add(self.panel.root)
        self.host.set_default_size(1024, 760)
        self.host.show_all()
        self.addCleanup(self.host.destroy)
        self.addCleanup(self.demo.stop)

    def test_clocks_follow_the_fix_and_clear_on_loss(self) -> None:
        panel = self.panel
        panel.clocks.leaps = LeapSeconds.parse(LIST)
        self.assertTrue(panel.position_button.get_active())
        self.assertEqual(panel.pages.get_visible_child_name(), "position")
        panel.clock_button.clicked()
        clocks = panel.clocks
        self.assertEqual(panel.pages.get_visible_child_name(), "clocks")
        self.assertEqual(clocks.local.get_text(), "—")
        self.assertIn("fix", clocks.dial.get_accessible().get_description() or "")
        self.demo.start(0)
        panel.refresh()
        self.assertEqual(clocks.local.get_text(), "19:01:00.000")
        self.assertIn("2025-06-01", clocks.date.get_text())
        self.assertEqual(clocks.utc.get_text(), "2025-06-01  10:01:00.000")
        self.assertEqual(clocks.gps.get_text(), "2025-06-01  10:01:18.000")
        self.assertIn("+18 s", clocks.gps_label.get_text())
        self.assertEqual(clocks.week.get_text(), "2369  ·  36,078.000 s")
        self.assertIn("10:01:00.1", clocks.computer.get_text())
        self.assertIn(
            "19:01:00.000", clocks.dial.get_accessible().get_description() or ""
        )
        self.assertIn("600", clocks.history.get_accessible().get_description() or "")
        self.assertIn("ms", clocks.latest.get_text())
        self.assertTrue(clocks.latest.get_text().startswith("+"))
        panel.link_button.clicked()
        self.assertEqual(clocks.local.get_text(), "19:01:00.000")
        self.assertIn("Paused", panel.status.get_text())
        self.demo.stop()
        panel.refresh()
        for value in (
            clocks.local,
            clocks.utc,
            clocks.gps,
            clocks.week,
            clocks.computer,
            clocks.latest,
            clocks.minimum,
            clocks.maximum,
            clocks.middle,
        ):
            self.assertEqual(value.get_text(), "—")
        self.assertNotIn("600", clocks.history.get_accessible().get_description() or "")
        panel.position_button.clicked()
        self.assertEqual(panel.pages.get_visible_child_name(), "position")
        self.assertIn("No current position", panel.position.get_text())

    def test_last_microsecond_of_the_week_never_rounds_into_the_next_week(self) -> None:
        panel = self.panel
        self.demo.start(0)
        sample = self.demo.session.track[-1]
        clock = panel.clocks
        clock.leaps = LeapSeconds.parse(LIST)
        before = datetime(2025, 6, 7, 23, 59, 41, 999999, tzinfo=UTC)
        after = before + timedelta(microseconds=1)
        self.demo.session.observe([replace(sample.fix, utc=before)], 1, read_utc=after)
        panel.clock_button.clicked()
        self.assertEqual(clock.utc.get_text(), "2025-06-07  23:59:41.999999")
        self.assertEqual(clock.gps.get_text(), "2025-06-07  23:59:59.999999")
        self.assertEqual(clock.week.get_text(), "2369  ·  604,799.999999 s")
        self.assertEqual(clock.latest.get_text(), "+1 µs")
        self.demo.session.observe([replace(sample.fix, utc=after)], 1.1, read_utc=after)
        panel.refresh()
        self.assertEqual(clock.week.get_text(), "2370  ·  0.000 s")
        self.assertEqual(clock.latest.get_text(), "0.0 ms")

    def test_comparison_uses_signed_values_and_active_segment(self) -> None:
        panel = self.panel
        self.demo.start(0)
        last = self.demo.session.track[-1]
        for i, delta in enumerate((120, -40, 60, -85)):
            fix = replace(last.fix, utc=last.fix.utc + timedelta(seconds=3 + i))
            read = fix.utc + timedelta(milliseconds=delta)
            self.demo.session.observe([fix], 3 + i, read_utc=read)
        panel.clock_button.clicked()
        clocks = panel.clocks
        self.assertEqual(clocks.latest.get_text(), "\N{MINUS SIGN}85.0 ms")
        self.assertEqual(clocks.minimum.get_text(), "\N{MINUS SIGN}85.0 ms")
        self.assertEqual(clocks.middle.get_text(), "+10.0 ms")
        self.assertEqual(clocks.maximum.get_text(), "+120.0 ms")
        self.assertIn(
            "4 fixes", clocks.history.get_accessible().get_description() or ""
        )
        for leaps in (
            None,
            LeapSeconds.parse(LIST.replace("4023129600", "3800000000")),
        ):
            clocks.leaps = leaps
            panel.refresh()
            self.assertEqual(clocks.gps.get_text(), "—")
            self.assertEqual(clocks.week.get_text(), "—")
            self.assertIn("tzdata", clocks.gps_label.get_text())
            self.assertEqual(clocks.utc.get_text(), "2025-06-01  10:01:06.000")
            self.assertEqual(clocks.local.get_text(), "19:01:06.000")
            self.assertEqual(clocks.latest.get_text(), "\N{MINUS SIGN}85.0 ms")

    def test_demo_pause_freezes_the_display_and_resume_keeps_the_track(self) -> None:
        panel = self.panel
        panel.refresh()
        self.assertFalse(panel.mark_button.get_sensitive())
        self.assertFalse(panel.save_button.get_sensitive())
        panel.link_button.clicked()
        self.assertEqual(self.demo.phase, Phase.LIVE)
        self.assertIn("Demo", panel.title.get_text())
        self.assertIn("10.0 Hz", panel.status.get_text())
        self.assertIn("35.681260° N", panel.position.get_text())
        self.assertTrue(panel.mark_button.get_sensitive())
        panel.mark_button.clicked()
        self.assertIsNotNone(self.demo.session.marked)
        self.assertIn("0.0 m", panel.distance.get_text())
        self.assertIn("dB", panel.strength.get_text())
        before = panel.position.get_text()
        panel.link_button.clicked()
        self.demo.tick(999999)
        panel.refresh()
        self.assertEqual(panel.position.get_text(), before)
        self.assertIn("Paused", panel.status.get_text())
        self.assertEqual(self.demo.phase, Phase.IDLE)
        self.assertTrue(panel.save_button.get_sensitive())
        panel.link_button.clicked()
        self.assertIsNotNone(self.demo.session.fix)
        self.assertEqual(
            self.demo.session.track[0].segment, self.demo.session.track[-1].segment
        )

    def test_incomplete_sky_prevents_an_unreliable_signal_comparison(self) -> None:
        self.demo.start(0)
        self.panel.refresh()
        self.assertIn("in view", self.panel.legend.get_text())
        self.demo.session.observe([Active(3, (99,))], 0)
        self.panel.refresh()
        self.assertIn("Partial", self.panel.legend.get_text())
        self.assertNotIn("dB", self.panel.strength.get_text())
        self.panel.mark_button.clicked()
        mark = self.demo.session.marked
        if mark is None:
            self.fail("The position mark is missing")
        self.assertIsNone(mark.signal)
        self.demo.tick(1)
        self.panel.refresh()
        self.assertNotIn("Partial", self.panel.legend.get_text())
        self.assertIn("dB", self.panel.strength.get_text())
        self.assertNotIn("since mark", self.panel.strength.get_text())

    def test_stationary_display_does_not_change_the_export_or_motion(self) -> None:
        self.demo.start(0)
        self.panel.refresh()
        render_frames(self.host)
        self.panel.refresh()
        before = tuple(self.demo.session.track)
        speed = self.panel.speed.get_text()
        self.panel.stationary.clicked()
        self.assertIn("95% radius", self.panel.trail_note.get_text())
        self.assertIn("600 fixes", self.panel.trail_note.get_text())
        self.assertEqual(self.panel.speed.get_text(), speed)
        self.assertEqual(tuple(self.demo.session.track), before)
        self.assertTrue(self.panel.trail.get_can_focus())
        self.panel.zoom_in.clicked()
        self.assertEqual(self.panel.view.zoom, 19)
        self.panel.zoom_out.clicked()
        self.assertEqual(self.panel.view.zoom, 18)
        self.panel.drag.emit("drag-begin", 0.0, 0.0)
        self.panel.drag.emit("drag-update", 25.0, 12.0)
        self.assertFalse(self.panel.view.follow)
        self.assertIn("Panned", self.panel.trail_note.get_text())
        self.panel.center.clicked()
        self.assertTrue(self.panel.view.follow)
        self.assertFalse(self.panel.map_toggle.get_sensitive())
        self.assertIn("not installed", self.panel.map_note.get_text())
        self.demo.stop()
        self.panel.refresh()
        self.assertNotIn("95%", self.panel.trail_note.get_text())

    def test_copying_coordinates_does_not_race_the_next_fix(self) -> None:
        self.demo.start(0)
        self.panel.refresh()
        label = self.panel.position
        start = label.get_text()
        label.select_region(0, 9)
        self.demo.tick(1)
        self.panel.refresh()
        self.assertEqual(label.get_text(), start)
        label.select_region(0, 0)
        self.panel.refresh()
        self.assertNotEqual(label.get_text(), start)
        label.select_region(0, 9)
        self.demo.stop()
        self.panel.refresh()
        self.assertIn("No current position", label.get_text())

    def test_save_dialog_cancels_and_writes_only_the_requested_path(self) -> None:
        self.demo.start(0)
        host = Gtk.Window()
        self.addCleanup(host.destroy)
        view = Dashboard(self.demo)
        host.add(view.root)
        host.show_all()
        names: list[str] = []

        def choose(target: Path, *, save: bool) -> None:
            ready = False

            def respond() -> bool:
                nonlocal ready
                for dialog in Gtk.Window.list_toplevels():
                    if not isinstance(dialog, Gtk.FileChooserDialog):
                        continue
                    if not dialog.get_visible():
                        continue
                    if not ready:
                        names.append(dialog.get_current_name() or "")
                        dialog.set_current_folder(str(target.parent))
                        dialog.set_current_name(target.name)
                        ready = True
                        return True
                    result = Gtk.ResponseType
                    dialog.response(result.ACCEPT if save else result.CANCEL)
                    return False
                return True

            GLib.timeout_add(100, respond)
            view.save_button.clicked()

        with TemporaryDirectory() as folder:
            target = Path(folder) / "demo trail.gpx"
            choose(target, save=False)
            self.assertFalse(target.exists())
            self.assertFalse(view.notice.get_visible())
            choose(target, save=True)
            self.assertEqual(names, ["gnss-demo.gpx"] * 2)
            self.assertEqual(list(Path(folder).iterdir()), [target])
            self.assertIn("Saved", view.notice.get_text())

    def test_export_uses_a_snapshot_and_cancel_keeps_data(self) -> None:
        self.panel.link_button.clicked()
        before = tuple(self.demo.session.track)
        self.panel.export(None)
        self.assertEqual(tuple(self.demo.session.track), before)
        with TemporaryDirectory() as directory:
            file = Path(directory) / "walk.gpx"
            self.panel.export(file)
            self.assertTrue(file.exists())
            self.assertIn("Saved", self.panel.notice.get_text())
            self.panel.export(file)
            self.assertIn("exists", self.panel.notice.get_text())
            self.panel.export(file / "invalid")
            self.assertIn("save", self.panel.notice.get_text())

    def test_actions_and_plots_have_accessible_names(self) -> None:
        self.panel.link_button.clicked()
        for button in (
            self.panel.position_button,
            self.panel.clock_button,
            self.panel.mark_button,
            self.panel.save_button,
            self.panel.link_button,
        ):
            self.assertTrue(button.get_can_focus())
            self.assertIsNotNone(button.get_image())
            self.assertTrue(button.get_accessible().get_name())
        for chart in (self.panel.sky, self.panel.trail, self.panel.signals):
            self.assertTrue(chart.get_accessible().get_name())
            self.assertTrue(chart.get_accessible().get_description())
        self.assertIn("GP01", self.panel.sky.get_accessible().get_description() or "")
        self.assertIn("dB", self.panel.signals.get_accessible().get_description() or "")

    def test_activation_and_release(self) -> None:
        demo = Demo()
        app = Application(demo)
        self.assertTrue(app.register(None))
        app.activate()
        host = app.get_active_window()
        if host is None:
            self.fail("The application has no active window")
        self.assertEqual(demo.phase, Phase.LIVE)
        app.activate()
        self.assertIs(app.get_active_window(), host)
        self.assertEqual(len(app.get_windows()), 1)
        self.addCleanup(host.destroy)
        self.assertIsInstance(host, Gtk.ApplicationWindow)
        for key, title in (("2", "Japan Standard Time"), ("1", "Satellite sky")):
            code, modifiers = Gtk.accelerator_parse(f"<Primary>{key}")
            self.assertTrue(Gtk.accel_groups_activate(host, code, modifiers))
            self.assertIn(title, labels(host))
        if isinstance(host, Gtk.ApplicationWindow):
            self.assertIsNotNone(host.lookup_action("close"))
            self.assertEqual(len(app.get_accels_for_action("win.close")), 2)
            host.activate_action("close", None)
        for _ in range(200):
            if demo.phase == Phase.IDLE:
                break
            GLib.MainContext.default().iteration(False)
        self.assertEqual(demo.phase, Phase.IDLE)

    def test_signal_height_follows_the_real_plot_width(self) -> None:
        self.panel.link_button.clicked()
        self.panel.layout(390)
        self.panel.signals.size_allocate(self.panel.signals.get_allocation())
        width = self.panel.signals.get_allocated_width()
        font = self.panel.body.create_pango_layout("M").get_pixel_size()[1]
        expected = signal_height(width, len(self.demo.session.satellites), font * 0.78)
        self.assertEqual(self.panel.signals.get_size_request()[1], expected)

    def test_native_colors_and_action_contrast(self) -> None:
        def ink(color: Gdk.RGBA) -> tuple[float, float, float, float]:
            return color.red, color.green, color.blue, color.alpha

        def button_colors(widget: Gtk.Button, *, primary: bool) -> None:
            style = widget.get_style_context()
            state = widget.get_state_flags()
            paper = (1.0, 1.0, 1.0, 1.0)
            black = (0.0, 0.0, 0.0, 1.0)
            background = style.get_property("background-color", state)
            self.assertIsInstance(background, Gdk.RGBA)
            self.assertEqual(ink(background), black if primary else paper)
            self.assertEqual(ink(style.get_color(state)), paper if primary else black)
            self.assertEqual(widget.get_opacity(), 1)

        button_colors(self.panel.mark_button, primary=False)
        self.panel.link_button.clicked()
        button_colors(self.panel.mark_button, primary=True)
        button_colors(self.panel.save_button, primary=False)
        button_colors(self.panel.link_button, primary=False)
        button_colors(self.panel.position_button, primary=True)
        self.panel.clock_button.clicked()
        button_colors(self.panel.position_button, primary=False)
        button_colors(self.panel.clock_button, primary=True)

    def test_narrow_window_and_larger_type_keep_actions_in_reach(self) -> None:
        for width, size in ((390, 14), (768, 22), (1050, 14)):
            with self.subTest(width=width, size=size):
                source = Demo()
                source.start(0)
                view = Dashboard(source)
                host = Gtk.OffscreenWindow()
                self.addCleanup(host.destroy)
                provider = Gtk.CssProvider()
                provider.load_from_data(f"* {{ font-size: {size}px; }}".encode())
                view.body.get_style_context().add_provider(
                    provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
                )
                view.root.set_size_request(width, 780)
                host.add(view.root)
                host.show_all()
                render_frames(host)
                self.assertLessEqual(view.root.get_hadjustment().get_upper(), width)
                self.assertLessEqual(view.actions.get_allocated_width(), width)
                self.assertGreaterEqual(view.sky.get_allocated_height(), size * 20)
                for button in (view.link_button, view.save_button, view.mark_button):
                    self.assertGreaterEqual(button.get_allocated_height(), 48)
                view.clock_button.clicked()
                render_frames(host)
                self.assertLessEqual(view.root.get_hadjustment().get_upper(), width)
                self.assertGreaterEqual(view.clock_button.get_allocated_height(), 48)
                self.assertGreaterEqual(view.clocks.dial.get_allocated_height(), 190)
                self.assertGreaterEqual(view.clocks.history.get_allocated_height(), 120)
                host.destroy()

    def test_charts_stack_for_smaller_widths(self) -> None:
        self.panel.layout(1024)
        self.assertEqual(
            self.panel.charts.get_orientation(), Gtk.Orientation.HORIZONTAL
        )
        self.panel.layout(390)
        self.assertEqual(self.panel.charts.get_orientation(), Gtk.Orientation.VERTICAL)
        self.panel.layout(1200)
        self.assertEqual(
            self.panel.charts.get_orientation(), Gtk.Orientation.HORIZONTAL
        )
