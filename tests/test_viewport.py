import math
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product

from gnss.nmea import Fix
from gnss.session import Point
from gnss.viewport import (
    LAT_LIMIT,
    MAX_ZOOM,
    MIN_ZOOM,
    WORLD,
    Place,
    Tile,
    Viewport,
    project,
    rank95,
    recent,
    scatter,
    valid_tile,
    wrapped_delta,
)

BASE = Fix(datetime(2026, 1, 1, tzinfo=UTC), 35.681236, 139.767125, None, None)


def path(count: int) -> list[Point]:
    return [
        Point(replace(BASE, utc=BASE.utc + timedelta(seconds=i / 10)), 0)
        for i in range(count)
    ]


class SpreadTests(unittest.TestCase):
    def test_sixty_seconds_uses_timestamps_and_respects_fast_receivers(self) -> None:
        points = path(650)
        self.assertEqual(recent(points), tuple(points[-600:]))
        self.assertEqual(recent([]), ())
        fast = [
            Point(replace(BASE, utc=BASE.utc + timedelta(milliseconds=i * 56)), 0)
            for i in range(1500)
        ]
        window = recent(fast)
        self.assertEqual(len(window), 1072)
        self.assertEqual(window[-1], fast[-1])

    def test_nearest_rank_is_minimal_for_every_reachable_count(self) -> None:
        for count in range(1, 1201):
            index = rank95(count)
            self.assertGreaterEqual((index + 1) * 100, 95 * count)
            self.assertLess(index * 100, 95 * count)

    def test_latest_segment_only_and_one_outlier(self) -> None:
        points = path(40)
        for i in range(20, 40):
            points[i] = replace(points[i], segment=1)
        self.assertIsNone(scatter([]))
        self.assertIsNone(scatter(points[:-1]))
        points[-1] = Point(replace(points[-1].fix, latitude=35.69), 1)
        cloud = scatter(points)
        if not cloud:
            self.fail("Missing stationary scatter")
        self.assertEqual(cloud.count, 20)
        self.assertAlmostEqual(cloud.latitude, BASE.latitude)
        self.assertAlmostEqual(cloud.longitude, BASE.longitude)
        self.assertAlmostEqual(cloud.radius, 0, places=5)
        self.assertAlmostEqual(cloud.seconds, 1.9)
        points[-2] = Point(replace(points[-2].fix, latitude=BASE.latitude + 0.0001), 1)
        cloud = scatter(points)
        if cloud is None:
            self.fail("Missing radius")
        self.assertAlmostEqual(cloud.radius, 11.1195, places=3)

    def test_scatter_wraps_the_dateline(self) -> None:
        points = [
            Point(replace(p.fix, latitude=0.0, longitude=(-1) ** i * 179.99999), 0)
            for i, p in enumerate(path(20))
        ]
        cloud = scatter(points)
        if cloud is None:
            self.fail("Missing dateline group")
        self.assertAlmostEqual(abs(cloud.longitude), 180)
        self.assertAlmostEqual(cloud.radius, 1.11195, places=4)


