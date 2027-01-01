"""The same window for Linux, in GTK. Run with the system's Python, which has `gi`."""

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

window = Gtk.Window(title="Prontus Test")
grid = Gtk.Grid(row_spacing=8, column_spacing=8, margin=24)
name = Gtk.Entry()
name.get_accessible().set_name("Name")
secret = Gtk.Entry(visibility=False)
secret.get_accessible().set_name("Password")
save = Gtk.Button(label="Save")
save.connect("clicked", lambda *_: Path(sys.argv[1]).write_text(name.get_text()))
for row, widget in enumerate((name, secret, save)):
    grid.attach(widget, 0, row, 1, 1)
window.add(grid)
window.connect("destroy", Gtk.main_quit)
window.show_all()
window.present()
Gtk.main()
