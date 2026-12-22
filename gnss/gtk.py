import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

# Select the toolkit version before importing its dynamic bindings.
from gi.repository import Gdk, Gtk  # noqa: E402

__all__ = ["Gdk", "Gtk"]
