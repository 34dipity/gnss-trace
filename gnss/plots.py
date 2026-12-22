from __future__ import annotations

import math
from collections.abc import Sequence

import cairo

from gnss.nmea import Fix, Satellite
from gnss.session import Point, offset

BLACK = (0.0, 0.0, 0.0)
WHITE = (1.0, 1.0, 1.0)
type XY = tuple[float, float]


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


def draw_track[S: cairo.Surface](
    cr: cairo.Context[S],
    width: int,
    height: int,
    font: float,
    points: Sequence[Point],
    mark: Fix | None,
    live: bool,
) -> None:
    cr.set_source_rgb(*BLACK)
    cr.paint()
    if not points:
        _text(cr, "No track yet", width / 2, height / 2, font, reverse=True)
        return
    origin = mark or points[0].fix
    data = [(p.segment, *offset(origin, p.fix)) for p in points]
    xs = [0.0, *(x for _, x, _ in data)]
    ys = [0.0, *(y for _, _, y in data)]
    center = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    dx, dy = max(xs) - min(xs), max(ys) - min(ys)
    plot_w = max(1.0, width - 4 * font)
    plot_h = max(1.0, height - 6 * font)
    pixel = max(dx / plot_w, dy / plot_h, 2 / plot_h)
    step = grid_step(pixel * min(plot_w, plot_h))
    spacing = step / pixel
    cx = width / 2 - center[0] / pixel
    cy = height / 2 + center[1] / pixel

    cr.set_source_rgb(*WHITE)
    cr.set_line_width(1)
    for i in range(math.ceil(width / spacing)):
        for j in range(math.ceil(height / spacing)):
            x = math.floor(cx % spacing + i * spacing) + 0.5
            y = math.floor(cy % spacing + j * spacing) + 0.5
            cr.move_to(x - 2.5, y)
            cr.line_to(x + 2.5, y)
            cr.move_to(x, y - 2.5)
            cr.line_to(x, y + 2.5)
    cr.stroke()
    cr.set_line_width(2.5)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    previous = -1
    for segment, east, north in data:
        px, py = cx + east / pixel, cy - north / pixel
        if segment != previous:
            cr.move_to(px, py)
            previous = segment
        else:
            cr.line_to(px, py)
    cr.stroke()

    cr.set_source_rgb(*BLACK)
    cr.rectangle(cx - 5, cy - 5, 10, 10)
    cr.fill_preserve()
    cr.set_source_rgb(*WHITE)
    cr.stroke()
    if live:
        _, east, north = data[-1]
        px, py = cx + east / pixel, cy - north / pixel
        cr.set_source_rgb(*BLACK)
        _circle(cr, px, py, 10, fill=True)
        cr.set_source_rgb(*WHITE)
        _circle(cr, px, py, 9, fill=False)
        _circle(cr, px, py, 4, fill=True)
    _text(cr, "N", width / 2, 1.2 * font, font, reverse=True)
    baseline = height - font * 1.35
    cr.set_line_width(1.5)
    cr.move_to(font, baseline - 5)
    cr.line_to(font, baseline)
    cr.line_to(font + spacing, baseline)
    cr.line_to(font + spacing, baseline - 5)
    cr.stroke()
    label = f"{step:g} m" if step < 1000 else f"{step / 1000:g} km"
    _text(cr, label, spacing + 3.4 * font, baseline - 3, font, reverse=True)
