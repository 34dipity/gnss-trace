from __future__ import annotations

from datetime import datetime
from statistics import median

import cairo

from gnss.gtk import BLANK, HORIZONTAL, VERTICAL, Gtk, label, metric, plot
from gnss.plots import draw_clock, draw_history
from gnss.session import Session
from gnss.timing import JST, Deltas, load_leaps, read_deltas


def _timestamp(stamp: datetime) -> str:
    unit = "microseconds" if stamp.microsecond % 1000 else "milliseconds"
    return f"{stamp:%Y-%m-%d}  {stamp.time().isoformat(timespec=unit)}"


def _week_seconds(us: int) -> str:
    seconds, fraction = divmod(us, 1_000_000)
    digits = f"{fraction:06d}" if fraction % 1000 else f"{fraction // 1000:03d}"
    return f"{seconds:,}.{digits} s"


def _difference(us: float) -> str:
    if us == 0:
        return "0.0 ms"
    sign = "+" if us > 0 else "\N{MINUS SIGN}"
    if abs(us) < 100:
        return f"{sign}{abs(us):g} µs"
    if abs(us) >= 10_000_000:
        return f"{sign}{abs(us) / 1_000_000:,.3f} s"
    return f"{sign}{abs(us) / 1000:,.1f} ms"


class ClockView:
    def __init__(self, *, simulated: bool) -> None:
        self.leaps = load_leaps()
        self._font = 14.0
        self._stamp: datetime | None = None
        self._samples: Deltas = ()
        self.root = Gtk.Box(orientation=VERTICAL, spacing=13)
        self.top = Gtk.Box(spacing=28)
        self.top.get_style_context().add_class("rule")
        self.dial = plot("Japan Standard Time")
        self.dial.set_hexpand(False)
        self.dial.connect("draw", self._draw_clock)
        self.top.add(self.dial)
        details = Gtk.Box(orientation=VERTICAL, spacing=12, valign=Gtk.Align.CENTER)
        self.top.pack_start(details, True, True, 0)
        self.root.add(self.top)
        clock = Gtk.Box(orientation=VERTICAL, spacing=1)
        clock.add(label("Japan Standard Time", "heading"))
        self.local = label(BLANK, "clock")
        clock.add(self.local)
        self.date = label(BLANK)
        clock.add(self.date)
        details.add(clock)

        self.rows: list[Gtk.Box] = []
        self.utc = label(BLANK, "clock-value")
        self.gps = label(BLANK, "clock-value")
        self.gps_label = label("GPS time")
        self.week = label(BLANK, "clock-value")
        self.computer = label(BLANK, "clock-value")
        source = "Simulated" if simulated else "Computer"
        for title, value in (
            (label("Receiver UTC"), self.utc),
            (self.gps_label, self.gps),
            (label("GPS week and time of week"), self.week),
            (label(f"{source} UTC at read"), self.computer),
        ):
            row = Gtk.Box(spacing=8)
            title.set_line_wrap(True)
            row.pack_start(title, True, True, 0)
            row.add(value)
            self.rows.append(row)
            details.add(row)
        self.rows[0].get_style_context().add_class("rule")

        heading = label(
            f"{source} read time \N{MINUS SIGN} fix time   ·   Last 60 s", "heading"
        )
        heading.get_style_context().add_class("rule")
        heading.set_line_wrap(True)
        self.root.add(heading)
        self.metrics = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=1,
            max_children_per_line=4,
            column_spacing=10,
            row_spacing=8,
        )
        self.latest = metric(self.metrics, "Latest")
        self.minimum = metric(self.metrics, "Minimum")
        self.middle = metric(self.metrics, "Median")
        self.maximum = metric(self.metrics, "Maximum")
        self.root.add(self.metrics)
        self.history = plot("Read time minus fix time over the last 60 seconds")
        self.history.connect("draw", self._draw_history)
        self.root.pack_start(self.history, True, True, 0)
        note = label(
            "The demo simulates both clocks and the delay in receiving each fix."
            if simulated
            else "The difference includes receiver processing, Bluetooth delay, "
            "and computer clock error."
        )
        note.get_style_context().add_class("rule")
        note.set_line_wrap(True)
        self.root.add(note)

    def layout(self, width: int, font: float) -> None:
        self._font = font
        narrow = width < 54 * font
        self.top.set_orientation(VERTICAL if narrow else HORIZONTAL)
        self.top.set_spacing(10 if narrow else 28)
        diameter = min(18 * font, width) if narrow else min(26 * font, width * 0.405)
        self.dial.set_size_request(-1 if narrow else int(diameter), int(diameter))
        self.metrics.set_max_children_per_line(2 if width < 37 * font else 4)
        for row in self.rows:
            row.set_orientation(VERTICAL if width < 30 * font else HORIZONTAL)
            row.set_spacing(2 if width < 30 * font else 8)
        style = self.local.get_style_context()
        if width < 28 * font:
            style.add_class("compact")
        else:
            style.remove_class("compact")
        self.history.set_size_request(-1, int(font * 10.5))

    def refresh(self, session: Session) -> None:
        utc = session.fix.utc if session.fix else None
        self._stamp = local = utc.astimezone(JST) if utc else None
        self.local.set_text(
            local.time().isoformat(timespec="milliseconds") if local else BLANK
        )
        self.date.set_text(f"{local:%Y-%m-%d}   ·   UTC+09:00" if local else BLANK)
        self.utc.set_text(_timestamp(utc) if utc else BLANK)
        gps = self.leaps.gps(utc) if self.leaps and utc else None
        if gps:
            self.gps_label.set_text(f"GPS time  ·  UTC {gps.offset:+d} s")
            self.gps.set_text(_timestamp(gps.time))
            self.week.set_text(f"{gps.week}  ·  {_week_seconds(gps.week_us)}")
        else:
            self.gps_label.set_text("GPS time  ·  Check tzdata" if utc else "GPS time")
            self.gps.set_text(BLANK)
            self.week.set_text(BLANK)
        read = session.track[-1].read_utc if utc else None
        self.computer.set_text(_timestamp(read) if read else BLANK)
        self._samples = read_deltas(session.track) if utc else ()
        values = [value for _, value in self._samples]
        self.latest.set_text(_difference(values[-1]) if values else BLANK)
        self.minimum.set_text(_difference(min(values)) if values else BLANK)
        self.middle.set_text(_difference(median(values)) if values else BLANK)
        self.maximum.set_text(_difference(max(values)) if values else BLANK)
        self.dial.get_accessible().set_description(
            _timestamp(local) + " JST" if local else "Waiting for a fix"
        )
        self.history.get_accessible().set_description(
            f"{len(values)} fixes. Latest {self.latest.get_text()}. "
            f"Minimum {self.minimum.get_text()}. Median {self.middle.get_text()}. "
            f"Maximum {self.maximum.get_text()}."
            if values
            else "No clock readings"
        )
        self.dial.queue_draw()
        self.history.queue_draw()

    def _draw_clock(
        self, area: Gtk.DrawingArea, cr: cairo.Context[cairo.Surface]
    ) -> bool:
        draw_clock(
            cr,
            area.get_allocated_width(),
            area.get_allocated_height(),
            self._font,
            self._stamp,
        )
        return True

    def _draw_history(
        self, area: Gtk.DrawingArea, cr: cairo.Context[cairo.Surface]
    ) -> bool:
        draw_history(
            cr,
            area.get_allocated_width(),
            area.get_allocated_height(),
            self._font,
            self._samples,
        )
        return True
