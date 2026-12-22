import gzip
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import cairo
import mapbox_vector_tile
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer

from gnss.atlas import CREDIT, MAX_CHUNK, features, read_tile
from gnss.basemap import Basemap, Frame, render
from gnss.viewport import Place, Tile

TILE = Tile(14, 14552, 6451)
FRAME = Frame(256, 256, 14, 18, (Place(TILE, 0, 0, 256),))


def install_fixture(path: Path, raw: bytes | None = None) -> None:
    if raw is None:
        raw = mapbox_vector_tile.encode(
            {
                "name": "transportation",
                "features": [
                    {
                        "geometry": "LINESTRING (0 1024, 4096 1024)",
                        "properties": {"class": "primary"},
                    }
                ],
            },
            default_options={"y_coord_down": True},
        )
    with path.open("wb") as stream:
        writer = Writer(stream)
        writer.write_tile(0, gzip.compress(b""))
        writer.write_tile(zxy_to_tileid(TILE.zoom, TILE.x, TILE.y), gzip.compress(raw))
        writer.finalize(
            {"tile_type": TileType.MVT, "tile_compression": Compression.GZIP}, {}
        )


class MapTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.pmtiles"
        self.layer = Basemap(self.path)
        self.addCleanup(self.layer.close)

    def settle(self, frame: Frame) -> None:
        timer = Event()
        for _ in range(200):
            self.layer.update(frame)
            if not self.layer.status.startswith("Loading"):
                return
            timer.wait(0.005)
        self.fail("No map result")

    def test_archive_projects_the_road_north_of_the_midpoint(self) -> None:
        install_fixture(self.path)
        self.settle(FRAME)
        surface = self.layer.surface
        if surface is None:
            self.fail("Missing offline road")
        self.assertEqual(self.layer.status, CREDIT)
        roads = read_tile(self.path, TILE)
        self.assertEqual(len(roads), 1)
        self.assertEqual(roads[0].paths, (((0, 0.25), (1, 0.25)),))
        self.assertEqual(read_tile(self.path, Tile(14, TILE.x + 1, TILE.y)), ())
        pixels = bytes(surface.get_data())
        stride = surface.get_stride()
        self.assertLess(min(pixels[56 * stride : 72 * stride]), 120)
        self.assertEqual(min(pixels[184 * stride : 200 * stride]), 255)
        self.layer.update(FRAME)
        self.assertIs(self.layer.surface, surface)
        self.layer.update(None)
        self.assertIsNone(self.layer.surface)
        self.assertEqual(self.layer.status, "")

    def test_missing_or_broken_archives_report_a_grid_without_network(self) -> None:
        for data in (None, b"short", bytes(127), b"PMTiles\x03" + bytes(119)):
            if data is not None:
                self.path.write_bytes(data)
            self.layer.update(None)
            self.settle(FRAME)
            self.assertIsNone(self.layer.surface)
            self.assertIn("Cannot read", self.layer.status)
        install_fixture(self.path, b"")
        self.layer.update(None)
        self.settle(FRAME)
        self.assertIsNone(self.layer.surface)
        self.assertIn("No map features", self.layer.status)

    def test_tile_size_is_bounded_after_decompression(self) -> None:
        install_fixture(self.path, bytes(MAX_CHUNK + 1))
        with patch("gnss.atlas.mapbox_vector_tile.decode", return_value={}) as decode:
            with self.assertRaisesRegex(ValueError, "Oversized"):
                read_tile(self.path, TILE)
            decode.assert_not_called()

    def test_map_shapes_clip_anchors_and_preserve_polygon_holes(self) -> None:
        shapes = [
            {
                "geometry": {"type": "Point", "coordinates": [-200000, 0]},
                "properties": {"name": "Far"},
            },
            {
                "geometry": {"type": "Point", "coordinates": [0, 0]},
                "properties": {"name:ja": "東京", "name": "Tokyo"},
            },
        ]
        square = [[0, 0], [0, 20], [20, 20], [0, 0]]
        hole = [[1, 2], [3, 4], [1, 4], [1, 2]]
        raw = {
            "place": {"extent": 20, "features": shapes},
            "water": {
                "extent": 20,
                "features": [
                    {
                        "geometry": {
                            "type": "MultiPolygon",
                            "coordinates": [[square, hole]],
                        },
                        "properties": {},
                    }
                ],
            },
        }
        result = tuple(features(raw))
        self.assertEqual(len(result), 2)
        water, city = result
        self.assertEqual(city.label, "東京")
        self.assertEqual(city.paths, (((0, 0),),))
        self.assertEqual(len(water.paths), 2)
        self.assertEqual(water.paths[1][0], (0.05, 0.1))
        invalid: object
        for invalid in (
            None,
            {"water": {}},
            {"water": {"extent": 0, "features": []}},
            {"place": {"extent": 20, "features": [*shapes, None]}},
        ):
            with self.assertRaises(ValueError):
                tuple(features(invalid))

    def test_abandoned_frame_cannot_replace_the_current_one(self) -> None:
        start, release = Event(), Event()
        other = Frame(128, 256, 14, 18, FRAME.places)

        def blocked(_path: Path, frame: Frame, _cancel: Event) -> cairo.ImageSurface:
            start.set()
            if not release.wait(2):
                raise TimeoutError
            return cairo.ImageSurface(cairo.FORMAT_RGB24, frame.width, frame.height)

        with patch("gnss.basemap.render", side_effect=blocked):
            self.layer.update(FRAME)
            self.assertTrue(start.wait(1))
            self.layer.update(other)
            release.set()
            self.settle(other)
            result = self.layer.surface
            if result is None:
                self.fail("The current map is missing")
            self.assertEqual(result.get_width(), other.width)
        install_fixture(self.path)
        cancel = Event()
        cancel.set()
        self.assertIsNone(render(self.path, FRAME, cancel))
