from __future__ import annotations

import math
from collections.abc import Sequence

import cairo

from gnss.nmea import Fix, Satellite
from gnss.session import Point
from gnss.viewport import LAT_LIMIT, XY, Scatter, Viewport

BLACK = (0.0, 0.0, 0.0)
WHITE = (1.0, 1.0, 1.0)


def polar(azimuth: float, elevation: float) -> XY:
    radius = 1 - elevation / 90
    angle = math.radians(azimuth)
    return radius * math.sin(angle), -radius * math.cos(angle)


def grid_step(span: float) -> float:
    desired = max(span / 5, 0.2)
    factor = 10.0 ** math.floor(math.log10(desired))
    for scale in (1, 2, 5):
        if factor * scale >= desired:
            return factor * scale
    return factor * 10


def _text[S: cairo.Surface](
    cr: cairo.Context[S],
    value: str,
    x: float,
    y: float,
    size: float,
    *,
    reverse: bool = False,
) -> None:
    cr.select_font_face("sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(size)
    box = cr.text_extents(value)
    left = round(x - box.width / 2)
    top = round(y - box.height / 2)
    cr.set_source_rgb(*(BLACK if reverse else WHITE))
    cr.rectangle(left - 2, top - 2, box.width + 4, box.height + 4)
    cr.fill()
    cr.set_source_rgb(*(WHITE if reverse else BLACK))
    cr.move_to(left - box.x_bearing, top - box.y_bearing)
    cr.show_text(value)


def _circle[S: cairo.Surface](
    cr: cairo.Context[S], x: float, y: float, radius: float, *, fill: bool
) -> None:
    cr.new_sub_path()
    cr.arc(x, y, radius, 0, math.tau)
    if fill:
        cr.fill()
    else:
        cr.stroke()


def satellite_id(sat: Satellite) -> str:
    return f"{sat.system}{sat.number:02d}"


def draw_sky[S: cairo.Surface](
    cr: cairo.Context[S],
    width: int,
    height: int,
    font: float,
    satellites: Sequence[Satellite],
    used: frozenset[int],
) -> None:
    w, h = width / 2, height / 2
    margin = 2.4 * font
    radius = max(1, min(w, h) - margin)
    cr.set_source_rgb(*WHITE)
    cr.paint()
    cr.set_source_rgb(*BLACK)
    cr.set_line_width(1.5)
    _circle(cr, w, h, radius, fill=False)
    cr.set_line_width(1)
    for degree in range(0, 360, 5):
        x, y = polar(degree, 0)
        length = font * (0.55 if degree % 30 == 0 else 0.22)
        cr.move_to(w + x * radius, h + y * radius)
        cr.line_to(w + x * (radius + length), h + y * (radius + length))
    cr.stroke()
    cr.set_dash([2, 4])
    for fraction in (1 / 3, 2 / 3):
        _circle(cr, w, h, radius * fraction, fill=False)
    for degree in range(0, 180, 45):
        x, y = polar(degree, 0)
        cr.move_to(w + x * radius, h + y * radius)
        cr.line_to(w - x * radius, h - y * radius)
    cr.stroke()
    cr.set_dash([])
    reserved: list[XY] = []
    for degree, title in enumerate("NESW"):
        x, y = polar(degree * 90, 0)
        tx, ty = w + x * (radius + 1.55 * font), h + y * (radius + 1.55 * font)
        _text(cr, title, tx, ty, font)
        reserved.append((tx, ty))
    visible = []
    for sat in satellites:
        if sat.azimuth is None or sat.elevation is None:
            continue
        x, y = polar(sat.azimuth, sat.elevation)
        visible.append((sat, w + x * radius, h + y * radius))
    if not visible:
        _text(cr, "No satellite positions", w, h, font)
        return

    locations = [(x, y) for _, x, y in visible]
    for sat, x, y in sorted(visible, key=lambda p: p[0].number not in used):
        for a, b in (
            (0, -1.25),
            (0, 1.25),
            (2.15, 0),
            (-2.15, 0),
            (1.6, -1.2),
            (-1.6, -1.2),
            (1.6, 1.2),
            (-1.6, 1.2),
        ):
            tx, ty = x + a * font, y + b * font
            if not (1.7 * font < tx < width - 1.7 * font and font < ty < height - font):
                continue
            if any(
                abs(tx - px) < 3.2 * font and abs(ty - py) < 1.2 * font
                for px, py in reserved
            ):
                continue
            if any(
                abs(tx - px) < 2 * font and abs(ty - py) < 1.14 * font
                for px, py in locations
            ):
                continue
            _text(cr, satellite_id(sat), tx, ty, font * 0.87)
            reserved.append((tx, ty))
            break
    for sat, x, y in visible:
        cr.set_source_rgb(*WHITE)
        _circle(cr, x, y, 0.56 * font, fill=True)
        cr.set_source_rgb(*BLACK)
        cr.set_line_width(2)
        _circle(cr, x, y, 0.39 * font, fill=sat.number in used)


def _columns(width: int, font: float) -> int:
    return max(1, int(width / (font * 3.35)))


def signal_height(width: int, count: int, font: float) -> int:
    rows = math.ceil(count / _columns(width, font))
    return math.ceil(font * (8 * rows if rows else 3))


def draw_signals[S: cairo.Surface](
    cr: cairo.Context[S],
    width: int,
    font: float,
    satellites: Sequence[Satellite],
    used: frozenset[int],
) -> None:
    cr.set_source_rgb(*WHITE)
    cr.paint()
    if not satellites:
        _text(cr, "No signal readings", width / 2, 1.5 * font, font)
        return
    rows = math.ceil(len(satellites) / _columns(width, font))
    columns = math.ceil(len(satellites) / rows)
    pitch = width / columns
    thickness = min(1.65 * font, pitch * 0.48)
    limit = max(55, max(s.signal or 0 for s in satellites))
    cr.set_line_width(1.5)
    for i, sat in enumerate(sorted(satellites, key=satellite_id)):
        row, column = divmod(i, columns)
        x, base = (column + 0.5) * pitch, (row * 8 + 6) * font
        y = base - (sat.signal or 0) * 4.5 * font / limit
        cr.set_source_rgb(*BLACK)
        cr.rectangle(x - thickness / 2, y, thickness, max(1, base - y))
        if sat.number in used:
            cr.fill()
        else:
            cr.stroke()
        value = str(sat.signal) if sat.signal is not None else "—"
        _text(cr, value, x, y - font * 0.76, font)
        _text(cr, satellite_id(sat), x, base + font, font * 0.88)


def _scale[S: cairo.Surface](
    cr: cairo.Context[S],
    width: int,
    height: int,
    font: float,
    step: float,
    pixels: float,
) -> None:
    _text(cr, "N", width - 1.25 * font, 1.25 * font, font, reverse=True)
    baseline = height - font
    cr.set_source_rgb(*WHITE)
    cr.rectangle(3, baseline - font * 1.2, pixels + 6.7 * font, 1.9 * font)
    cr.fill()
    cr.set_source_rgb(*BLACK)
    cr.set_line_width(2)
    cr.move_to(font, baseline - 5)
    cr.line_to(font, baseline)
    cr.line_to(font + pixels, baseline)
    cr.line_to(font + pixels, baseline - 5)
    cr.stroke()
    label = f"{step:g} m" if step < 1000 else f"{step / 1000:g} km"
    _text(cr, label, pixels + 3.7 * font, baseline - 3, font)


def _grid[S: cairo.Surface](
    cr: cairo.Context[S], width: int, height: int, spacing: float, view: Viewport
) -> None:
    cr.set_source_rgb(*BLACK)
    cr.set_line_width(1)
    cx, cy = view.center or (0, 0)
    left, top = width / 2 - cx / view.unit, height / 2 - cy / view.unit
    for i in range(math.ceil(width / spacing)):
        for j in range(math.ceil(height / spacing)):
            x = math.floor(left % spacing + i * spacing) + 0.5
            y = math.floor(top % spacing + j * spacing) + 0.5
            cr.move_to(x - 2.5, y)
            cr.line_to(x + 2.5, y)
            cr.move_to(x, y - 2.5)
            cr.line_to(x, y + 2.5)
    cr.stroke()


def _outline[S: cairo.Surface](cr: cairo.Context[S], thickness: float) -> None:
    cr.set_source_rgb(*WHITE)
    cr.set_line_width(thickness + 4)
    cr.stroke_preserve()
    cr.set_source_rgb(*BLACK)
    cr.set_line_width(thickness)
    cr.stroke()


def draw_track[S: cairo.Surface](
    cr: cairo.Context[S],
    width: int,
    height: int,
    font: float,
    points: Sequence[Point],
    mark: Fix | None,
    live: bool,
    view: Viewport,
    surface: cairo.ImageSurface | None,
    *,
    stationary: bool,
    cloud: Scatter | None,
) -> None:
    cr.set_source_rgb(*WHITE)
    cr.paint()
    if not points:
        _text(cr, "No track yet", width / 2, height / 2, font)
        return
    if abs(points[-1].fix.latitude) > LAT_LIMIT or view.center is None:
        _text(cr, "Outside the map projection", width / 2, height / 2, font)
        return
    step = grid_step(view.meters_per_pixel * min(width * 0.7, height))
    spacing = step / view.meters_per_pixel
    if surface is None:
        _grid(cr, width, height, spacing, view)
    else:
        cr.set_source_surface(surface, 0, 0)
        cr.paint()
    cr.save()
    cr.translate(width / 2, height / 2)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    previous: int | None = None
    for point in points:
        fix = point.fix
        if abs(fix.latitude) > LAT_LIMIT:
            previous = None
            continue
        x, y = view.xy(fix.latitude, fix.longitude)
        if stationary:
            if point.segment == points[-1].segment:
                cr.move_to(x, y)
                cr.line_to(x, y)
        elif previous == point.segment:
            cr.line_to(x, y)
        else:
            cr.move_to(x, y)
        previous = point.segment
    _outline(cr, 3.5)
    if cloud and abs(cloud.latitude) <= LAT_LIMIT:
        x, y = view.xy(cloud.latitude, cloud.longitude)
        radius = cloud.radius / view.meters_per_pixel
        cr.new_sub_path()
        cr.arc(x, y, radius, 0, math.tau)
        cr.set_dash([5, 5])
        _outline(cr, 1.8)
        cr.set_dash([])
        cr.move_to(x - 6, y)
        cr.line_to(x + 6, y)
        cr.move_to(x, y - 6)
        cr.line_to(x, y + 6)
        _outline(cr, 2)
    origin = mark or (None if stationary else points[0].fix)
    if origin and abs(origin.latitude) <= LAT_LIMIT:
        x, y = view.xy(origin.latitude, origin.longitude)
        cr.rectangle(x - 5, y - 5, 10, 10)
        _outline(cr, 2.5)
    if live:
        current = points[-1].fix
        x, y = view.xy(current.latitude, current.longitude)
        cr.set_source_rgb(*WHITE)
        _circle(cr, x, y, 12, fill=True)
        cr.set_source_rgb(*BLACK)
        cr.set_line_width(3)
        _circle(cr, x, y, 9, fill=False)
        _circle(cr, x, y, 4, fill=True)
    cr.restore()
    _scale(cr, width, height, font, step, spacing)