class ViewportTests(unittest.TestCase):
    def test_known_landmarks_and_world_edges(self) -> None:
        self.assertEqual(project(0, 0), (WORLD // 2, WORLD // 2))
        self.assertEqual(project(0, 180), project(0, -180))
        self.assertEqual(project(LAT_LIMIT, 0)[1], 0)
        try:
            south = project(-LAT_LIMIT, 0)
        except ValueError:
            self.fail("The southern edge belongs to the final row")
        self.assertEqual(south[1], WORLD - 1)
        for lat in (-90, 90):
            with self.assertRaises(ValueError):
                project(lat, 0)
        view = Viewport()
        self.assertFalse(view.tiles(400, 300))
        view.locate(BASE, 400, 300)
        self.assertEqual(view.xy(BASE.latitude, BASE.longitude), (0, 0))
        self.assertEqual(view.zoom, 18)
        self.assertIn(
            Tile(14, 14552, 6451), [piece.tile for piece in view.tiles(400, 300)]
        )
        self.assertAlmostEqual(view.meters_per_pixel, 0.485, delta=0.002)

    def test_view_stays_still_until_edge_or_an_explicit_move(self) -> None:
        view = Viewport()
        view.locate(BASE, 500, 320)
        anchor = view.center
        near = replace(BASE, latitude=BASE.latitude + 0.0001)
        for fix in [near, BASE, near]:
            view.locate(fix, 500, 320)
            self.assertEqual(view.center, anchor)
            self.assertEqual(view.zoom, 18)
        self.assertAlmostEqual(
            view.xy(near.latitude, near.longitude)[1], -22.95, delta=0.1
        )
        far = replace(BASE, longitude=BASE.longitude + 0.01)
        middle = replace(BASE, longitude=BASE.longitude + 0.0005)
        view.locate(middle, 500, 320)
        self.assertEqual(view.center, anchor)
        view.locate(far, 500, 320, stationary=True)
        self.assertEqual(view.center, anchor)
        view.locate(far, 500, 320)
        self.assertNotEqual(view.center, anchor)
        view.pan(32, -16)
        self.assertEqual(view.xy(far.latitude, far.longitude), (32, -16))
        view.locate(BASE, 500, 320)
        self.assertFalse(view.follow)
        self.assertNotEqual(view.center, anchor)
        view.recenter(BASE)
        self.assertEqual(view.center, anchor)
        self.assertTrue(view.follow)

    def test_overzoom_reuses_tiles_and_shared_coordinates(self) -> None:
        view = Viewport()
        view.recenter(BASE)
        for zoom in range(MIN_ZOOM, MAX_ZOOM + 1):
            self.assertTrue(valid_tile(min(zoom, 14), 0, 0))
            view.zoom_by(zoom - view.zoom)
            placed = view.tiles(620, 370)
            self.assertTrue(placed)
            self.assertTrue(all(isinstance(p, Place) for p in placed))
            self.assertEqual(len({p.tile for p in placed}), len(placed))
            self.assertLessEqual(max(p.tile.zoom for p in placed), 14)
            for x, y in product((0, 200, 309.5, 619), (0, 40, 184.5, 369)):
                covers = [
                    p
                    for p in placed
                    if p.x <= x < p.x + p.size and p.y <= y < p.y + p.size
                ]
                self.assertEqual(len(covers), 1)
            for p in placed:
                self.assertEqual(p.size, 256 * (1 << max(0, zoom - 14)))
                count = 1 << p.tile.zoom
                lon = 360 * (p.tile.x + 0.5) / count - 180
                lat = math.degrees(
                    math.atan(math.sinh(math.pi * (1 - 2 * (p.tile.y + 0.5) / count)))
                )
                dx, dy = view.xy(lat, lon)
                self.assertAlmostEqual(dx + 310, p.x + p.size / 2, places=4)
                self.assertAlmostEqual(dy + 185, p.y + p.size / 2, places=4)
        view.zoom_by(5)
        self.assertEqual(view.zoom, MAX_ZOOM)
        view.zoom_by(-100)
        self.assertEqual(view.zoom, MIN_ZOOM)

    def test_world_wrap_and_bounds_after_extreme_pans(self) -> None:
        self.assertEqual(wrapped_delta(WORLD - 2), -2)
        self.assertEqual(wrapped_delta(2 - WORLD), 2)
        self.assertEqual(wrapped_delta(WORLD // 2), -WORLD // 2)
        view = Viewport()
        view.recenter(replace(BASE, latitude=0, longitude=179.99999))
        self.assertLess(abs(view.xy(0, -179.99999)[0]), 5)
        self.assertEqual({t.tile.x for t in view.tiles(410, 170)}, {0, (1 << 14) - 1})
        for dy in (-(10**12), 10**12):
            view.pan(0, dy)
            for placement in view.tiles(380, 200):
                self.assertLess(placement.tile.y, 1 << 14)
                self.assertGreaterEqual(placement.tile.y, 0)
        with self.assertRaises(ValueError):
            Tile(15, 0, 0)
        with self.assertRaises(ValueError):
            Tile(14, -1, 0)
        with self.assertRaises(ValueError):
            Tile(14, 1 << 14, 0)
        with self.assertRaises(ValueError):
            Tile(14, 0, 1 << 14)
