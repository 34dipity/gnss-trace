from __future__ import annotations

import math
from pathlib import Path

import cairo

from gnss.atlas import archive_path
from gnss.basemap import Basemap, Frame
from gnss.clocks import ClockView
from gnss.demo import Demo
from gnss.gtk import BLANK, HORIZONTAL, VERTICAL, Gdk, Gtk, label, metric, plot
from gnss.plots import draw_signals, draw_sky, draw_track, satellite_id, signal_height
from gnss.receiver import Phase, Receiver, clock
from gnss.session import Point, offset, save_track
from gnss.viewport import (
    LAT_LIMIT,
    MAX_ZOOM,
    MIN_ZOOM,
    Scatter,
    Viewport,
    recent,
    scatter,
)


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


def _button(label: str, icon: str, tooltip: str) -> Gtk.Button:
    button = Gtk.Button.new_with_mnemonic(label)
    button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    button.set_always_show_image(True)
    button.set_tooltip_text(tooltip)
    return button


def _chart(title: str, area: Gtk.DrawingArea, note: Gtk.Label) -> Gtk.Box:
    group = Gtk.Box(orientation=VERTICAL, spacing=9)
    group.add(label(title, "heading"))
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
        self.body: Gtk.Box = Gtk.Box(orientation=VERTICAL, spacing=12)
        paper = Gtk.Box(orientation=VERTICAL)
        paper.get_style_context().add_class("sheet")
        paper.pack_start(self.body, True, True, 0)
        self.root.add(paper)
        self.title: Gtk.Label = label("", "device")
        self.status: Gtk.Label = label("")
        self.status.set_line_wrap(True)
        self.notice: Gtk.Label = label("")
        self.notice.set_line_wrap(True)
        self.notice.set_no_show_all(True)
        self.header: Gtk.Box = Gtk.Box(spacing=12)
        heading = Gtk.Box(orientation=VERTICAL, spacing=3)
        heading.add(self.title)
        heading.add(self.status)
        self.header.pack_start(heading, True, True, 0)
        modes = Gtk.Box(valign=Gtk.Align.CENTER, homogeneous=True)
        modes.get_style_context().add_class("linked")
        self.position_button = Gtk.RadioButton.new_with_mnemonic(None, "Positio_n")
        self.clock_button = Gtk.RadioButton.new_with_mnemonic_from_widget(
            self.position_button, "C_locks"
        )
        for control, icon, tip in (
            (self.position_button, "find-location-symbolic", "Position (Ctrl+1)"),
            (self.clock_button, "preferences-system-time-symbolic", "Clocks (Ctrl+2)"),
        ):
            control.set_mode(False)
            control.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            control.set_always_show_image(True)
            control.set_tooltip_text(tip)
            modes.add(control)
        self.header.pack_start(modes, True, False, 0)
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
        self.pages = Gtk.Stack()
        self.pages.set_homogeneous(False)
        self.body.pack_start(self.pages, True, True, 0)
        position = Gtk.Box(orientation=VERTICAL, spacing=12)
        self.pages.add_named(position, "position")
        self.clocks = ClockView(simulated=isinstance(source, Demo))
        self.pages.add_named(self.clocks.root, "clocks")
        self.clock_button.connect("toggled", self._switch)

        metrics = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=1,
            max_children_per_line=5,
            column_spacing=8,
            row_spacing=8,
        )
        metrics.get_style_context().add_class("rule")
        self.used: Gtk.Label = metric(metrics, "Satellites used")
        self.speed: Gtk.Label = metric(metrics, "Ground speed")
        self.altitude: Gtk.Label = metric(metrics, "Altitude")
        self.hdop: Gtk.Label = metric(metrics, "HDOP")
        self.distance: Gtk.Label = metric(metrics, "From mark")
        position.add(metrics)
        self.charts: Gtk.Box = Gtk.Box(homogeneous=True, spacing=24)
        self.charts.get_style_context().add_class("rule")
        self.sky: Gtk.DrawingArea = plot("Satellite sky")
        self.trail: Gtk.DrawingArea = plot("Position trail")
        self.signals: Gtk.DrawingArea = plot("Signal strength")
        self.sky.connect("draw", self._draw_sky)
        self.trail.connect("draw", self._draw_track)
        self.signals.connect("draw", self._draw_signals)
        self.signals.connect("size-allocate", self._size_signals)
        self.legend: Gtk.Label = label("")
        self.trail_note: Gtk.Label = label("")
        self._points: tuple[Point, ...] = ()
        self._cloud: Scatter | None = None
        self.view = Viewport()
        self.map = Basemap(archive_path())
        self.root.connect("destroy", lambda *_: self.map.close())
        self.map_note = label("")
        self.map_note.set_line_wrap(True)
        self.trail.set_can_focus(True)
        self.trail.get_style_context().add_class("map")
        self.trail.connect("key-press-event", self._pan_key)
        self.drag = Gtk.GestureDrag.new(self.trail)
        self.drag.connect("drag-begin", self._drag_start)
        self.drag.connect("drag-update", self._drag_move)
        self._drag = (0.0, 0.0)
        self.map_toggle = Gtk.CheckButton.new_with_mnemonic("Offline Ma_p")
        self.map_toggle.set_tooltip_text("Show Streets From the Local Japan Map")
        installed = self.map.path.is_file()
        self.map_toggle.set_active(installed)
        self.map_toggle.set_sensitive(installed)
        self.map_toggle.connect("toggled", lambda *_: self.refresh())
        self.stationary = Gtk.CheckButton.new_with_mnemonic("S_tationary")
        self.stationary.set_tooltip_text("Hold the View and Show the Spread of Fixes")
        self.stationary.connect("toggled", self._center)
        self.zoom_in = _button("_In", "zoom-in-symbolic", "Zoom In (Ctrl++)")
        self.zoom_out = _button("_Out", "zoom-out-symbolic", "Zoom Out (Ctrl+-)")
        self.center = _button("C_enter", "find-location-symbolic", "Center and Follow")
        self.zoom_in.connect("clicked", lambda *_: self._zoom(1))
        self.zoom_out.connect("clicked", lambda *_: self._zoom(-1))
        self.center.connect("clicked", self._center)
        self.tools = Gtk.Box(spacing=10)
        self.tools.get_style_context().add_class("map-tools")
        zoom = Gtk.Box(spacing=8)
        for button in (self.zoom_out, self.zoom_in, self.center):
            zoom.add(button)
        layers = Gtk.Box(spacing=10)
        layers.add(self.map_toggle)
        layers.add(self.stationary)
        self.tools.add(zoom)
        self.tools.add(layers)
        trail_group = Gtk.Box(orientation=VERTICAL, spacing=7)
        trail_group.add(self.tools)
        trail_group.pack_start(self.trail, True, True, 0)
        self.trail_note.set_line_wrap(True)
        trail_group.add(self.trail_note)
        trail_group.add(self.map_note)
        self.charts.add(trail_group)
        self.charts.add(_chart("Satellite sky", self.sky, self.legend))
        position.pack_start(self.charts, True, True, 0)
        self.signal_row: Gtk.Box = Gtk.Box(spacing=10)
        self.signal_row.get_style_context().add_class("rule")
        self.signal_row.pack_start(label("Signal strength", "heading"), True, True, 0)
        self.strength: Gtk.Label = label("")
        self.strength.set_line_wrap(True)
        self.signal_row.add(self.strength)
        position.add(self.signal_row)
        position.add(self.signals)
        self.position: Gtk.Label = label("")
        self.position.set_selectable(True)
        self.position.set_line_wrap(True)
        self.position.get_style_context().add_class("rule")
        position.add(self.position)
        self._font = 14.0
        self._width = 1024
        self.layout(1024)
        self.refresh()

    def _switch(self, button: Gtk.RadioButton) -> None:
        self.pages.set_visible_child_name(
            "clocks" if button.get_active() else "position"
        )
        self.root.get_vadjustment().set_value(0)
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
        self.body.set_margin_top(14)
        self.body.set_margin_bottom(14)
        self.header.set_orientation(VERTICAL if width < 61 * self._font else HORIZONTAL)
        for group in (self.charts, self.signal_row):
            group.set_orientation(VERTICAL if narrow else HORIZONTAL)
        buttons_width = sum(
            b.get_preferred_width()[1] for b in self.actions.get_children()
        )
        self.actions.set_orientation(
            VERTICAL if width < buttons_width + 2 * margin + 36 else HORIZONTAL,
        )
        available = width - 2 * margin
        self.clocks.layout(available, self._font)
        chart_width = available if narrow else (available - 24) / 2
        tools_width = sum(b.get_preferred_width()[1] for b in self.tools.get_children())
        self.tools.set_orientation(
            VERTICAL if chart_width < tools_width + 16 else HORIZONTAL
        )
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

    def _center(self, _button: Gtk.Button) -> None:
        if self._points:
            fix = self._points[-1].fix
            if abs(fix.latitude) <= LAT_LIMIT:
                self.view.recenter(fix)
        self.refresh()

    def _zoom(self, steps: int) -> None:
        self.view.zoom_by(steps)
        self.refresh()

    def _drag_start(self, _gesture: Gtk.GestureDrag, _x: float, _y: float) -> None:
        self.trail.grab_focus()
        self._drag = (0.0, 0.0)

    def _drag_move(self, _gesture: Gtk.GestureDrag, x: float, y: float) -> None:
        self.view.pan(x - self._drag[0], y - self._drag[1])
        self._drag = (x, y)
        self.refresh()

    def _pan_key(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        motion = {
            Gdk.KEY_Left: (48, 0),
            Gdk.KEY_Right: (-48, 0),
            Gdk.KEY_Up: (0, 48),
            Gdk.KEY_Down: (0, -48),
        }
        if event.keyval not in motion or not self.view.center:
            return False
        self.view.pan(*motion[event.keyval])
        self.refresh()
        return True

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
        if self.clock_button.get_active():
            self.clocks.refresh(session)
            return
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
        self._refresh_trail()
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
            f"{self.distance.get_text()} from mark. {self.trail_note.get_text()} "
            f"{self.map_note.get_text()}",
        )
        self._signal_size()
        for panel in (self.sky, self.trail, self.signals):
            panel.queue_draw()

    def _refresh_trail(self) -> None:
        session = self.source.session
        self._points = recent(session.track)
        stationary = self.stationary.get_active()
        self._cloud = scatter(self._points) if stationary and session.fix else None
        mark = session.marked
        width = self.trail.get_allocated_width()
        height = self.trail.get_allocated_height()
        visible = bool(self._points and abs(self._points[-1].fix.latitude) <= LAT_LIMIT)
        if visible and width > 1 and height > 1:
            self.view.locate(self._points[-1].fix, width, height, stationary=stationary)
        self.zoom_in.set_sensitive(visible and self.view.zoom < MAX_ZOOM)
        self.zoom_out.set_sensitive(visible and self.view.zoom > MIN_ZOOM)
        self.center.set_sensitive(visible)
        frame = None
        if visible and self.map_toggle.get_active() and self.view.center is not None:
            frame = Frame(
                width,
                height,
                self._font,
                self.view.zoom,
                self.view.tiles(width, height),
            )
        self.map.update(frame)
        base = "Grid" if self.map_toggle.get_sensitive() else "Grid · Map not installed"
        self.map_note.set_text(self.map.status or base)
        if self._cloud:
            cloud = self._cloud
            note = (
                f"95% radius  {cloud.radius:.1f} m   ·   {cloud.count} fixes"
                f"   ·   {cloud.seconds:.1f} s"
            )
        elif not session.fix:
            note = "No current position"
        elif stationary:
            note = "Collecting fixes for the 95% radius…"
        else:
            start = f"□ Mark at {mark.fix.utc:%H:%M:%S} UTC" if mark else "□ Start"
            note = f"{start}    ◎ Current    Last 60 s"
        if not self.view.follow:
            note += "   ·   Panned"
        self.trail_note.set_text(note)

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
            self.view,
            self.map.surface,
            stationary=self.stationary.get_active(),
            cloud=self._cloud,
        )
        width, height = area.get_allocated_width(), area.get_allocated_height()
        cr.set_line_width(1)
        cr.rectangle(0.5, 0.5, width - 1, height - 1)
        cr.stroke()
        if area.has_visible_focus():
            Gtk.render_focus(
                area.get_style_context(), cr, 5, 5, width - 10, height - 10
            )
        return True
