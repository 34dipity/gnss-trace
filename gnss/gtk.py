import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")

# Select the toolkit version before importing its dynamic bindings.
from gi.repository import Gdk, Gtk, Pango, PangoCairo  # noqa: E402

__all__ = [
    "BLANK",
    "HORIZONTAL",
    "VERTICAL",
    "Gdk",
    "Gtk",
    "Pango",
    "PangoCairo",
    "label",
    "metric",
    "plot",
]

HORIZONTAL = Gtk.Orientation.HORIZONTAL
VERTICAL = Gtk.Orientation.VERTICAL
BLANK = "—"


def label(text: str, style: str = "count") -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=0)
    widget.get_style_context().add_class(style)
    return widget


def plot(name: str) -> Gtk.DrawingArea:
    area = Gtk.DrawingArea()
    area.set_hexpand(True)
    area.get_accessible().set_name(name)
    return area


def metric(metrics: Gtk.FlowBox, title: str) -> Gtk.Label:
    column = Gtk.Box(orientation=VERTICAL, spacing=2)
    value = label(BLANK, "readout")
    column.add(label(title))
    column.add(value)
    metrics.add(column)
    return value
