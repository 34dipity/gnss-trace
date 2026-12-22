import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from gnss.atlas import archive_path, read_tile
from gnss.basemap import Frame, render
from gnss.demo import Demo
from gnss.timing import load_leaps
from gnss.viewport import Tile, Viewport


class OfflineTests(unittest.TestCase):
    def test_local_leap_seconds_cover_the_demo_fix(self) -> None:
        table = load_leaps()
        if table is None:
            self.fail("Install the system leap second list from tzdata")
        demo = Demo()
        demo.start(0)
        reading = table.gps(demo.session.track[-1].fix.utc)
        if reading is None:
            self.fail("The leap second list does not cover the demo date")
        self.assertEqual((reading.offset, reading.week), (18, 2369))

    def test_demo_renders_without_opening_internet_sockets(self) -> None:
        tracer = shutil.which("strace")
        if not tracer:
            self.fail("Install strace to check the offline application")
        with TemporaryDirectory() as folder:
            trace = Path(folder) / "sockets"
            # Trace socket creation in the isolated demo process and its workers.
            subprocess.run(  # noqa: S603
                [
                    tracer,
                    "-f",
                    "-qq",
                    "-e",
                    "trace=socket",
                    "-o",
                    trace,
                    sys.executable,
                    "-m",
                    "tests.preview",
                    folder,
                ],
                check=True,
                timeout=45,
            )
            families = set(re.findall(r"\bsocket\((\w+)", trace.read_text()))
            self.assertIn("AF_UNIX", families)
            self.assertFalse(families.intersection({"AF_INET", "AF_INET6"}))
            for name in (
                "gnss-trace",
                "stationary",
                "idle",
                "narrow",
                "large-type",
                "clocks",
                "clocks-idle",
                "clocks-narrow",
                "clocks-large-type",
            ):
                self.assertTrue((Path(folder) / f"{name}.png").is_file())

    def test_tokyo_station_with_no_network(self) -> None:
        path = archive_path()
        self.assertTrue(path.is_file(), "Install the Japan archive first")
        landmarks = read_tile(path, Tile(14, 14552, 6451))
        self.assertIn("行幸通り", {feature.label for feature in landmarks})
        self.assertTrue(any(feature.layer == "building" for feature in landmarks))
        demo = Demo()
        demo.start(0)
        view = Viewport()
        view.recenter(demo.session.track[-1].fix)
        for zoom in (14, 17, 18, 21):
            view.zoom_by(zoom - view.zoom)
            frame = Frame(480, 320, 14, zoom, view.tiles(480, 320))
            with self.subTest(zoom=zoom):
                surface = render(path, frame, Event())
                if surface is None:
                    self.fail("Expected streets near Tokyo Station")
                self.assertEqual(surface.get_width(), 480)
                ink = sum(v < 200 for v in bytes(surface.get_data())[::4])
                self.assertGreater(ink, 100)


if __name__ == "__main__":
    unittest.main()
