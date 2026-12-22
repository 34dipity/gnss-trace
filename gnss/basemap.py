from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event

import cairo

from gnss.atlas import CREDIT, Feature, read_tile
from gnss.gtk import Pango, PangoCairo
from gnss.plots import BLACK, WHITE
from gnss.viewport import Place

type Canvas = cairo.Context[cairo.ImageSurface]
type Label = tuple[int, str, float, float]


@dataclass(frozen=True, slots=True)
class Frame:
    width: int
    height: int
    font: float
    zoom: int
    places: tuple[Place, ...]


def _labels(cr: Canvas, frame: Frame, candidates: list[Label]) -> None:
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription.from_string("Sans")
    font.set_absolute_size(frame.font * 0.89 * Pango.SCALE)
    layout.set_font_description(font)
    names: set[str] = set()
    reserved: list[tuple[float, float, float]] = []
    for _, name, x, y in sorted(candidates):
        if name in names:
            continue
        layout.set_text(name)
        width, height = layout.get_pixel_size()
        if not (width / 2 + 6 < x < frame.width - width / 2 - 6):
            continue
        if not (height * 1.4 < y < frame.height - height * 2):
            continue
        if any(
            abs(a - x) < (w + width) / 2 + frame.font * 2 and abs(b - y) < 2.3 * height
            for a, b, w in reserved
        ):
            continue
        names.add(name)
        reserved.append((x, y, width))
        left, top = round(x - width / 2), round(y - height / 2)
        cr.set_source_rgb(*WHITE)
        cr.rectangle(left - 3, top - 1, width + 6, height + 2)
        cr.fill()
        cr.move_to(left, top)
        cr.set_source_rgb(*BLACK)
        PangoCairo.show_layout(cr, layout)


def _paint(cr: Canvas, item: Feature, frame: Frame) -> None:
    cr.set_source_rgb(*BLACK)
    cr.set_dash([])
    if item.layer == "water":
        cr.save()
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.clip_preserve()
        cr.set_line_width(1)
        cr.stroke()
        cr.set_line_width(0.65)
        for x in range(-frame.height, frame.width, 7):
            cr.move_to(x, 0)
            cr.rel_line_to(frame.height, frame.height)
        cr.stroke()
        cr.restore()
    elif item.layer == "transportation":
        if item.kind in {"rail", "transit"}:
            cr.set_dash([5, 3])
            cr.set_line_width(1.4)
        elif item.kind in {"path", "track"}:
            cr.set_dash([2, 3])
            cr.set_line_width(0.85)
        else:
            major = item.kind in {"primary", "secondary", "trunk", "motorway"}
            width = (5 if major else 2) * max(1, frame.zoom - 15) / 2
            cr.set_line_width(width + 1.7)
            cr.stroke_preserve()
            cr.set_line_width(width)
            cr.set_source_rgb(*WHITE)
        cr.stroke()
    else:
        cr.set_line_width(0.65 if item.layer == "building" else 1.35)
        cr.stroke()


def _draw_tile(
    cr: Canvas,
    frame: Frame,
    place: Place,
    items: tuple[Feature, ...],
    labels: list[Label],
) -> bool:
    cr.save()
    cr.rectangle(place.x, place.y, place.size, place.size)
    cr.clip()
    drawn = False
    for item in items:
        if item.layer in {"place", "poi", "transportation_name"}:
            line = item.paths[0]
            x, y = line[len(line) // 2]
            px, py = place.x + x * place.size, place.y + y * place.size
            if 0 <= px < frame.width and 0 <= py < frame.height:
                priority = {"place": 0, "poi": 1, "transportation_name": 2}
                labels.append((priority[item.layer], item.label, px, py))
            continue
        if frame.zoom < 16 and (
            item.layer == "building" or item.kind in {"path", "service"}
        ):
            continue
        for path in item.paths:
            for index, (x, y) in enumerate(path):
                point = place.x + x * place.size, place.y + y * place.size
                if index == 0:
                    cr.move_to(*point)
                else:
                    cr.line_to(*point)
        left, top, right, bottom = cr.path_extents()
        if right < 0 or bottom < 0 or left > frame.width or top > frame.height:
            cr.new_path()
            continue
        _paint(cr, item, frame)
        drawn = True
    cr.restore()
    return drawn


def render(path: Path, frame: Frame, cancel: Event) -> cairo.ImageSurface | None:
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, frame.width, frame.height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(*WHITE)
    cr.paint()
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    labels: list[Label] = []
    drawn = False
    for place in frame.places:
        if cancel.is_set():
            return None
        items = read_tile(path, place.tile)
        drawn |= _draw_tile(cr, frame, place, items, labels)
    if not drawn:
        return None
    _labels(cr, frame, labels)
    surface.flush()
    return surface


class Basemap:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.surface: cairo.ImageSurface | None = None
        self.status = ""
        self._frame: Frame | None = None
        self._job: Future[cairo.ImageSurface | None] | None = None
        self._cancel = Event()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="offline-map")

    def update(self, frame: Frame | None) -> None:
        if frame != self._frame:
            self._cancel.set()
            self._frame = frame
            self.surface = None
            self.status = "Loading offline map…" if frame else ""
        if self._job is not None:
            if not self._job.done():
                return
            result, self._job = self._job, None
            if not self._cancel.is_set():
                if result.exception() is not None:
                    self.status = "Grid · Cannot read the offline map"
                else:
                    self.surface = result.result()
                    self.status = (
                        CREDIT if self.surface else "Grid · No map features here"
                    )
                return
        if frame and self._cancel.is_set():
            self._cancel = Event()
            self._job = self._pool.submit(render, self.path, frame, self._cancel)

    def close(self) -> None:
        self._cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)
