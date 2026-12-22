import math
import unittest
from datetime import UTC, datetime

import cairo

from gnss.demo import Demo
from gnss.nmea import Satellite
from gnss.plots import (
    draw_signals,
    draw_sky,
    draw_track,
    grid_step,
    polar,
    signal_height,
)
from gnss.receiver import Phase
from gnss.viewport import Viewport


class PlotTests(unittest.TestCase):
    def test_a_lost_fix_loses_its_ring_but_retains_the_stationary_sample(self) -> None:
        demo = Demo()
        demo.start(0)
        point = demo.session.track[-1]
        view = Viewport()
        view.recenter(point.fix)
        for live in (True, False):
            with cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 200) as surface:
                cr = cairo.Context(surface)
                draw_track(
                    cr,
                    300,
                    200,
                    14,
                    [point],
                    None,
                    live,
                    view,
                    None,
                    stationary=True,
                    cloud=None,
                )
                row = bytes(surface.get_data())[100 * surface.get_stride() :]
                self.assertLess(row[150 * 4], 40)
                self.assertEqual(row[159 * 4] < 80, live)

    def test_polar_projection_places_horizon_and_zenith(self) -> None:
        for azimuth, expected in [
            (0, (0, -1)),
            (90, (1, 0)),
            (180, (0, 1)),
            (270, (-1, 0)),
        ]:
            x, y = polar(azimuth, 0)
            self.assertAlmostEqual(x, expected[0])
            self.assertAlmostEqual(y, expected[1])
            self.assertEqual(math.hypot(*polar(azimuth, 90)), 0)
            self.assertAlmostEqual(math.hypot(*polar(azimuth, 60)), 1 / 3)

    def test_grid_encloses_span_and_preserves_metric_scale(self) -> None:
        for span in (0.0, 1.1, 19.0, 251.9, 12200.0):
            step = grid_step(span)
            self.assertGreater(step, 0)
            self.assertGreaterEqual(step * 5, span)
            self.assertLessEqual(step * 5, max(5.0, span * 2.6))

    def test_signal_rows_wrap_and_can_draw_missing_data(self) -> None:
        self.assertEqual(signal_height(994, 18, 15), signal_height(994, 16, 15))
        satellites = tuple(Satellite("GP", i, None, None, None) for i in range(1, 20))
        self.assertGreater(signal_height(320, 19, 14), signal_height(1200, 19, 14))
        for width in (320, 960, 1200):
            with cairo.ImageSurface(cairo.FORMAT_ARGB32, width, 620) as surface:
                cr = cairo.Context(surface)
                draw_sky(cr, width, 330, 14, satellites, frozenset())
                draw_signals(cr, width, 14, satellites, frozenset())
                draw_track(
                    cr,
                    width,
                    330,
                    14,
                    (),
                    None,
                    False,
                    Viewport(),
                    None,
                    stationary=False,
                    cloud=None,
                )

    def test_demo_is_explicit_and_uses_a_separate_clock(self) -> None:
        demo = Demo()
        demo.start(23.0)
        demo.tick(23.0)
        self.assertEqual(demo.phase, Phase.LIVE)
        session = demo.session
        self.assertGreater(len(session.track), 100)
        self.assertEqual(session.rate, 10)
        self.assertGreater(len(session.satellites), 10)
        self.assertIsNotNone(session.geometry)
        previous = session.track[-1].fix
        self.assertEqual(previous.utc.tzinfo, UTC)
        self.assertLess(previous.utc, datetime(2026, 1, 1, tzinfo=UTC))
        session.mark()
        demo.tick(24.0)
        self.assertAlmostEqual(
            (session.track[-1].fix.utc - previous.utc).total_seconds(), 1
        )
        self.assertEqual(session.stream.rejected, 0)
        demo.stop()
        demo.tick(25.0)
        self.assertEqual(demo.phase, Phase.IDLE)
        self.assertIsNone(session.fix)
        demo.start(120)
        demo.tick(120)
        self.assertEqual(demo.phase, Phase.LIVE)
        self.assertIsNotNone(demo.session.fix)
        self.assertEqual(len(demo.session.satellites), 16)
