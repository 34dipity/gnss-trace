from __future__ import annotations

import math
from itertools import islice
from pathlib import Path

import cairo

from gnss.demo import Demo
from gnss.gtk import Gdk, Gtk
from gnss.plots import draw_signals, draw_sky, draw_track, satellite_id, signal_height
from gnss.receiver import Phase, Receiver, clock
from gnss.session import Point, offset, save_track

HORIZONTAL = Gtk.Orientation.HORIZONTAL
VERTICAL = Gtk.Orientation.VERTICAL
BLANK = "—"


def install_style() -> None:
    screen = Gdk.Screen.get_default()
    if screen is None:
        raise RuntimeError("A graphical display is required")
    provider = Gtk.CssProvider()
    provider.load_from_data(Path(__file__).with_name("style.css").read_bytes())
    Gtk.StyleContext.add_provider_for_screen(
        screen,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def _label(text: str, style: str = "count") -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0)
    label.get_style_context().add_class(style)
    return label


def _button(label: str, icon: str, tooltip: str) -> Gtk.Button:
    button = Gtk.Button.new_with_mnemonic(label)
    button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    button.set_always_show_image(True)
    button.set_tooltip_text(tooltip)
    return button


def _plot(name: str) -> Gtk.DrawingArea:
    area = Gtk.DrawingArea()
    area.set_hexpand(True)
    area.get_accessible().set_name(name)
    return area


def _metric(metrics: Gtk.FlowBox, title: str) -> Gtk.Label:
    column = Gtk.Box(orientation=VERTICAL, spacing=2)
    value = _label(BLANK, "readout")
    column.add(_label(title))
    column.add(value)
    metrics.add(column)
    return value


def _chart(title: str, area: Gtk.DrawingArea, note: Gtk.Label) -> Gtk.Box:
    group = Gtk.Box(orientation=VERTICAL, spacing=9)
    group.add(_label(title, "heading"))
    group.pack_start(area, True, True, 0)
    note.set_line_wrap(True)
    group.add(note)
    return group


def _number(value: float | None, unit: str = "", digits: int = 1) -> str:
    return f"{value:.{digits}f}{unit}" if value is not None else BLANK


class Dashboard:
    def __init__(self, source: Receiver | Demo) -> None:
        self.source: Receiver | Demo = source
        self.root: Gtk.ScrolledWindow = Gtk.ScrolledWindow()
        self.root.get_style_context().add_class("trace")
        self.root.connect("size-allocate", self._resize)
        self.body: Gtk.Box = Gtk.Box(orientation=VERTICAL, spacing=16)
        paper = Gtk.Box(orientation=VERTICAL)
        paper.get_style_context().add_class("sheet")
        paper.pack_start(self.body, True, True, 0)
        self.root.add(paper)
        self.title: Gtk.Label = _label("", "device")
        self.status: Gtk.Label = _label("")
        self.status.set_line_wrap(True)
        self.notice: Gtk.Label = _label("")
        self.notice.set_line_wrap(True)
        self.notice.set_no_show_all(True)
        self.header: Gtk.Box = Gtk.Box(spacing=12)
        heading = Gtk.Box(orientation=VERTICAL, spacing=3)
        heading.add(self.title)
        heading.add(self.status)
        self.header.pack_start(heading, True, True, 0)
        self.actions: Gtk.Box = Gtk.Box(spacing=10, valign=Gtk.Align.CENTER)
        self.mark_button: Gtk.Button = _button(
            "_Mark",
            "mark-location-symbolic",
            "Set a Position and Signal Reference",
        )
        self.mark_button.get_style_context().add_class("primary")
        self.save_button: Gtk.Button = _button(
            "_Save GPX",
            "document-save-symbolic",
            "Save the Recent Track to a File",
        )
        self.link_button: Gtk.Button = _button(
            "_Connect",
            "bluetooth-active-symbolic",
            "Connect to the Paired Receiver",
        )
        self.mark_button.connect("clicked", self._mark)
        self.link_button.connect("clicked", self._toggle)
        self.save_button.connect("clicked", self._choose)
        for button in (self.mark_button, self.save_button, self.link_button):
            self.actions.add(button)
        self.header.add(self.actions)
        self.body.add(self.header)
        self.body.add(self.notice)

        metrics = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=1,
            max_children_per_line=5,
            column_spacing=8,
            row_spacing=8,
        )
        metrics.get_style_context().add_class("rule")
        self.used: Gtk.Label = _metric(metrics, "Satellites used")
        self.speed: Gtk.Label = _metric(metrics, "Ground speed")
        self.altitude: Gtk.Label = _metric(metrics, "Altitude")
        self.hdop: Gtk.Label = _metric(metrics, "HDOP")
        self.distance: Gtk.Label = _metric(metrics, "From mark")
        self.body.add(metrics)
        self.charts: Gtk.Box = Gtk.Box(homogeneous=True, spacing=24)
        self.charts.get_style_context().add_class("rule")
        self.sky: Gtk.DrawingArea = _plot("Satellite sky")
        self.trail: Gtk.DrawingArea = _plot("Position trail")
        self.signals: Gtk.DrawingArea = _plot("Signal strength")
        self.sky.connect("draw", self._draw_sky)
        self.trail.connect("draw", self._draw_track)
        self.signals.connect("draw", self._draw_signals)
        self.signals.connect("size-allocate", self._size_signals)
        self.legend: Gtk.Label = _label("")
        self.trail_note: Gtk.Label = _label("")
        self.charts.add(_chart("Satellite sky", self.sky, self.legend))
        self.charts.add(_chart("Position trail", self.trail, self.trail_note))
        self.body.pack_start(self.charts, True, True, 0)
        self.signal_row: Gtk.Box = Gtk.Box(spacing=10)
        self.signal_row.get_style_context().add_class("rule")
        self.signal_row.pack_start(_label("Signal strength", "heading"), True, True, 0)
        self.strength: Gtk.Label = _label("")
        self.strength.set_line_wrap(True)
        self.signal_row.add(self.strength)
        self.body.add(self.signal_row)
        self.body.add(self.signals)
        self.position: Gtk.Label = _label("")
        self.position.set_selectable(True)
        self.position.set_line_wrap(True)
        self.position.get_style_context().add_class("rule")
        self.body.add(self.position)
        self._font = 14.0
        self._width = 1024
        self._points: tuple[Point, ...] = ()
        self.layout(1024)
        self.refresh()

    def _resize(self, _widget: Gtk.Widget, rect: Gdk.Rectangle) -> None:
        self.layout(rect.width)

    def layout(self, width: int) -> None:
        self._width = width
        self._font = max(
            12, self.body.create_pango_layout("M").get_pixel_size()[1] * 0.78
        )
        narrow = width < 51 * self._font
        margin = 16 if narrow else max(28, (width - 1220) // 2)
        self.body.set_margin_start(margin)
        self.body.set_margin_end(margin)
        self.body.set_margin_top(18)
        self.body.set_margin_bottom(18)
        for group in (self.header, self.charts, self.signal_row):
            group.set_orientation(VERTICAL if narrow else HORIZONTAL)
        buttons_width = sum(
            b.get_preferred_width()[1] for b in self.actions.get_children()
        )
        self.actions.set_orientation(
            VERTICAL if width < buttons_width + 2 * margin + 36 else HORIZONTAL,
        )
        available = width - 2 * margin
        ideal = max(self._font * 20, available * (0.9 if narrow else 0.31))
        height = max(265, int(min(available, self._font * 24, ideal)))
        for panel in (self.sky, self.trail):
            panel.set_size_request(-1, height)
        self._signal_size()

    def _size_signals(self, _widget: Gtk.Widget, _rect: Gdk.Rectangle) -> None:
        self._signal_size()

    def _signal_size(self) -> None:
        content = self.signals.get_allocated_width()
        if content <= 1:
            content = self._width - 2 * self.body.get_margin_start()
        height = signal_height(
            max(1, content), len(self.source.session.satellites), self._font
        )
        if self.signals.get_size_request()[1] != height:
            self.signals.set_size_request(-1, height)

    def _toggle(self, _button: Gtk.Button) -> None:
        self.notice.hide()
        if self.source.phase in {Phase.IDLE, Phase.ERROR}:
            self.source.start(clock())
        elif isinstance(self.source, Demo):
            self.source.pause()
        else:
            self.source.stop()
        self.refresh()

    def _mark(self, _button: Gtk.Button) -> None:
        self.source.session.mark()
        self.notice.hide()
        self.refresh()

    def _choose(self, _button: Gtk.Button) -> None:
        host = self.root.get_toplevel()
        if not isinstance(host, Gtk.Window):
            return
        chooser = Gtk.FileChooserNative.new(
            "Save GPX Track",
            host,
            Gtk.FileChooserAction.SAVE,
            "_Save",
            "_Cancel",
        )
        chooser.set_local_only(True)
        name = "demo" if isinstance(self.source, Demo) else "track"
        chooser.set_current_name(f"gnss-{name}.gpx")
        try:
            if chooser.run() == Gtk.ResponseType.ACCEPT:
                path = chooser.get_filename()
                if path:
                    self.export(Path(path))
        finally:
            chooser.destroy()

    def export(self, path: Path | None) -> None:
        if path is None:
            return
        try:
            save_track(path, tuple(self.source.session.track))
        except FileExistsError:
            message = "The file already exists. Choose a different name."
        except (OSError, ValueError):
            message = "Could not save the track. Choose a writable local folder."
        else:
            message = f"Saved {path.name}."
        self.notice.set_text(message)
        self.notice.show()

    def _connection(self) -> None:
        source, session = self.source, self.source.session
        demo = isinstance(source, Demo)
        phase = source.phase
        active = phase not in {Phase.IDLE, Phase.ERROR}
        if isinstance(source, Demo):
            self.title.set_text("Demo · Simulated data")
            action, icon, tip = (
                ("_Pause", "media-playback-pause-symbolic", "Pause Simulated Data")
                if active
                else (
                    "_Resume",
                    "media-playback-start-symbolic",
                    "Resume Simulated Data",
                )
            )
        else:
            self.title.set_text(source.device.name if source.device else "DG-PRO1S")
            action, icon, tip = (
                ("_Disconnect", "bluetooth-disabled-symbolic", "Release the Receiver")
                if active
                else (
                    "_Connect",
                    "bluetooth-active-symbolic",
                    "Connect to the Paired Receiver",
                )
            )
        if self.link_button.get_label() != action:
            self.link_button.set_label(action)
            self.link_button.set_image(
                Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
            )
            self.link_button.set_tooltip_text(tip)
        if phase == Phase.LIVE:
            dimension = (
                f"{session.dimension}D fix" if session.dimension else "Position fix"
            )
            status = f"{dimension}   ·   {_number(session.rate, ' Hz')}"
        elif demo and not active:
            status = "Paused"
        elif phase == Phase.ERROR:
            status = source.detail
        elif phase == Phase.SEARCHING:
            status = "Receiving data. Move the receiver to an open view of the sky."
        elif phase == Phase.IDLE:
            status = "Disconnected. Connect to resume."
        else:
            status = phase.value
        self.status.set_text(status)
        self.mark_button.set_sensitive(session.fix is not None)
        self.save_button.set_sensitive(bool(session.track))

    def refresh(self) -> None:
        self._connection()
        session = self.source.session
        fix, geo, mark = session.fix, session.readout, session.marked
        self.used.set_text(str(geo.used) if geo else BLANK)
        self.hdop.set_text(_number(geo.hdop if geo else None, digits=2))
        self.speed.set_text(_number(fix.speed if fix else None, " km/h"))
        self.altitude.set_text(_number(geo.altitude if geo else None, " m"))
        distance = math.hypot(*offset(mark.fix, fix)) if mark and fix else None
        self.distance.set_text(
            _number(distance / 1000, " km", 2)
            if distance and distance >= 1000
            else _number(distance, " m")
        )
        satellites = session.satellites
        count = len(satellites)
        partial = session.partial_sky
        summary = f"{count} reported · Partial sky" if partial else f"{count} in view"
        if not count:
            summary = "No satellite reports"
        self.legend.set_text(f"{summary}     ● Used in fix     ○ Other")
        self._points = tuple(reversed(tuple(islice(reversed(session.track), 600))))
        if mark:
            self.trail_note.set_text(
                f"□ Mark at {mark.fix.utc:%H:%M:%S} UTC     ◎ Current"
            )
        else:
            self.trail_note.set_text("□ Start     ◎ Current     Last 600 fixes")
        strength = None if partial else session.strength
        reading = (
            "Waiting for satellite reports"
            if partial
            else f"Top four mean  {_number(strength, ' dB-Hz')}"
        )
        if mark and mark.signal is not None and strength is not None:
            reading += f"   ·   {strength - mark.signal:+.1f} since mark"
        self.strength.set_text(reading)
        position = "No current position"
        if fix:
            position = (
                f"{abs(fix.latitude):.6f}° {'N' if fix.latitude >= 0 else 'S'}     "
                f"{abs(fix.longitude):.6f}° {'E' if fix.longitude >= 0 else 'W'}     "
                f"{fix.utc:%H:%M:%S} UTC"
            )
        selected, _, _ = self.position.get_selection_bounds()
        if not selected or not fix:
            self.position.set_text(
                f"{position}     ·     {len(session.track):,} fixes in memory"
            )
        details = ". ".join(
            f"{satellite_id(s)}  {_number(s.elevation, '°', 0)} elevation, "
            f"{_number(s.azimuth, '°', 0)} azimuth, "
            f"{_number(s.signal, ' dB-Hz', 0)}"
            + (", used" if s.number in session.used else "")
            for s in satellites
        )
        self.sky.get_accessible().set_description(details or "No satellite positions")
        self.signals.get_accessible().set_description(details or "No signals")
        self.trail.get_accessible().set_description(
            f"{position}. {len(self._points)} recent fixes. "
            f"{self.distance.get_text()} from mark.",
        )
        self._signal_size()
        for panel in (self.sky, self.trail, self.signals):
            panel.queue_draw()

    def _draw_sky(
        self, area: Gtk.DrawingArea, cr: cairo.Context[cairo.Surface]
    ) -> bool:
        session = self.source.session
        draw_sky(
            cr,
            area.get_allocated_width(),
            area.get_allocated_height(),
            self._font,
            session.satellites,
            session.used,
        )
        return True

    def _draw_signals(
        self, area: Gtk.DrawingArea, cr: cairo.Context[cairo.Surface]
    ) -> bool:
        session = self.source.session
        draw_signals(
            cr, area.get_allocated_width(), self._font, session.satellites, session.used
        )
        return True

    def _draw_track(
        self, area: Gtk.DrawingArea, cr: cairo.Context[cairo.Surface]
    ) -> bool:
        session = self.source.session
        mark = session.marked
        draw_track(
            cr,
            area.get_allocated_width(),
            area.get_allocated_height(),
            self._font,
            self._points,
            mark.fix if mark else None,
            session.fix is not None,
        )
        return True
